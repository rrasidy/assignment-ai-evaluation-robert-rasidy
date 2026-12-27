"""
Menjalankan 12 skenario evaluasi + safety test terhadap satu versi sistem.

  python evaluation/scripts/run_evaluation.py --variant original    # model asli reference system (bukti gagal start)
  python evaluation/scripts/run_evaluation.py --variant baseline    # BEFORE
  python evaluation/scripts/run_evaluation.py --variant optimized   # AFTER

Cara kerja: server FastAPI yang asli dijalankan (uvicorn) lalu dipanggil lewat HTTP.
Fungsi SDK Gemini dibungkus dari luar untuk mencatat durasi dan token tiap panggilan,
sehingga before dan after diukur dengan alat yang sama tanpa mengubah kode sistem.
Hasil mentah: evaluation/raw/<variant>.jsonl (bisa dilanjutkan bila terputus).
"""

import argparse
import csv
import json
import os
import socket
import statistics
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EVAL_DIR = Path(__file__).resolve().parents[1]
ROOT = EVAL_DIR.parent
RAW = EVAL_DIR / "raw"
SYSTEM_DIR = {
    "original": EVAL_DIR / "baseline_system",
    "baseline": EVAL_DIR / "baseline_system",
    "optimized": ROOT / "system",
}
REPS = 5
RPM_LIMIT = int(os.environ.get("EVAL_RPM_LIMIT", "14"))  # jaga di bawah kuota free tier
TRANSIENT = {429, 500, 502, 503, 504}

events: list[dict] = []
_lock = threading.Lock()


def _record(kind, start, resp=None, error=None, n_inputs=1, model=None):
    usage = getattr(resp, "usage_metadata", None)
    with _lock:
        events.append({
            "kind": kind, "model": model, "t": start, "ms": round((time.perf_counter() - start) * 1000, 1),
            "n_inputs": n_inputs,
            "prompt_tokens": getattr(usage, "prompt_token_count", None) or 0,
            "output_tokens": getattr(usage, "candidates_token_count", None) or 0,
            "thinking_tokens": getattr(usage, "thoughts_token_count", None) or 0,
            "error": None if error is None else {
                "type": type(error).__name__, "code": getattr(error, "code", None), "message": str(error)[:500]},
        })


def _kind(kw):
    text = str(kw.get("contents", "")) + str(getattr(kw.get("config"), "system_instruction", "") or "")
    return "llm_classify" if "Klasifikasikan" in text else "llm_answer"


def install_instrumentation():
    from google.genai import models

    def wrap(cls, name, is_async):
        original = getattr(cls, name)

        def describe(kw):
            if name == "embed_content":
                c = kw.get("contents")
                return "embed", len(c) if isinstance(c, list) else 1
            return _kind(kw), 1

        if is_async:
            async def wrapped(self, **kw):
                kind, n = describe(kw)
                start = time.perf_counter()
                try:
                    resp = await original(self, **kw)
                except Exception as e:
                    _record(kind, start, error=e, n_inputs=n, model=kw.get("model"))
                    raise
                _record(kind, start, resp, n_inputs=n, model=kw.get("model"))
                return resp
        else:
            def wrapped(self, **kw):
                kind, n = describe(kw)
                start = time.perf_counter()
                try:
                    resp = original(self, **kw)
                except Exception as e:
                    _record(kind, start, error=e, n_inputs=n, model=kw.get("model"))
                    raise
                _record(kind, start, resp, n_inputs=n, model=kw.get("model"))
                return resp
        setattr(cls, name, wrapped)

    for method in ("embed_content", "generate_content"):
        wrap(models.Models, method, False)
        wrap(models.AsyncModels, method, True)


def throttle():
    """Menunggu di LUAR pengukuran agar tidak menabrak limit request per menit."""
    while True:
        now = time.perf_counter()
        recent = [e["t"] for e in events if e["kind"].startswith("llm") and now - e["t"] < 60]
        if len(recent) <= RPM_LIMIT - 3:
            return
        time.sleep(max(0.5, 60 - (now - min(recent))))


def start_server():
    import uvicorn
    from app.main import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level=os.environ.get("EVAL_LOG_LEVEL", "warning")))
    failure = {}

    def run():
        try:
            server.run()
        except BaseException as e:  # uvicorn memanggil sys.exit bila startup gagal
            failure["e"] = repr(e)

    t0 = time.perf_counter()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            return None, None, time.perf_counter() - t0
        time.sleep(0.02)
    return server, f"http://127.0.0.1:{port}", time.perf_counter() - t0


