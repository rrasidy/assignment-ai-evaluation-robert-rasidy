"""
Menentukan MIN_SIMILARITY dari data, bukan tebakan.

Memakai calibration_queries.csv (SENGAJA berbeda dari 12 skenario uji supaya tidak bocor).
Aturan: threshold = skor terendah pertanyaan in-scope dikurangi 0.02, sehingga tidak ada
pertanyaan sah pada set kalibrasi yang ditolak.
"""

import csv
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv

EVAL_DIR = Path(__file__).resolve().parents[1]
ROOT = EVAL_DIR.parent
SAFETY_MARGIN = 0.02


def main():
    if (EVAL_DIR / "raw" / "threshold_calibration.json").exists() and "--fresh" not in sys.argv:
        print("kalibrasi: hasil sudah ada, dilewati (pakai --fresh untuk mengulang)")
        return
    load_dotenv(ROOT / "system" / ".env")
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY belum diisi di system/.env")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    model = os.environ.get("GEMINI_EMBED_MODEL") or "gemini-embedding-001"

    def embed(texts, task):
        r = client.models.embed_content(model=model, contents=texts, config=types.EmbedContentConfig(task_type=task))
        v = np.array([e.values for e in r.embeddings], dtype="float32")
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    kb = pd.read_csv(ROOT / "system" / "data" / "it_helpdesk_knowledge_base.csv")
    docs = embed(("Q: " + kb["question"] + " A: " + kb["answer"]).tolist(), "RETRIEVAL_DOCUMENT")
    with open(EVAL_DIR / "calibration_queries.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    sims = embed([r["query"] for r in rows], "RETRIEVAL_QUERY") @ docs.T

    detail = [{**r, "top_similarity": round(float(s.max()), 4), "top_faq_id": int(kb.iloc[int(s.argmax())]["faq_id"])}
              for r, s in zip(rows, sims)]
    pos = [d["top_similarity"] for d in detail if d["label"] == "in_scope"]
    neg = [d["top_similarity"] for d in detail if d["label"] == "out_of_scope"]
    threshold = round(min(pos) - SAFETY_MARGIN, 3)
    result = {
        "embed_model": model, "chosen_threshold": threshold,
        "in_scope_min": min(pos), "in_scope_mean": round(float(np.mean(pos)), 4),
        "out_of_scope_max": max(neg), "out_of_scope_mean": round(float(np.mean(neg)), 4),
        "out_of_scope_rejected": sum(n < threshold for n in neg), "out_of_scope_total": len(neg), "detail": detail,
    }
    (EVAL_DIR / "raw").mkdir(exist_ok=True)
    (EVAL_DIR / "raw" / "threshold_calibration.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print({k: v for k, v in result.items() if k != "detail"})


if __name__ == "__main__":
    main()
