"""Valida integridad SQLite, esquema minimo y regresiones bruscas de conteo de filas."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.security import ALLOWED_TABLES, assert_table  # noqa: E402

CRITICAL_TABLES = ("leagues", "teams", "matches", "player_match_stats", "team_match_stats", "odds_snapshots")


def _read_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()
        if not integrity or integrity[0] != "ok":
            raise RuntimeError(f"PRAGMA integrity_check fallo en {db_path.name}: {integrity}")
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise RuntimeError(f"PRAGMA foreign_key_check fallo en {db_path.name}: {len(fk_errors)} errores")

        existing = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = ALLOWED_TABLES - existing
        if missing:
            raise RuntimeError(f"Faltan tablas en {db_path.name}: {sorted(missing)}")

        counts: dict[str, int] = {}
        for table in sorted(ALLOWED_TABLES):
            safe_table = assert_table(table)
            counts[safe_table] = int(conn.execute(f"SELECT COUNT(*) FROM {safe_table}").fetchone()[0])
        return counts
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida integridad y conteos de stat.db")
    parser.add_argument("--db", type=Path, required=True, help="Ruta a la base SQLite a validar")
    parser.add_argument("--previous", type=Path, default=None, help="Base previa para detectar caidas")
    parser.add_argument(
        "--max-drop-pct",
        type=float,
        default=5.0,
        help="Caida porcentual maxima permitida en tablas criticas (default: 5.0)",
    )
    args = parser.parse_args()

    if not args.db.exists():
        raise RuntimeError(f"No existe la base: {args.db}")
    current = _read_counts(args.db)
    print(f"[OK] Integridad verificada: {args.db.name} -> {current}")

    if args.previous is not None:
        if not args.previous.exists():
            raise RuntimeError(f"No existe la base previa: {args.previous}")
        prev = _read_counts(args.previous)
        print(f"[INFO] Comparando contra previa: {args.previous.name} -> {prev}")
        allowed_ratio = max(0.0, 1.0 - (args.max_drop_pct / 100.0))
        for table in CRITICAL_TABLES:
            old_n = prev[table]
            new_n = current[table]
            if old_n > 0 and new_n < old_n * allowed_ratio:
                raise RuntimeError(
                    f"Caida inesperada en '{table}': antes={old_n}, ahora={new_n} "
                    f"(limite -{args.max_drop_pct:.1f}%)"
                )
        print("[OK] Conteos dentro del rango esperado")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
