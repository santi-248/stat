"""Ejecucion de consola del motor EV+ y de los picks destacados."""

import sys
from datetime import date

import pandas as pd

from src.database.db import get_connection
from src.engine.ev import analyze_match, build_featured_picks, scan_all_edges
from src.engine.filters import get_upcoming_matches
from src.security import public_error

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 1000)


def main() -> None:
    conn = get_connection()
    try:
        print("=" * 75)
        print("1. ESCANEO GENERAL DE PICKS CON VALOR ESPERADO (EV >= 0%)")
        print("=" * 75)
        try:
            edges_df = scan_all_edges(conn, min_ev_pct=0.0, window=10)
        except Exception as exc:
            print(f"[WARN] Escaneo fallido ({public_error(exc)}).")
            edges_df = pd.DataFrame()

        if edges_df.empty:
            print("No se encontraron picks con EV >= 0% en los partidos con cuotas.")
        else:
            cols = [
                "date", "match", "pick", "bookmaker", "odds",
                "fair_odds", "prob_model", "ev_pct", "kelly_pct",
            ]
            print(edges_df[cols].head(15).to_string(index=False))

        print("\n" + "=" * 75)
        print("2. DETALLE DEL PRIMER PARTIDO CON CUOTAS + PLAYER PROPS DISPONIBLES")
        print("=" * 75)
        upcoming = get_upcoming_matches(
            conn,
            only_with_odds=True,
            from_date=date.today().isoformat(),
        )
        if not upcoming.empty:
            sample = upcoming.iloc[0]
            try:
                detail = analyze_match(conn, sample, window=10)
            except Exception as exc:
                print(f"[WARN] Analisis de partido fallido ({public_error(exc)}).")
                detail = None
            if detail:
                info = detail["match_info"]
                summary = detail["model_summary"]

                print(
                    f"Partido: {info['home_team']} vs {info['away_team']} "
                    f"({info['date']} - {info['league']})"
                )
                print(
                    f"Goles esperados (Poisson): {summary['lambda_home']} vs "
                    f"{summary['lambda_away']} | 1X2: {summary['h2h']}"
                )

                if detail["market_edges"]:
                    print("\nMercados evaluados:")
                    print(
                        pd.DataFrame(detail["market_edges"])[
                            ["pick", "bookmaker", "odds", "fair_odds", "prob_model", "ev_pct", "rationale"]
                        ].to_string(index=False)
                    )

                if detail["player_props"]:
                    print("\nTop Player Props (min >= 45'):")
                    print(pd.DataFrame(detail["player_props"]).head(8).to_string(index=False))
                else:
                    print("\n(Sin muestra suficiente de player_match_stats para estos equipos).")

        print("\n" + "=" * 75)
        print("3. PICKS DESTACADOS (frecuencia alta o EV+)")
        print("=" * 75)
        try:
            picks = build_featured_picks(conn, window=10, min_ev_pct=0.0)
        except Exception as exc:
            print(f"[WARN] Picks destacados fallidos ({public_error(exc)}).")
            picks = []
        if not picks:
            print("Sin picks destacados con los filtros actuales.")
        else:
            for pick in picks[:10]:
                print(
                    f"- {pick['entity']} | {pick['market']} | {pick['match']} ({pick['date']}) | "
                    f"{pick['freq_window']} | Prob {pick['prob_model']*100:.1f}%"
                )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
