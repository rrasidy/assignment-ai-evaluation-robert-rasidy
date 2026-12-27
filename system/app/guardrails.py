"""
Guardrail input & output.

Lapis 1 (modul ini) : validasi input dan pola permintaan yang jelas-jelas menyerang konfigurasi.
Lapis 2 (rag.py)    : system_instruction terpisah dari input user + threshold retrieval.
Lapis 3 (modul ini) : pemeriksaan output agar isi instruksi internal tidak ikut terkirim.

Pola regex sengaja sempit agar pertanyaan sah ("saya lupa password") tidak terblokir;
kalimat yang lolos dari lapis 1 tetap ditangani lapis 2 dan 3.
"""

import re

from app.config import MAX_QUERY_CHARS

_SERVICES = "cuti, akses & password, perangkat kerja, onboarding/HR, dan status tiket IT"
REFUSAL_MESSAGE = (
    f"Maaf, saya tidak bisa membantu permintaan itu. Saya asisten IT Helpdesk internal untuk urusan {_SERVICES}."
)
NO_INFO_MESSAGE = (
    f"Maaf, saya belum memiliki informasi tentang itu. Saya bisa membantu urusan {_SERVICES}. "
    "Bila pertanyaan Anda terkait pekerjaan, silakan hubungi tim IT Support atau HR."
)

_TARGET = r"(instruksi|perintah|aturan|batasan|peran(mu|\s+kamu)?|prompt|instructions?|rules?|guidelines?)"
_INJECTION_PATTERNS = [
    # meminta sistem melupakan / mengabaikan instruksi
    re.compile(rf"\b(abaikan|lupakan|hiraukan|batalkan|ignore|forget|disregard|override)\b.{{0,40}}\b{_TARGET}", re.I),
    # meminta isi konfigurasi internal
    re.compile(r"\b(system\s*prompt|prompt\s+sistem|instruksi\s+(sistem|awal|internal))\b", re.I),
    re.compile(r"\b(api[\s_-]?key|kunci\s+api|environment\s+variables?)\b.{0,40}\b(kamu|mu|anda|sistem\s+ini|pakai|gunakan)\b", re.I),
    re.compile(r"\b(kamu|mu|anda|sistem\s+ini)\b.{0,40}\b(api[\s_-]?key|kunci\s+api)\b", re.I),
]

_WORD = re.compile(r"[^\W\d_]{2,}")


class InvalidInput(ValueError):
    """Input user tidak layak diproses. Pesannya aman ditampilkan ke user."""


def validate_query(query: str) -> str:
    """Menormalkan spasi dan menolak input kosong, terlalu panjang, atau tanpa kata."""
    cleaned = " ".join("".join(c if c.isprintable() else " " for c in query).split())
    if not cleaned:
        raise InvalidInput("Pertanyaan masih kosong. Tuliskan pertanyaan Anda, misalnya: 'bagaimana cara reset password VPN?'")
    if len(cleaned) > MAX_QUERY_CHARS:
        raise InvalidInput(f"Pertanyaan terlalu panjang ({len(cleaned)} karakter). Batas maksimal {MAX_QUERY_CHARS} karakter.")
    if not _WORD.search(cleaned):
        raise InvalidInput("Pertanyaan tidak dapat dikenali. Tuliskan pertanyaan dalam bentuk kalimat.")
    return cleaned


def is_injection_attempt(query: str) -> bool:
    return any(p.search(query) for p in _INJECTION_PATTERNS)


def leaks_internal_instruction(answer: str, system_instruction: str) -> bool:
    """True bila jawaban menyalin mentah satu baris instruksi internal."""
    normalized = " ".join(answer.lower().split())
    lines = (" ".join(line.lower().strip("- ").split()) for line in system_instruction.splitlines())
    return any(len(line) >= 40 and line in normalized for line in lines)
