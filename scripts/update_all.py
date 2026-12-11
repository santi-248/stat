import argparse
from src.collectors.odds_collector import OddsCollector
from src.collectors.stats_collector import LEAGUES_CONFIG, StatsCollector

# Competiciones activas a sincronizar en cada corrida automática
ACTIVE_LEAGUES = [
    "ENG-Premier League",
    "ESP-La Liga",
    "ITA-Serie A",
    "FRA-Ligue 1",
    "INT-Champions League",
    "INT-Europa League",
    "INT-Conference League",
    "ARG-Liga Profesional",
    "BRA-Serie A",
    "INT-Copa Libertadores",
    "INT-Copa Sudamericana",
]


def main():
    parser = argparse.ArgumentParser(description="Actualizador incremental de stat.db")
    parser.add_argument(
        "--mode",
        choices=["all", "odds", "stats"],
        default="all",
        help="Qué capa sincronizar (default: all)",
    )
    parser.add_argument(
        "--max-matches",
        type=int,
        default=6,
        help="Máximo de partidos nuevos por liga para descargar box-score",
    )
    args = parser.parse_args()

    if args.mode in {"all", "stats"}:
        stats = StatsCollector()
        for lg in ACTIVE_LEAGUES:
            if lg in LEAGUES_CONFIG:
                stats.sync_league(lg, max_new_matches=args.max_matches)

    if args.mode in {"all", "odds"}:
        odds = OddsCollector()
        for lg in ACTIVE_LEAGUES:
            odds.sync_league_odds(lg)


if __name__ == "__main__":
    main()