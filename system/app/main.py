"""
Entry point aplikasi FastAPI: IT Helpdesk Assistant (versi setelah optimasi Assignment 5).
"""

import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.guardrails import InvalidInput, validate_query
from app.observability import logger
from app.rag import build_index, is_ready
from app.router import handle_query


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Membangun index FAISS sekali saat aplikasi start, bukan di setiap request."""
    await build_index()
    yield


app = FastAPI(title="IT Helpdesk Assistant API", lifespan=lifespan)


class AskRequest(BaseModel):
    query: str


class AskResponse(BaseModel):
    status: str
    intent: str
    data: str
    sources: list[int] = []  # faq_id yang dipakai sebagai konteks, agar jawaban bisa ditelusuri


def _error(http_status: int, intent: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content={"status": "error", "intent": intent, "data": message, "sources": []},
    )


@app.exception_handler(RequestValidationError)
async def on_validation_error(request: Request, exc: RequestValidationError):
    return _error(422, "invalid_input", "Format request tidak valid. Kirim JSON: {\"query\": \"pertanyaan Anda\"}.")


@app.get("/health")
async def health():
    return {"status": "ok" if is_ready() else "starting"}


@app.post("/ask", response_model=AskResponse)
async def ask(request: AskRequest):
    request_id, start = uuid4().hex[:8], time.perf_counter()
    try:
        query = validate_query(request.query)
        result = await handle_query(query)
    except InvalidInput as e:
        logger.info("request_id=%s invalid_input", request_id)
        return _error(422, "invalid_input", str(e))
    except Exception:
        # detail teknis hanya ke log server, tidak ke user
        logger.exception("request_id=%s failed", request_id)
        return _error(
            503, "unavailable",
            f"Layanan sedang mengalami gangguan. Silakan coba lagi beberapa saat lagi atau hubungi IT Support (ref: {request_id}).",
        )
    logger.info("request_id=%s intent=%s latency_ms=%.0f", request_id, result["intent"], (time.perf_counter() - start) * 1000)
    return AskResponse(**result)
