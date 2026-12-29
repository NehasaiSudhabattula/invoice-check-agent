"""Project settings loaded from environment variables (.env).

Keeping configuration in one tiny module avoids repeating os.getenv()
calls across the app and makes it easy to swap models without editing code.
"""

from dataclasses import dataclass
import hmac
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
    app_password: str = ""

    @property
    def has_api_key(self) -> bool:
        """Return True when a real-looking API key is configured."""
        key = self.api_key.strip()
        return bool(key) and key != "your-api-key-here"

    @property
    def has_app_password(self) -> bool:
        """Return True when an access password is configured."""
        return bool(self.app_password.strip())

    @property
    def model_provider(self) -> str:
        """Return provider prefix from 'provider:model', or empty string."""
        if ":" in self.model_name:
            return self.model_name.split(":", 1)[0].strip().lower()
        return ""


def _get_streamlit_secret(name: str) -> str:
    """Safely read a key from Streamlit secrets if running in Streamlit Cloud."""
    try:
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:
        # Outside Streamlit or when no secrets.toml exists, just ignore.
        return ""
    return ""


def _get_setting(name: str, default: str = "") -> str:
    """Read a setting from environment variables (.env) or Streamlit secrets."""
    value = os.getenv(name, "").strip()
    if value:
        return value
    secret_value = _get_streamlit_secret(name)
    if secret_value:
        return secret_value
    return default


def load_settings() -> Settings:
    """Read current environment variables or Streamlit secrets into Settings."""
    db_raw = _get_setting("DATABASE_PATH", str(PROJECT_ROOT / "data" / "invoice_checker.db"))
    cp_raw = _get_setting("CHECKPOINT_DB_PATH", str(PROJECT_ROOT / "data" / "checkpoints.sqlite"))
    eval_raw = _get_setting("EVAL_RESULTS_PATH", str(PROJECT_ROOT / "data" / "eval_results.json"))

    db_path = Path(db_raw)
    cp_path = Path(cp_raw)
    eval_path = Path(eval_raw)

    # Support either API_KEY or standard provider env vars / Streamlit secrets.
    model_name = _get_setting("MODEL_NAME", "openai:gpt-4o-mini")
    api_key = _get_setting("API_KEY", "")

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
            api_key = _get_setting(fallback_var, "")

    return Settings(
        model_name=model_name,
        api_key=api_key,
        database_path=db_path if db_path.is_absolute() else PROJECT_ROOT / db_path,
        checkpoint_db_path=cp_path if cp_path.is_absolute() else PROJECT_ROOT / cp_path,
        sample_invoices_dir=PROJECT_ROOT / "sample_invoices",
        expected_json_path=PROJECT_ROOT / "expected.json",
        eval_results_path=eval_path if eval_path.is_absolute() else PROJECT_ROOT / eval_path,
        app_password=_get_setting("APP_PASSWORD", ""),
    )


def verify_app_password(entered: str, configured: str) -> bool:
    """Check the access password in constant time. Fails closed if not configured."""
    expected = (configured or "").strip()
    candidate = (entered or "").strip()
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate, expected)
