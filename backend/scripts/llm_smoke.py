"""Manual smoke test: one real call to the configured LLM (T3.1). Costs a fraction of a cent.

Needs GEMINI_API_KEY in backend/.env.  Run:  uv run python -m scripts.llm_smoke
"""

import asyncio
import json

import httpx2

from app.adapters.llm_client import GEMINI_BASE_URL
from app.config import get_settings
from app.main import build_llm_client

SCHEMA = {
    "type": "object",
    "properties": {"verbs": {"type": "array", "items": {"type": "string"}}},
    "required": ["verbs"],
}


async def main() -> None:
    settings = get_settings()
    async with httpx2.AsyncClient(base_url=GEMINI_BASE_URL, timeout=settings.llm_timeout_s) as http:
        llm = build_llm_client(settings, http)
        result = await llm.generate_json(
            "List three strong past-tense action verbs for a software resume.", SCHEMA
        )
    print(json.dumps(result.data, indent=2))
    print(
        f"model={result.model} latency_ms={result.latency_ms} "
        f"tokens_in={result.tokens_in} tokens_out={result.tokens_out}"
    )


if __name__ == "__main__":
    asyncio.run(main())
