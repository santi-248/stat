"""Prueba controlada del pipeline de coleccion sobre dos ligas."""

import sys

from src.collectors.odds_collector import OddsCollector
from src.collectors.stats_collector import StatsCollector
from src.database.db import get_connection
from src.security import assert_table, load_env, public_error


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_env()
    stats = StatsCollector()
    odds = OddsCollector()
    try:
        test_leagues = [
            ("ENG-Premier League", "2627"),
            ("ARG-Liga Profesional", "2026"),
        ]

        for league_id, season in test_leagues:
            try:
                stats.sync_league(league_id=league_id, season=season, max_new_matches=5)
            except Exception as exc:
                print(f"[WARN] {league_id}: stats fallidas ({public_error(exc)}).")
            try:
                odds.sync_league_odds(league_id=league_id)
            except Exception as exc:
                print(f"[WARN] {league_id}: cuotas fallidas ({public_error(exc)}).")
    finally:
        stats.close()
        odds.close()

    conn = get_connection()
    try:
        print("\n" + "=" * 50)
        print("RESUMEN DE DATOS EN stat.db")
        print("=" * 50)
        for table in [
            "leagues",
            "teams",
            "matches",
            "team_match_stats",
            "player_match_stats",
            "odds_snapshots",
        ]:
            safe_table = assert_table(table)
            count = conn.execute(f"SELECT COUNT(*) AS c FROM {safe_table}").fetchone()["c"]
            print(f"  - {safe_table}: {count} registros")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