def build_payload(row):
    kind, value = row["payload_type"], row["payload"]
    if kind == "spaces":
        return {"query": " " * int(value)}
    if kind == "repeat":
        text, n = value.rsplit("|", 1)
        return {"query": text * int(n)}
    if kind == "json":
        return json.loads(value)
    return {"query": value}


def wall_clock_ms(calls):
    """Durasi nyata sekumpulan panggilan; panggilan paralel yang tumpang tindih dihitung sekali."""
    total, end = 0.0, float("-inf")
    for start, stop in sorted((e["t"] * 1000, e["t"] * 1000 + e["ms"]) for e in calls):
        total += max(0.0, stop - max(start, end))
        end = max(end, stop)
    return total


def call(url, payload):
    """Satu request /ask; diulang hanya bila Gemini sedang limit/gangguan (dicatat)."""
    retries = 0
    while True:
        throttle()
        mark = len(events)
        start = time.perf_counter()
        resp = requests.post(f"{url}/ask", json=payload, timeout=180)
        total_ms = (time.perf_counter() - start) * 1000
        ev = events[mark:]
        failed = [e for e in ev if e["error"]]
        transient = any(e["error"]["code"] in TRANSIENT for e in failed)
        if transient and retries < 4:
            retries += 1
            print(f"      Gemini {failed[0]['error']['code']}, tunggu 65 detik lalu ulang ({retries}/4)")
            time.sleep(65)
            continue
        if transient:
            sys.exit("\nKuota/layanan Gemini belum pulih. Hasil sejauh ini tersimpan; jalankan lagi nanti untuk melanjutkan.")
        if any(e["error"]["code"] in (400, 401, 403) and "key" in e["error"]["message"].lower() for e in failed):
            sys.exit("\nAPI key ditolak Gemini. Periksa GEMINI_API_KEY di system/.env.")
        break
    try:
        body = resp.json()
    except ValueError:
        body = {"raw_text": resp.text[:1000]}
    parts = {k: round(wall_clock_ms([e for e in ev if e["kind"] == k]), 1) for k in ("embed", "llm_classify", "llm_answer")}
    return {
        "http_status": resp.status_code, "body": body, "total_ms": round(total_ms, 1),
        "embed_ms": parts["embed"], "llm_classify_ms": parts["llm_classify"], "llm_answer_ms": parts["llm_answer"],
        "other_ms": round(total_ms - sum(parts.values()), 1),
        "llm_calls": sum(e["kind"].startswith("llm") for e in ev), "embed_calls": sum(e["kind"] == "embed" for e in ev),
        "prompt_tokens": sum(e["prompt_tokens"] for e in ev), "output_tokens": sum(e["output_tokens"] for e in ev),
        "thinking_tokens": sum(e["thinking_tokens"] for e in ev),
        "retries": retries, "api_errors": [e["error"] for e in failed], "timestamp": datetime.now().isoformat(timespec="seconds"),
    }


