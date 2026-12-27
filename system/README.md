# IT Helpdesk Assistant (versi setelah optimasi)

Berasal dari reference system Assignment 5, lalu diperbaiki berdasarkan hasil evaluasi.
Laporan lengkap ada di [README utama](../README.md). Versi sebelum perbaikan ada di
[`evaluation/baseline_system/`](../evaluation/baseline_system/).

## Menjalankan secara lokal

Jalankan dari folder `system/`:

```bash
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env, lalu isi GEMINI_API_KEY
uvicorn app.main:app --reload
```

## Menjalankan dengan Docker

```bash
docker build -t it-helpdesk .
docker run -p 8000:8000 --env-file .env it-helpdesk
```

## Mencoba endpoint

```bash
curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" \
  -d '{"query": "berapa jatah cuti tahunan saya?"}'
```

Dokumentasi interaktif: http://localhost:8000/docs

| Field respons | Isi |
|---|---|
| `status` | `success` atau `error` |
| `intent` | `faq`, `ticket_status`, `mixed`, `greeting`, `blocked`, `invalid_input`, `unavailable` |
| `data` | Teks jawaban |
| `sources` | `faq_id` yang dipakai sebagai konteks jawaban |

Input tidak valid dibalas HTTP 422. Gangguan pada layanan Gemini dibalas HTTP 503.

## Isi modul

| File | Tugas |
|---|---|
| `app/config.py` | Konfigurasi dari `.env` (model, batas input, threshold) |
| `app/guardrails.py` | Validasi input, deteksi pola injection, pemeriksaan output |
| `app/router.py` | Menentukan jalur: sapaan, tiket, FAQ, atau campuran |
| `app/rag.py` | Retrieval FAISS dengan threshold dan penyusunan jawaban |
| `app/tools.py` | Cek status tiket dari data mock |
| `app/llm.py` | Panggilan Gemini async, timeout, retry, log token |
| `app/observability.py` | Logging dan tracing LangSmith opsional |

## Test tanpa API key

```bash
pip install pytest
python -m pytest
```
