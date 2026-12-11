import pandas as pd
from src.database.db import get_connection
from src.engine.ev import analyze_match, scan_all_edges
from src.engine.filters import get_upcoming_matches

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 1000)


def main():
    conn = get_connection()

    print("=" * 75)
    print("1. ESCANEO GENERAL DE PICKS CON VALOR ESPERADO (EV >= 0%)")
    print("=" * 75)
    edges_df = scan_all_edges(conn, min_ev_pct=0.0, window=10)

    if edges_df.empty:
        print("No se encontraron picks con EV >= 0% en los partidos con cuotas.")
    else:
        cols = ["date", "match", "pick", "bookmaker", "odds", "fair_odds", "prob_model", "ev_pct", "kelly_pct"]
        print(edges_df[cols].head(15).to_string(index=False))

    print("\n" + "=" * 75)
    print("2. DETALLE DEL PRIMER PARTIDO CON CUOTAS + PLAYER PROPS DISPONIBLES")
    print("=" * 75)
    upcoming = get_upcoming_matches(conn, only_with_odds=True)
    if not upcoming.empty:
        sample = upcoming.iloc[0]
        detail = analyze_match(conn, sample, window=10)
        info = detail["match_info"]
        summary = detail["model_summary"]

        print(f"Partido: {info['home_team']} vs {info['away_team']} ({info['date']} - {info['league']})")
        print(f"Goles esperados (Poisson): {summary['lambda_home']} vs {summary['lambda_away']} | 1X2: {summary['h2h']}")

        if detail["market_edges"]:
            print("\nMercados evaluados:")
            print(pd.DataFrame(detail["market_edges"])[["pick", "bookmaker", "odds", "fair_odds", "prob_model", "ev_pct", "rationale"]].to_string(index=False))

        if detail["player_props"]:
            print("\nTop Player Props (min >= 45'):")
            print(pd.DataFrame(detail["player_props"]).head(8).to_string(index=False))
        else:
            print("\n(Aún no hay suficientes partidos jugados de estos dos equipos en player_match_stats; cuando corras más fechas aparecen acá).")


if __name__ == "__main__":
    main()