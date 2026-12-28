"""Project settings loaded from environment variables (.env).

Keeping configuration in one tiny module avoids repeating os.getenv()
calls across the app and makes it easy to swap models without editing code.
"""

from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv

# Project root is one level above src/
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Load variables from .env if it exists (does not fail if missing).
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the Invoice Checker app."""

    model_name: str
    api_key: str
    database_path: Path
    checkpoint_db_path: Path
    sample_invoices_dir: Path
    expected_json_path: Path
    eval_results_path: Path

    @property
    def has_api_key(self) -> bool:
        """Return True when a real-looking API key is configured."""
        key = self.api_key.strip()
        return bool(key) and key != "your-api-key-here"

    @property
    def model_provider(self) -> str:
        """Return provider prefix from 'provider:model', or empty string."""
        if ":" in self.model_name:
            return self.model_name.split(":", 1)[0].strip().lower()
        return ""


def load_settings() -> Settings:
    """Read current environment variables into a Settings object."""
    db_path = Path(os.getenv("DATABASE_PATH", PROJECT_ROOT / "data" / "invoice_checker.db"))
    cp_path = Path(os.getenv("CHECKPOINT_DB_PATH", PROJECT_ROOT / "data" / "checkpoints.sqlite"))
    eval_path = Path(os.getenv("EVAL_RESULTS_PATH", PROJECT_ROOT / "data" / "eval_results.json"))

    # Support either API_KEY or standard provider env vars as fallbacks.
    api_key = os.getenv("API_KEY", "").strip()
    model_name = os.getenv("MODEL_NAME", "openai:gpt-4o-mini").strip()

    if not api_key:
        provider = model_name.split(":", 1)[0].strip().lower() if ":" in model_name else ""
        fallback_map = {
            "openai": "OPENAI_API_KEY",
            "google_genai": "GOOGLE_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "groq": "GROQ_API_KEY",
        }
        fallback_var = fallback_map.get(provider)
        if fallback_var:
            api_key = os.getenv(fallback_var, "").strip()

    return Settings(
        model_name=model_name,
        api_key=api_key,
        database_path=db_path if db_path.is_absolute() else PROJECT_ROOT / db_path,
        checkpoint_db_path=cp_path if cp_path.is_absolute() else PROJECT_ROOT / cp_path,
        sample_invoices_dir=PROJECT_ROOT / "sample_invoices",
        expected_json_path=PROJECT_ROOT / "expected.json",
        eval_results_path=eval_path if eval_path.is_absolute() else PROJECT_ROOT / eval_path,
    )
