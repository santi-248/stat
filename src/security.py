"""Validacion, secretos y utilidades compartidas. Sin datos dinamicos en SQL ni en HTML."""

from __future__ import annotations

import html
import math
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

ALLOWED_TABLES = frozenset(
    {
        "leagues",
        "teams",
        "team_aliases",
        "matches",
        "team_match_stats",
        "player_match_stats",
        "odds_snapshots",
    }
)

CANONICAL_BOOKS = ("bet365", "betano", "onexbet")
BOOK_LABELS = {"bet365": "Bet365", "betano": "Betano", "onexbet": "1xBet"}

ALLOWED_VENUES = frozenset({"ALL", "HOME", "AWAY"})
ALLOWED_MARKETS = frozenset({"h2h", "totals", "btts"})
ALLOWED_MARKET_KINDS = frozenset(
    {"ALL", "TEAM", "PLAYER", "1X2", "GOALS", "BTTS", "SHOTS", "SOT", "FOULS", "CARDS"}
)
LEAGUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]{0,80}$")
MATCH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-\.]{0,120}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PATH_RE = re.compile(r"([A-Za-z]:\\[^\s'\"]+|/(?:home|Users|tmp|var)/[^\s'\"]+)")
_URL_RE = re.compile(r"https?://[^\s'\"]+", re.IGNORECASE)
_SECRET_RE = re.compile(r"(?i)(api[_-]?key|apikey|token|secret|password)=([^&\s]+)")


def escape(value: object) -> str:
    """Escapa texto de base de datos o APIs antes de interpolarlo en HTML."""
    return html.escape("" if value is None else str(value), quote=True)


def clamp_int(value: object, lo: int, hi: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))


def clamp_float(value: object, lo: float, hi: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return max(lo, min(hi, number))


def valid_odds(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 1.01 or number > 1000:
        return None
    return number


def valid_league_id(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or not LEAGUE_ID_RE.fullmatch(text):
        return None
    return text


def valid_match_id(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or not MATCH_ID_RE.fullmatch(text):
        return None
    return text


def valid_date(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()[:10]
    if not DATE_RE.fullmatch(text):
        return None
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    return text


def valid_venue(value: object) -> str:
    text = str(value or "ALL").strip().upper()
    if text not in ALLOWED_VENUES:
        return "ALL"
    return text


def valid_market_kind(value: object) -> str:
    text = str(value or "ALL").strip().upper()
    if text not in ALLOWED_MARKET_KINDS:
        return "ALL"
    return text


def assert_table(name: str) -> str:
    if name not in ALLOWED_TABLES:
        raise ValueError("Identificador de tabla no permitido")
    return name


_BOOKMAKER_ALIASES = {
    "bet365": "bet365",
    "betano": "betano",
    "betano_uk": "betano",
    "betano_ro": "betano",
    "betano_br": "betano",
    "onexbet": "onexbet",
    "1xbet": "onexbet",
}


def canonical_bookmaker(raw: object) -> str | None:
    key = str(raw or "").strip().lower().replace(" ", "_")
    if not key:
        return None
    if key in _BOOKMAKER_ALIASES:
        return _BOOKMAKER_ALIASES[key]
    if key.startswith("bet365"):
        return "bet365"
    if key.startswith("betano"):
        return "betano"
    if key.startswith("onexbet") or key.startswith("1xbet"):
        return "onexbet"
    return None


def parse_markets(markets: object) -> str:
    parts = [p.strip().lower() for p in str(markets or "").split(",") if p.strip()]
    allowed = [p for p in parts if p in ALLOWED_MARKETS]
    if not allowed:
        allowed = ["h2h", "totals"]
    # Conservar orden estable y sin duplicados
    seen: list[str] = []
    for part in allowed:
        if part not in seen:
            seen.append(part)
    return ",".join(seen)


def sanitize_filename(value: object, fallback: str = "archivo") -> str:
    """Genera un nombre de archivo seguro sin rutas, acentos ni separadores."""
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return (text[:60] or fallback)


def read_secret(name: str) -> str:
    """Lee una clave de .env (os.environ) y, si falta, de st.secrets en Streamlit Cloud."""
    env_val = os.getenv(name, "")
    if isinstance(env_val, str) and env_val.strip():
        return env_val.strip()
    try:
        import streamlit as st

        secrets = st.secrets
        if name in secrets:
            return str(secrets[name]).strip()
    except Exception:
        return ""
    return ""


def public_error(exc: BaseException) -> str:
    """Tipo de error y mensaje saneado, sin traceback, URLs con claves ni rutas locales."""
    raw = str(exc or "")
    text = _URL_RE.sub("[url]", raw)
    text = _SECRET_RE.sub(r"\1=[redacted]", text)
    text = _PATH_RE.sub("[path]", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 160:
        text = text[:160] + "..."
    name = type(exc).__name__
    return f"{name}: {text}" if text else name


def load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT_DIR / ".env")
