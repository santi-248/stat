import json
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
REPLACEMENTS_PATH = ROOT_DIR / "config" / "teamname_replacements.json"

_STOPWORDS = {
    "fc", "cf", "ca", "cr", "se", "sc", "ac", "cd", "club", "afc",
    "and", "the", "de", "da", "do", "du",
}
_GENERIC = {
    "united", "city", "real", "atletico", "sporting", "racing", "junior",
    "town", "hotspur", "wanderers", "albion", "hove", "club",
}
_TRANSLIT = str.maketrans(
    {
        "ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "Æ": "AE",
        "œ": "oe", "Œ": "OE", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D",
    }
)

FUZZY_MIN_SCORE = 0.90
FUZZY_MIN_MARGIN = 0.04


def normalize_text(name: str) -> str:
    """Elimina acentos, signos y prefijos habituales para comparar nombres."""
    text = str(name or "").translate(_TRANSLIT)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower().strip().replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    tokens = [t for t in text.split() if t not in _STOPWORDS]
    return " ".join(tokens) if tokens else " ".join(text.split())


def score_names(left: str, right: str) -> float:
    """Similitud 0-1. El subconjunto de tokens solo suma si el primer token coincide."""
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    ta, tb = a.split(), b.split()
    sa, sb = set(ta), set(tb)
    if not sa or not sb or not (sa <= sb or sb <= sa):
        return ratio
    short, long = (ta, tb) if len(sa) <= len(sb) else (tb, ta)
    distinctive = [t for t in short if t not in _GENERIC and len(t) >= 5]
    if distinctive and long and long[0] == short[0]:
        return max(ratio, 0.91)
    return ratio


class TeamMapper:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._cache_ready = False
        self._alias_exact: dict[str, int] = {}
        self._alias_norm: dict[str, int] = {}
        self._by_norm: dict[str, int] = {}
        self._entries: dict[tuple[int, str], None] = {}
        self._seed_from_json()
        self._reload_cache()

    def _seed_from_json(self) -> None:
        if not REPLACEMENTS_PATH.exists():
            return
        try:
            data = json.loads(REPLACEMENTS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for canonical, aliases in data.items():
            if not isinstance(canonical, str) or not isinstance(aliases, list):
                continue
            clean_canonical = canonical.strip()
            if not clean_canonical:
                continue
            team_id = self._get_or_create_canonical(clean_canonical)
            for alias in [clean_canonical, *aliases]:
                if not isinstance(alias, str) or not alias.strip():
                    continue
                self.conn.execute(
                    "INSERT OR IGNORE INTO team_aliases (alias_name, team_id, source) VALUES (?, ?, ?)",
                    (alias.strip()[:120], team_id, "seed_json"),
                )
        self.conn.commit()

    def _reload_cache(self) -> None:
        self._alias_exact = {}
        self._alias_norm = {}
        self._by_norm = {}
        self._entries = {}
        for row in self.conn.execute("SELECT team_id, normalized_key FROM teams"):
            self._by_norm[row["normalized_key"]] = row["team_id"]
            self._entries[(row["team_id"], row["normalized_key"])] = None
        for row in self.conn.execute("SELECT alias_name, team_id FROM team_aliases"):
            alias_name = str(row["alias_name"] or "")
            team_id = int(row["team_id"])
            self._alias_exact[alias_name] = team_id
            norm = normalize_text(alias_name)
            if norm:
                self._alias_norm.setdefault(norm, team_id)
                self._entries[(team_id, norm)] = None
        self._cache_ready = True

    def _get_or_create_canonical(self, canonical_name: str) -> int:
        clean = canonical_name.strip()[:120]
        norm = normalize_text(clean)
        row = self.conn.execute(
            "SELECT team_id FROM teams WHERE canonical_name = ? OR normalized_key = ?",
            (clean, norm),
        ).fetchone()
        if row:
            return int(row["team_id"])

        cur = self.conn.execute(
            "INSERT INTO teams (canonical_name, normalized_key) VALUES (?, ?)",
            (clean, norm),
        )
        self._cache_ready = False
        return int(cur.lastrowid)

    def _fuzzy_team_id(self, raw_name: str) -> int | None:
        if not self._cache_ready:
            self._reload_cache()
        norm = normalize_text(raw_name)
        if len(norm) < 4:
            return None
        exact = self._by_norm.get(norm) or self._alias_norm.get(norm)
        if exact is not None:
            return exact

        ranked: dict[int, float] = {}
        for team_id, candidate in self._entries:
            score = score_names(norm, candidate)
            if score > ranked.get(team_id, 0.0):
                ranked[team_id] = score
        if not ranked:
            return None
        ordered = sorted(ranked.items(), key=lambda item: item[1], reverse=True)
        best_id, best_score = ordered[0]
        second = ordered[1][1] if len(ordered) > 1 else 0.0
        if best_score >= FUZZY_MIN_SCORE and (best_score - second) >= FUZZY_MIN_MARGIN:
            return best_id
        return None

    def match_existing(self, raw_name: str) -> int | None:
        """Busca un equipo existente sin crear registros nuevos."""
        clean_raw = str(raw_name or "").strip()[:120]
        if not clean_raw:
            return None
        if not self._cache_ready:
            self._reload_cache()
        alias_id = self._alias_exact.get(clean_raw)
        if alias_id is not None:
            return alias_id
        return self._fuzzy_team_id(clean_raw)

    def link_alias(self, raw_name: str, team_id: int, source: str = "unknown") -> None:
        """Asocia un alias conocido a un equipo existente y actualiza la cache."""
        clean_raw = str(raw_name or "").strip()[:120]
        if not clean_raw:
            return
        try:
            team_id = int(team_id)
        except (TypeError, ValueError):
            return
        exists = self.conn.execute(
            "SELECT 1 FROM teams WHERE team_id = ? LIMIT 1",
            (team_id,),
        ).fetchone()
        if not exists:
            return
        if self._alias_exact.get(clean_raw) == team_id:
            return
        self.conn.execute(
            "INSERT OR IGNORE INTO team_aliases (alias_name, team_id, source) VALUES (?, ?, ?)",
            (clean_raw, team_id, str(source or "unknown")[:40]),
        )
        self.conn.commit()
        self._alias_exact[clean_raw] = team_id
        norm = normalize_text(clean_raw)
        if norm:
            self._alias_norm.setdefault(norm, team_id)
            self._entries[(team_id, norm)] = None

    def resolve(self, raw_name: str, source: str = "unknown") -> int:
        """Devuelve el team_id existente o registra uno nuevo si no hay cruce seguro."""
        clean_raw = str(raw_name or "").strip()[:120]
        if not clean_raw:
            raise ValueError("Nombre de equipo vacio")
        if not self._cache_ready:
            self._reload_cache()

        alias_id = self._alias_exact.get(clean_raw)
        if alias_id is not None:
            return alias_id

        team_id = self._fuzzy_team_id(clean_raw)
        if team_id is None:
            team_id = self._get_or_create_canonical(clean_raw)

        self.link_alias(clean_raw, team_id, source)
        return team_id
