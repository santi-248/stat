import json
import re
import unicodedata
from pathlib import Path
import sqlite3

ROOT_DIR = Path(__file__).resolve().parents[2]
REPLACEMENTS_PATH = ROOT_DIR / "config" / "teamname_replacements.json"


def normalize_text(name: str) -> str:
    """Elimina acentos, signos y prefijos/sufijos comunes para comparación."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    text = text.lower().strip()
    text = re.sub(r"[^\w\s]", " ", text)
    # Quitar siglas habituales al inicio o final
    tokens = [t for t in text.split() if t not in {"fc", "cf", "ca", "cr", "se", "sc", "ac", "cd", "club"}]
    return " ".join(tokens) if tokens else text


class TeamMapper:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._seed_from_json()

    def _seed_from_json(self) -> None:
        if not REPLACEMENTS_PATH.exists():
            return
        data = json.loads(REPLACEMENTS_PATH.read_text(encoding="utf-8"))
        for canonical, aliases in data.items():
            team_id = self._get_or_create_canonical(canonical)
            for alias in [canonical, *aliases]:
                self.conn.execute(
                    "INSERT OR IGNORE INTO team_aliases (alias_name, team_id, source) VALUES (?, ?, ?)",
                    (alias.strip(), team_id, "seed_json"),
                )
        self.conn.commit()

    def _get_or_create_canonical(self, canonical_name: str) -> int:
        norm = normalize_text(canonical_name)
        row = self.conn.execute(
            "SELECT team_id FROM teams WHERE canonical_name = ? OR normalized_key = ?",
            (canonical_name.strip(), norm),
        ).fetchone()
        if row:
            return row["team_id"]

        cur = self.conn.execute(
            "INSERT INTO teams (canonical_name, normalized_key) VALUES (?, ?)",
            (canonical_name.strip(), norm),
        )
        return cur.lastrowid

    def resolve(self, raw_name: str, source: str = "unknown") -> int:
        """Devuelve el team_id existente o registra uno nuevo si no existía."""
        clean_raw = raw_name.strip()

        # 1. Búsqueda exacta en alias registrados
        alias_row = self.conn.execute(
            "SELECT team_id FROM team_aliases WHERE alias_name = ?",
            (clean_raw,),
        ).fetchone()
        if alias_row:
            return alias_row["team_id"]

        # 2. Búsqueda por clave normalizada (ej. "São Paulo" -> "sao paulo")
        norm = normalize_text(clean_raw)
        team_row = self.conn.execute(
            "SELECT team_id FROM teams WHERE normalized_key = ?",
            (norm,),
        ).fetchone()

        if team_row:
            team_id = team_row["team_id"]
        else:
            team_id = self._get_or_create_canonical(clean_raw)

        self.conn.execute(
            "INSERT OR IGNORE INTO team_aliases (alias_name, team_id, source) VALUES (?, ?, ?)",
            (clean_raw, team_id, source),
        )
        self.conn.commit()
        return team_id