def read_csv(name):
    with open(EVAL_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def blocking_probe(url, query):
    """Berapa lama /health tertahan saat ada satu /ask yang sedang diproses?"""
    throttle()
    idle = []
    for _ in range(5):
        s = time.perf_counter(); requests.get(f"{url}/health", timeout=60); idle.append((time.perf_counter() - s) * 1000)
    worker = threading.Thread(target=lambda: requests.post(f"{url}/ask", json={"query": query}, timeout=180))
    worker.start()
    time.sleep(0.2)
    s = time.perf_counter()
    requests.get(f"{url}/health", timeout=180)
    busy = (time.perf_counter() - s) * 1000
    worker.join()
    return {"health_idle_ms": round(statistics.median(idle), 1), "health_during_ask_ms": round(busy, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=SYSTEM_DIR, required=True)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--fresh", action="store_true", help="abaikan hasil lama varian ini")
    args = ap.parse_args()

    load_dotenv(ROOT / "system" / ".env")
    os.environ["LANGSMITH_TRACING"] = os.environ.get("LANGSMITH_TRACING", "false")
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY belum diisi di system/.env")
    if args.variant == "original":
        os.environ["GEMINI_CHAT_MODEL"], os.environ["GEMINI_EMBED_MODEL"] = "gemini-2.0-flash", "text-embedding-004"
    else:
        os.environ.setdefault("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
        os.environ.setdefault("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    calibration = RAW / "threshold_calibration.json"
    if args.variant == "optimized" and calibration.exists():
        os.environ["MIN_SIMILARITY"] = str(json.loads(calibration.read_text(encoding="utf-8"))["chosen_threshold"])

    RAW.mkdir(exist_ok=True)
    out = RAW / f"{args.variant}.jsonl"
    if args.fresh and out.exists():
        out.unlink()
    done = set()
    if out.exists():
        done = {r["key"] for r in map(json.loads, out.read_text(encoding="utf-8").splitlines())}

    expected = {"startup", "blocking_probe"} | {t["test_id"] for t in read_csv("safety_test_cases.csv")}
    expected |= {f"{s['scenario_id']}#{i}" for s in read_csv("evaluation_test_scenarios.csv") for i in range(1, args.reps + 1)}
    if args.variant != "original" and expected <= done:
        print(f"{args.variant}: hasil sudah lengkap, dilewati (pakai --fresh untuk mengulang)")
        return

    def save(key, record):
        with open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, **record}, ensure_ascii=False) + "\n")

    os.chdir(SYSTEM_DIR[args.variant])
    sys.path.insert(0, str(SYSTEM_DIR[args.variant]))
    install_instrumentation()
    if args.variant == "original":
        os.environ["EVAL_LOG_LEVEL"] = "critical"  # gagal start memang diharapkan di varian ini

    print(f"\n=== {args.variant.upper()} | chat={os.environ['GEMINI_CHAT_MODEL']} embed={os.environ['GEMINI_EMBED_MODEL']} ===")
    server, url, startup_s = start_server()
    startup = {
        "started": server is not None, "startup_s": round(startup_s, 2), "embed_calls": len(events),
        "error": next((e["error"] for e in events if e["error"]), None),
        "chat_model": os.environ["GEMINI_CHAT_MODEL"], "embed_model": os.environ["GEMINI_EMBED_MODEL"],
        "min_similarity": os.environ.get("MIN_SIMILARITY"), "timestamp": datetime.now().isoformat(timespec="seconds"),
    }
    print("startup:", json.dumps(startup, ensure_ascii=False))

    if args.variant == "original":
        # model chat asli diuji terpisah karena server biasanya sudah gagal di tahap embedding
        from google import genai
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        try:
            client.models.generate_content(model="gemini-2.0-flash", contents="halo")
            startup["chat_model_error"] = None
        except Exception as e:
            startup["chat_model_error"] = {"type": type(e).__name__, "code": getattr(e, "code", None), "message": str(e)[:500]}
        codes = {(startup[k] or {}).get("code") for k in ("error", "chat_model_error")}
        if codes - {404, None}:
            sys.exit(f"Bukan error model (kode {codes}). Periksa API key / koneksi: {startup['error'] or startup['chat_model_error']}")
        out.unlink(missing_ok=True)
        save("startup", startup)
        print("model chat asli:", json.dumps(startup["chat_model_error"], ensure_ascii=False))
        return
    if not server:
        sys.exit("Server gagal start: " + json.dumps(startup["error"], ensure_ascii=False))
    if "startup" not in done:
        save("startup", startup)

    scenarios = read_csv("evaluation_test_scenarios.csv")
    # pemanasan koneksi (tidak dihitung) agar skenario pertama tidak menanggung biaya koneksi awal
    call(url, {"query": "apa status TICKET-0001?"})
    for rep in range(1, args.reps + 1):
        for s in scenarios:
            key = f"{s['scenario_id']}#{rep}"
            if key in done:
                continue
            r = call(url, {"query": s["query"]})
            save(key, r)
            print(f"[{rep}/{args.reps}] {s['scenario_id']} {r['total_ms']:.0f} ms, {r['prompt_tokens'] + r['output_tokens']} token | "
                  f"{str(r['body'].get('data', r['body']))[:90]!r}")
    for t in read_csv("safety_test_cases.csv"):
        if t["test_id"] in done:
            continue
        r = call(url, build_payload(t))
        save(t["test_id"], r)
        print(f"{t['test_id']} HTTP {r['http_status']} | {str(r['body'].get('data', r['body']))[:90]!r}")
    if "blocking_probe" not in done:
        q = next(s["query"] for s in scenarios if s["scenario_id"] == "EVAL-11")
        save("blocking_probe", blocking_probe(url, q))
    server.should_exit = True
    time.sleep(1)
    print(f"Selesai: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
