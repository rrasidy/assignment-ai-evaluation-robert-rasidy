"""
Konfigurasi terpusat. Semua nilai dapat diganti lewat environment / file .env
tanpa mengubah kode (nama model, batas input, threshold retrieval).
"""

import os

from dotenv import load_dotenv

# FIX: reference system tidak pernah memanggil load_dotenv(), sehingga .env diabaikan
# dan aplikasi crash saat dijalankan lokal sesuai README-nya.
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
KNOWLEDGE_BASE_PATH = os.path.join(DATA_DIR, "it_helpdesk_knowledge_base.csv")
MOCK_TICKETS_PATH = os.path.join(DATA_DIR, "mock_tickets.csv")

# FIX: gemini-2.0-flash dan text-embedding-004 sudah dimatikan Google.
CHAT_MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
EMBED_MODEL = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001")

REQUEST_TIMEOUT_MS = int(os.environ.get("REQUEST_TIMEOUT_MS", "30000"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "1024"))

# Validasi input
MAX_QUERY_CHARS = int(os.environ.get("MAX_QUERY_CHARS", "1000"))

# Retrieval (skor = cosine similarity, makin besar makin relevan)
# 0.712 berasal dari evaluation/scripts/calibrate_threshold.py (khusus gemini-embedding-001;
# jalankan ulang kalibrasi bila model embedding atau knowledge base berubah)
MIN_SIMILARITY = float(os.environ.get("MIN_SIMILARITY", "0.712"))
RELATIVE_MARGIN = float(os.environ.get("RELATIVE_MARGIN", "0.08"))
TOP_K = int(os.environ.get("TOP_K", "3"))
TOP_K_MULTI_TOPIC = int(os.environ.get("TOP_K_MULTI_TOPIC", "5"))  # per sub-query
MAX_CONTEXT_DOCS = int(os.environ.get("MAX_CONTEXT_DOCS", "12"))
