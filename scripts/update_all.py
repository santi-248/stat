"""Actualizador incremental de stat.db para todas las competiciones objetivo."""

import argparse
import sys

from src.collectors.odds_collector import OddsCollector
from src.collectors.stats_collector import LEAGUES_CONFIG, StatsCollector
from src.security import load_env, public_error

# Competiciones activas a sincronizar en cada corrida automatica
ACTIVE_LEAGUES = [
    "ENG-Premier League",
    "ESP-La Liga",
    "ITA-Serie A",
    "FRA-Ligue 1",
    "INT-Champions League",
    "INT-Europa League",
    "INT-Conference League",
    "ARG-Liga Profesional",
    "ARG-Copa Argentina",
    "BRA-Serie A",
    "BRA-Copa do Brasil",
    "INT-Copa Libertadores",
    "INT-Copa Sudamericana",
]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_env()
    parser = argparse.ArgumentParser(description="Actualizador incremental de stat.db")
    parser.add_argument(
        "--mode",
        choices=["all", "odds", "stats"],
        default="all",
        help="Capa a sincronizar (default: all)",
    )
    parser.add_argument(
        "--max-matches",
        type=int,
        default=25,
        help="Maximo de partidos nuevos por liga para descargar box-score (default: 25)",
    )
    parser.add_argument(
        "--debug-books",
        action="store_true",
        help="Imprimir los bookmakers reales devueltos por The Odds API",
    )
    args = parser.parse_args()

    if args.mode in {"all", "stats"}:
        stats = None
        try:
            stats = StatsCollector()
            for lg in ACTIVE_LEAGUES:
                if lg not in LEAGUES_CONFIG:
                    continue
                try:
                    stats.sync_league(lg, max_new_matches=args.max_matches)
                except Exception as exc:
                    print(f"[WARN] {lg}: sincronizacion estadistica fallida ({public_error(exc)}).")
        except Exception as exc:
            print(f"[WARN] No se pudo iniciar el colector de estadisticas ({public_error(exc)}).")
        finally:
            if stats is not None:
                stats.close()

    if args.mode in {"all", "odds"}:
        odds = None
        try:
            odds = OddsCollector(debug_books=args.debug_books)
            for lg in ACTIVE_LEAGUES:
                try:
                    odds.sync_league_odds(lg)
                except Exception as exc:
                    print(f"[WARN] {lg}: sincronizacion de cuotas fallida ({public_error(exc)}).")
        except Exception as exc:
            print(f"[WARN] No se pudo iniciar el colector de cuotas ({public_error(exc)}).")
        finally:
            if odds is not None:
                odds.close()


if __name__ == "__main__":
    main()
