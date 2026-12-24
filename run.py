from __future__ import annotations

import uvicorn

from backend import __version__
from backend.config import load_settings

# A connection reset by the browser is never counted as closed by asyncio on Windows (Python 3.12+): without a limit
# Ctrl+C would wait for it forever.
SHUTDOWN_SECONDS = 3


def main() -> None:
    settings = load_settings()
    url = f"http://{settings.host}:{settings.port}"
    print("=" * 56)
    print(f"  LIVEGRAVITY {__version__} // Gemini Live + Antigravity")
    print(f"  Console: {url}")
    print(f"  Model:   {settings.gemini_live_model} ({settings.gemini_voice})")
    print(f"  Safety:  {settings.safety_mode.upper()}")
    print(f"  API Key: {'CONFIGURED' if settings.gemini_api_key else 'MISSING (.env or Settings modal)'}")
    print("=" * 56)
    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        timeout_graceful_shutdown=SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
