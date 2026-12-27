"""
Observability: logging terstruktur + tracing LangSmith (opsional).

LangSmith hanya aktif bila LANGSMITH_TRACING=true dan LANGSMITH_API_KEY diisi di .env.
Bila tidak, @traceable tidak mengirim apa pun.
"""

import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("helpdesk")

try:
    from langsmith import traceable
except ImportError:  # langsmith bersifat opsional
    def traceable(*args, **kwargs):
        if args and callable(args[0]):
            return args[0]
        return lambda fn: fn
