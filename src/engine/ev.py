import sqlite3
import pandas as pd
from src.engine.filters import (
    get_league_baselines,
    get_player_history,
    get_team_history,
    get_upcoming_matches,
)
from src.engine.models import derive_match_probabilities, evaluate_player_props


def implied_probability(odds_decimal: float) -> float:
    return 1.0 / odds_decimal if odds_decimal > 0 else 0.0


def fair_odds(prob_model: float) -> float:
    return round(1.0 / prob_model, 2) if prob_model > 0 else 999.0


def expected_value(prob_model: float, odds_decimal: float) -> float:
    """Devuelve EV como proporción (ej. 0.085 = +8.5% EV)."""
    return (prob_model * odds_decimal) - 1.0


def quarter_kelly(prob_model: float, odds_decimal: float, cap: float = 0.05) -> float:
    """Fracción de bankroll sugerida bajo Quarter-Kelly con tope del 5%."""
    b = odds_decimal - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - prob_model
    full_k = (b * prob_model - q) / b
    return round(max(0.0, min(full_k * 0.25, cap)), 4)


def _best_odds_for_match(conn: sqlite3.Connection, match_id: str) -> pd.DataFrame:
    """Selecciona la mejor cuota disponible entre las casas cargadas para cada línea."""
    query = """
    SELECT
        market,
        selection,
        line,
        bookmaker,
        odds_decimal
    FROM odds_snapshots
    WHERE match_id = ?
    ORDER BY odds_decimal DESC
    """
    df = pd.read_sql_query(query, conn, params=[match_id])
    if df.empty:
        return df

    # Agrupar preservando line=None (para mercados h2h)
    df["line_key"] = df["line"].fillna(-1.0)
    best = (
        df.sort_values("odds_decimal", ascending=False)
        .groupby(["market", "selection", "line_key"], as_index=False)
        .first()
    )
    return best


def analyze_match(
    conn: sqlite3.Connection,
    match_row: pd.Series,
    window: int = 10,
) -> dict:
    """
    Analiza un partido programado completo: probabilidades del modelo,
    comparación contra cuotas de casas (EV%) y top player props del partido.
    """
    match_id = match_row["match_id"]
    league_id = match_row["league_id"]
    match_date = match_row["match_date"]
    home_id = int(match_row["home_team_id"])
    away_id = int(match_row["away_team_id"])
    home_name = match_row["home_team"]
    away_name = match_row["away_team"]

    baselines = get_league_baselines(conn, league_id, before_date=match_date)
    home_all = get_team_history(conn, home_id, before_date=match_date, venue="ALL", limit=window)
    away_all = get_team_history(conn, away_id, before_date=match_date, venue="ALL", limit=window)
    home_venue = get_team_history(conn, home_id, before_date=match_date, venue="HOME", limit=window)
    away_venue = get_team_history(conn, away_id, before_date=match_date, venue="AWAY", limit=window)

    probs = derive_match_probabilities(home_all, away_all, home_venue, away_venue, baselines)
    best_odds = _best_odds_for_match(conn, match_id)

    edges = []
    for _, orow in best_odds.iterrows():
        mkt = orow["market"]
        sel = orow["selection"]
        line = None if pd.isna(orow["line"]) else float(orow["line"])
        odds = float(orow["odds_decimal"])
        bookie = orow["bookmaker"]

        p_model = None
        pick_label = ""
        rationale = ""

        if mkt == "h2h" and sel in probs["h2h"]:
            p_model = probs["h2h"][sel]
            name_map = {"HOME": f"Gana {home_name}", "DRAW": "Empate", "AWAY": f"Gana {away_name}"}
            pick_label = f"1X2 - {name_map[sel]}"
            rationale = (
                f"xG/Goles proy.: {home_name} {probs['lambda_home']} - {probs['lambda_away']} {away_name} "
                f"(muestra L{window}: {probs['sample_sizes']['home']}L/{probs['sample_sizes']['away']}V)"
            )

        elif mkt == "totals" and line in probs["totals"] and sel in {"Over", "Under"}:
            p_model = probs["totals"][line][sel]
            pick_label = f"Goles {sel} {line}"
            rationale = (
                f"Total proy. λ={probs['lambda_total']} | {probs['totals_samples'][line]}"
            )

        if p_model is None or p_model <= 0:
            continue

        p_imp = implied_probability(odds)
        ev_val = expected_value(p_model, odds)

        edges.append({
            "match_id": match_id,
            "league": match_row["league_name"],
            "date": match_date,
            "match": f"{home_name} vs {away_name}",
            "pick": pick_label,
            "market": mkt,
            "selection": sel,
            "line": line,
            "bookmaker": bookie,
            "odds": round(odds, 2),
            "fair_odds": fair_odds(p_model),
            "prob_model": round(p_model, 4),
            "prob_implied": round(p_imp, 4),
            "ev_pct": round(ev_val * 100, 2),
            "kelly_pct": round(quarter_kelly(p_model, odds) * 100, 2),
            "rationale": rationale,
        })

    # Player props del partido (con mínimo 2 apariciones para muestras tempranas)
    home_players = evaluate_player_props(
        get_player_history(conn, home_id, before_date=match_date, min_minutes=45, limit=window),
        home_name,
        min_sample=2,
    )
    away_players = evaluate_player_props(
        get_player_history(conn, away_id, before_date=match_date, min_minutes=45, limit=window),
        away_name,
        min_sample=2,
    )

    return {
        "match_info": {
            "match_id": match_id,
            "league": match_row["league_name"],
            "date": match_date,
            "home_team": home_name,
            "away_team": away_name,
        },
        "model_summary": probs,
        "market_edges": sorted(edges, key=lambda x: x["ev_pct"], reverse=True),
        "player_props": sorted(home_players + away_players, key=lambda x: x["prob_model"], reverse=True),
    }


def scan_all_edges(
    conn: sqlite3.Connection,
    league_id: str | None = None,
    min_ev_pct: float = 0.0,
    window: int = 10,
) -> pd.DataFrame:
    """Barre todos los partidos próximos con cuotas y devuelve un ranking ordenado por EV%."""
    upcoming = get_upcoming_matches(conn, league_id=league_id, only_with_odds=True)
    all_edges = []
    for _, mrow in upcoming.iterrows():
        res = analyze_match(conn, mrow, window=window)
        all_edges.extend(res["market_edges"])

    if not all_edges:
        return pd.DataFrame()

    df = pd.DataFrame(all_edges)
    df = df[df["ev_pct"] >= min_ev_pct].sort_values("ev_pct", ascending=False).reset_index(drop=True)
    return df