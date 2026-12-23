"""Pruebas iniciales del esquema SQLite y validaciones de seguridad (sin red ni APIs)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.database.db import get_connection, init_db
from src.security import ALLOWED_TABLES, assert_table, valid_odds


def test_init_db_creates_expected_tables_and_indexes(tmp_path: Path) -> None:
    db_file = tmp_path / "test_stat.db"
    init_db(db_file)

    conn = get_connection(db_file)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert tables == set(ALLOWED_TABLES)

        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert {
            "idx_matches_league_date",
            "idx_matches_status",
            "idx_player_stats_name",
            "idx_odds_match",
        }.issubset(indexes)

        assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    finally:
        conn.close()


def test_foreign_keys_and_status_check_enforced(tmp_path: Path) -> None:
    db_file = tmp_path / "test_fk.db"
    init_db(db_file)

    conn = get_connection(db_file)
    try:
        conn.execute(
            "INSERT INTO leagues (league_id, name, region, source) VALUES (?, ?, ?, ?)",
            ("ENG-Premier League", "Premier League", "Europa", "FBref"),
        )
        conn.execute(
            "INSERT INTO teams (canonical_name, normalized_key) VALUES (?, ?)",
            ("Arsenal", "arsenal"),
        )
        conn.execute(
            "INSERT INTO teams (canonical_name, normalized_key) VALUES (?, ?)",
            ("Chelsea", "chelsea"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO matches (
                    match_id, league_id, season, match_date, status, home_team_id, away_team_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("m1", "ENG-Premier League", "2627", "2026-12-30", "INVALID", 1, 2),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO matches (
                    match_id, league_id, season, match_date, status, home_team_id, away_team_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("m2", "NO-EXISTE", "2627", "2026-12-30", "SCHEDULED", 1, 2),
            )
    finally:
        conn.close()


def test_assert_table_whitelist_and_valid_odds() -> None:
    assert assert_table("matches") == "matches"
    with pytest.raises(ValueError):
        assert_table("matches; DROP TABLE teams; --")

    assert valid_odds(1.01) is None
    assert valid_odds(0.5) is None
    assert valid_odds(-2.0) is None
    assert valid_odds(float("nan")) is None
    assert valid_odds(1.85) == 1.85
