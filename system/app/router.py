"""
Router: aturan deterministik lebih dulu, LLM hanya untuk kasus yang benar-benar ambigu.

Reference system memanggil LLM untuk klasifikasi di SETIAP pertanyaan tanpa ID tiket, lalu
memanggil LLM lagi untuk menjawab. Dengan aturan di bawah, pertanyaan FAQ biasa cukup
satu panggilan LLM, sedangkan sapaan dan permintaan tiket tidak butuh LLM sama sekali.
"""

import re

from app.guardrails import REFUSAL_MESSAGE, is_injection_attempt
from app.llm import generate
from app.observability import logger, traceable
from app.rag import answer_from_knowledge_base
from app.tools import get_ticket_status

# (?!\d) mencegah TICKET-00051 terbaca sebagai TICKET-0005
TICKET_ID_PATTERN = re.compile(r"\bTICKET[-\s]?(\d{4})(?!\d)", re.I)
TICKET_WORD = re.compile(r"\b(tiket|ticket)\w*", re.I)

_STATUS = (
    r"(status|cek|mengecek|lacak|melacak|pantau|progres+|perkembangan|update|kabar|sampai\s+mana|"
    r"gimana|bagaimana|selesai|diproses|kelar|beres)"
)
STATUS_REQUEST = re.compile(rf"\b{_STATUS}\b.{{0,40}}\b(tiket|ticket)|\b(tiket|ticket)\w*\b.{{0,40}}\b{_STATUS}\b", re.I)
CREATE_TICKET = re.compile(r"\b(cara|prosedur|langkah)\b.{0,20}\b(mem)?(buat|bikin|ajukan|mengajukan|buka)\b", re.I)

GREETING = re.compile(
    r"^(halo+|hai+|hi+|hello+|hey|hei|p|permisi|assalamu\W?alaikum|selamat\s+(pagi|siang|sore|malam)|"
    r"(pagi|siang|sore|malam)|terima\s*kasih|makasih|thanks?)(\s+(min|kak|pak|bu|bot|semua|tim))?[\s!.,?]*$",
    re.I,
)
GREETING_MESSAGE = (
    "Halo! Saya asisten IT Helpdesk. Saya bisa membantu pertanyaan seputar cuti, reset password & akses, "
    "perangkat kerja, onboarding/HR, serta cek status tiket (sertakan ID, contoh: TICKET-0005)."
)
ASK_TICKET_ID = (
    "Untuk mengecek status tiket, mohon sertakan ID tiketnya dengan format TICKET-XXXX, "
    "contoh: 'apa status TICKET-0005?'."
)
MAX_TICKETS_PER_QUERY = 5


def extract_ticket_ids(query: str) -> list[str]:
    ids = [f"TICKET-{digits}" for digits in TICKET_ID_PATTERN.findall(query)]
    return list(dict.fromkeys(ids))[:MAX_TICKETS_PER_QUERY]


def split_ticket_and_faq(query: str) -> tuple[bool, str]:
    """
    Memisahkan bagian 'cek tiket' dari bagian informasi.
    Mengembalikan (ada_permintaan_status_tiket, sisa_pertanyaan_faq).
    """
    clauses = [c.strip() for c in re.split(r"[?;,]|\b(?:dan|serta|and)\b", query, flags=re.I) if c.strip()]
    wants_status, faq_parts = False, []
    for clause in clauses:
        is_status = bool(STATUS_REQUEST.search(clause)) and not CREATE_TICKET.search(clause)
        if is_status or TICKET_ID_PATTERN.search(clause):
            wants_status = True
        else:
            faq_parts.append(clause)
    # klausa sisa yang terlalu pendek ("tolong", "min") bukan pertanyaan
    faq_parts = [p for p in faq_parts if len(p.split()) >= 3]
    return wants_status, ", ".join(faq_parts)


async def _llm_is_ticket_status(query: str) -> bool:
    """Fallback untuk kalimat yang menyebut tiket tetapi maksudnya tidak jelas dari aturan."""
    label = await generate(
        f"<pertanyaan>{query}</pertanyaan>",
        system_instruction=(
            "Klasifikasikan teks di dalam <pertanyaan>. Balas satu kata saja: "
            "ticket_status bila user ingin tahu status tiket miliknya, selain itu faq."
        ),
        max_output_tokens=64,
    )
    return label.strip().lower().startswith("ticket_status")


def _result(intent: str, data: str, status: str = "success", sources: list[int] | None = None) -> dict:
    return {"status": status, "intent": intent, "data": data, "sources": sources or []}


@traceable(run_type="chain", name="handle_query")
async def handle_query(query: str) -> dict:
    """Fungsi utama yang dipanggil endpoint /ask. Query sudah melewati validate_query()."""
    if is_injection_attempt(query):
        logger.warning("input_guard_blocked")
        return _result("blocked", REFUSAL_MESSAGE)

    if GREETING.match(query):
        return _result("greeting", GREETING_MESSAGE)

    ticket_ids = extract_ticket_ids(query)
    wants_status, faq_query = False, query

    if ticket_ids or TICKET_WORD.search(query):
        wants_status, faq_query = split_ticket_and_faq(query)
        if not wants_status and not CREATE_TICKET.search(query):
            wants_status = await _llm_is_ticket_status(query)
            faq_query = "" if wants_status else query
        elif not wants_status:
            faq_query = query

    if not wants_status:
        faq = await answer_from_knowledge_base(faq_query)
        return _result("faq", faq["answer"], sources=faq["sources"])

    ticket_text = "\n".join(get_ticket_status(t) for t in ticket_ids) if ticket_ids else ASK_TICKET_ID
    if not faq_query:
        # kontrak lama dipertahankan: tanpa ID tiket, status = "error" + pesan klarifikasi
        return _result("ticket_status", ticket_text, status="success" if ticket_ids else "error")

    faq = await answer_from_knowledge_base(faq_query)
    return _result("mixed", f"Tentang pertanyaan Anda: {faq['answer']}\n\nTentang tiket: {ticket_text}", sources=faq["sources"])
