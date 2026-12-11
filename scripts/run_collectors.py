from src.collectors.stats_collector import StatsCollector
from src.collectors.odds_collector import OddsCollector
from src.database.db import get_connection


def main():
    stats = StatsCollector()
    odds = OddsCollector()

    # Prueba controlada sobre 2 ligas para validar el pipeline completo
    test_leagues = [
        ("ENG-Premier League", "2627"),
        ("ARG-Liga Profesional", "2026"),
    ]

    for league_id, season in test_leagues:
        stats.sync_league(league_id=league_id, season=season, max_new_matches=5)
        odds.sync_league_odds(league_id=league_id)

    # Resumen rápido de lo guardado en SQLite
    conn = get_connection()
    print("\n" + "=" * 50)
    print("RESUMEN DE DATOS EN stat.db")
    print("=" * 50)
    for table in ["leagues", "teams", "matches", "team_match_stats", "player_match_stats", "odds_snapshots"]:
        count = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
        print(f"  - {table}: {count} registros")


if __name__ == "__main__":
    main()