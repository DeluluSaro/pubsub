"""Central configuration loaded from environment variables.

Import `settings` anywhere instead of reading os.environ directly so there is a
single, validated source of truth.
"""

import os

from dotenv import load_dotenv

load_dotenv(override=True)


class Settings:
    # Server
    PORT: int = int(os.getenv("PORT", "10000"))
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

    # Database — Supabase REST (PostgREST), same approach as the inbound system.
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "").rstrip("/")
    # Use the service-role key server-side so RLS doesn't block writes; the anon
    # key also works if RLS policies permit. Stored as SUPABASE_API_KEY.
    SUPABASE_API_KEY: str = os.getenv("SUPABASE_API_KEY", "")

    # Encryption (Fernet)
    ENCRYPTION_KEY: str = os.getenv("ENCRYPTION_KEY", "")

    # Gemini Live
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv(
        "GEMINI_MODEL",
        "models/gemini-3.1-flash-live-preview",
    )
    GEMINI_WS_ENDPOINT: str = (
        "wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
    )

    # Campaign worker
    MAX_CONCURRENT_CALLS: int = int(os.getenv("MAX_CONCURRENT_CALLS", "10"))

    # Audio sample rates
    TWILIO_SAMPLE_RATE: int = 8000
    GEMINI_INPUT_SAMPLE_RATE: int = 16000
    GEMINI_OUTPUT_SAMPLE_RATE: int = 24000

    def validate(self) -> list[str]:
        """Return a list of human-readable problems with the current config."""
        problems: list[str] = []
        if not self.SUPABASE_URL:
            problems.append("SUPABASE_URL is required")
        if not self.SUPABASE_API_KEY:
            problems.append("SUPABASE_API_KEY is required (anon or service-role key)")
        if not self.ENCRYPTION_KEY:
            problems.append("ENCRYPTION_KEY is required (Fernet key)")
        if not self.GEMINI_API_KEY:
            problems.append("GEMINI_API_KEY is required for the media stream")
        if not self.PUBLIC_BASE_URL:
            problems.append(
                "PUBLIC_BASE_URL not set — Twilio webhook/stream URLs will be "
                "derived from request headers (works behind a single proxy only)"
            )
        return problems


settings = Settings()
