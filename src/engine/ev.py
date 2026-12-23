import hashlib
import math
import sqlite3
from datetime import date, timedelta

import pandas as pd

from src.engine.filters import (
    get_league_baselines,
    get_player_history,
    get_team_history,
    get_upcoming_matches,
)
from src.engine.models import derive_match_probabilities, evaluate_player_props
from src.security import (
    CANONICAL_BOOKS,
    clamp_float,
    clamp_int,
    public_error,
    valid_league_id,
    valid_market_kind,
    valid_match_id,
    valid_odds,
)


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


def _line_key(value) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return round(float(value), 2)


def _all_odds_for_match(conn: sqlite3.Connection, match_id: str) -> pd.DataFrame:
    """Todas las cuotas de Bet365, Betano y 1xBet, sin quedarse solo con la mejor."""
    safe_match_id = valid_match_id(match_id)
    if not safe_match_id:
        return pd.DataFrame(columns=["market", "selection", "line", "bookmaker", "odds_decimal"])
    query = """
    SELECT market, selection, line, bookmaker, odds_decimal
    FROM odds_snapshots
    WHERE match_id = ?
      AND bookmaker IN (?, ?, ?)
    """
    try:
        return pd.read_sql_query(query, conn, params=[safe_match_id, *CANONICAL_BOOKS])
    except sqlite3.Error:
        return pd.DataFrame(columns=["market", "selection", "line", "bookmaker", "odds_decimal"])


def _odds_index(df: pd.DataFrame) -> dict[tuple, dict[str, float]]:
    index: dict[tuple, dict[str, float]] = {}
    if df is None or df.empty:
        return index
    for _, row in df.iterrows():
        book = str(row["bookmaker"])
        if book not in CANONICAL_BOOKS:
            continue
        price = valid_odds(row["odds_decimal"])
        if price is None:
            continue
        key = (str(row["market"]), str(row["selection"]), _line_key(row["line"]))
        index.setdefault(key, {})[book] = price
    return index


def _books_payload(prob: float, quotes: dict[str, float]) -> tuple[dict, str | None, float | None]:
    books = {}
    best_name = None
    best_price = -1.0
    best_ev = None
    for book in CANONICAL_BOOKS:
        price = quotes.get(book)
        if price is None:
            books[book] = None
            continue
        ev_pct = round(expected_value(prob, price) * 100, 2)
        books[book] = {"odds": round(price, 2), "ev_pct": ev_pct}
        if price > best_price:
            best_price = price
            best_name = book
            best_ev = ev_pct
    return books, best_name, best_ev


def _frac(label: str, hits: int, sample: int) -> str:
    if sample <= 0:
        return f"{label}: 0/0 (0%)"
    pct = round(100 * hits / sample)
    return f"{label}: {hits}/{sample} ({pct}%)"


def _worthy(
    hits: int,
    sample: int,
    prob: float,
    best_ev: float | None,
    min_ev: float,
    entity_type: str = "team",
) -> bool:
    rate = (hits / sample) if sample else 0.0
    if entity_type == "player":
        # ScoutPicks: una muestra corta es válida si la frecuencia histórica es alta.
        if sample >= 2 and rate >= 0.75:
            return True
    else:
        if sample >= 4 and rate >= 0.60:
            return True
    if best_ev is not None and best_ev >= min_ev:
        return True
    if sample >= 4 and prob >= 0.65:
        return True
    return False


def _pick_id(match_id: str, entity: str, market: str) -> str:
    raw = f"{match_id}|{entity}|{market}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def _team_history_rows(df: pd.DataFrame, mode: str, line: float | None, selection: str, team_name: str) -> list[dict]:
    rows = []
    if df is None or df.empty:
        return rows
    ordered = df.sort_values("match_date", ascending=False)
    for _, item in ordered.iterrows():
        gf = int(item["goals_for"])
        ga = int(item["goals_against"])
        venue = "L" if int(item["is_home"]) == 1 else "V"
        if mode == "1x2":
            value = f"{gf}-{ga}"
            if selection == "DRAW":
                hit = gf == ga
            else:
                hit = gf > ga
        elif mode == "totals":
            total = gf + ga
            value = str(total)
            hit = total > float(line) if selection == "Over" else total < float(line)
        else:
            value = f"{gf}-{ga}"
            both = gf > 0 and ga > 0
            hit = both if selection == "YES" else not both
        rows.append({
            "date": str(item["match_date"])[:10],
            "team": team_name,
            "opponent": str(item["opponent"]) if pd.notna(item.get("opponent")) else "-",
            "venue": venue,
            "minutes": "-",
            "value": value,
            "hit": bool(hit),
        })
    return rows


def _count(df: pd.DataFrame, mask) -> tuple[int, int]:
    if df is None or df.empty:
        return 0, 0
    return int(mask.sum()), int(len(df))


def analyze_match(
    conn: sqlite3.Connection,
    match_row: pd.Series,
    window: int = 10,
) -> dict:
    """Analiza un partido: modelo, cuotas de cada casa y player props."""
    window = clamp_int(window, 5, 30, 10)
    raw_match_id = match_row["match_id"]
    match_id = valid_match_id(raw_match_id)
    if not match_id:
        raise ValueError("Identificador de partido invalido")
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
    odds_df = _all_odds_for_match(conn, match_id)
    quotes = _odds_index(odds_df)

    edges = []
    for (market, selection, line), by_book in quotes.items():
        for book, odds in by_book.items():
            p_model = None
            pick_label = ""
            rationale = ""
            if market == "h2h" and selection in probs["h2h"]:
                p_model = probs["h2h"][selection]
                name_map = {"HOME": f"Gana {home_name}", "DRAW": "Empate", "AWAY": f"Gana {away_name}"}
                pick_label = f"1X2 - {name_map[selection]}"
                rationale = (
                    f"xG/Goles proy.: {home_name} {probs['lambda_home']} - {probs['lambda_away']} {away_name} "
                    f"(muestra L{window}: {probs['sample_sizes']['home']}L/{probs['sample_sizes']['away']}V)"
                )
            elif market == "totals" and line in probs["totals"] and selection in {"Over", "Under"}:
                p_model = probs["totals"][line][selection]
                pick_label = f"Goles {selection} {line}"
                rationale = f"Total proy. λ={probs['lambda_total']} | {probs['totals_samples'][line]}"
            elif market == "btts" and selection in probs["btts"]:
                p_model = probs["btts"][selection]
                pick_label = f"BTTS {selection}"
                rationale = "Poisson Dixon-Coles sobre el marcador exacto"

            if p_model is None or p_model <= 0:
                continue
            group_books, best_name, best_ev = _books_payload(p_model, by_book)
            best_odds = None
            if best_name is not None:
                best_odds = group_books[best_name]["odds"]
            edges.append({
                "match_id": match_id,
                "league": match_row["league_name"],
                "date": match_date,
                "match": f"{home_name} vs {away_name}",
                "pick": pick_label,
                "market": market,
                "selection": selection,
                "line": line,
                "bookmaker": book,
                "odds": round(odds, 2),
                "fair_odds": fair_odds(p_model),
                "prob_model": round(p_model, 4),
                "prob_implied": round(implied_probability(odds), 4),
                "ev_pct": round(expected_value(p_model, odds) * 100, 2),
                "kelly_pct": round(quarter_kelly(p_model, odds) * 100, 2),
                "rationale": rationale,
                "books": group_books,
                "best_book": best_name,
                "best_odds": best_odds,
                "ev_pct_best": best_ev,
            })

    home_players = evaluate_player_props(
        get_player_history(conn, home_id, before_date=match_date, min_minutes=45, limit=window),
        home_name,
        min_sample=2,
        upcoming_venue="HOME",
    )
    away_players = evaluate_player_props(
        get_player_history(conn, away_id, before_date=match_date, min_minutes=45, limit=window),
        away_name,
        min_sample=2,
        upcoming_venue="AWAY",
    )

    return {
        "match_info": {
            "match_id": match_id,
            "league": match_row["league_name"],
            "league_id": league_id,
            "date": match_date,
            "home_team": home_name,
            "away_team": away_name,
            "home_team_id": home_id,
            "away_team_id": away_id,
        },
        "model_summary": probs,
        "samples": {
            "home_all": home_all,
            "away_all": away_all,
            "home_venue": home_venue,
            "away_venue": away_venue,
        },
        "quotes": quotes,
        "market_edges": sorted(edges, key=lambda x: x["ev_pct"], reverse=True),
        "player_props": sorted(home_players + away_players, key=lambda x: x["prob_model"], reverse=True),
    }


def _make_pick(base: dict, quotes: dict, prob: float, hits: int, sample: int, min_ev: float) -> dict | None:
    books, best_name, best_ev = _books_payload(prob, quotes)
    if not _worthy(hits, sample, prob, best_ev, min_ev, str(base.get("entity_type") or "team")):
        return None
    base.update({
        "prob_model": round(prob, 4),
        "fair_odds": fair_odds(prob),
        "books": books,
        "best_book": best_name,
        "ev_pct_best": best_ev,
        "hits_n": hits,
        "sample_n": sample,
    })
    return base


def _team_picks(analysis: dict, window: int, min_ev: float) -> list[dict]:
    info = analysis["match_info"]
    summary = analysis["model_summary"]
    samples = analysis["samples"]
    quotes = analysis["quotes"]
    home_all = samples["home_all"]
    away_all = samples["away_all"]
    home_venue = samples["home_venue"]
    away_venue = samples["away_venue"]
    picks = []

    def add_result(selection: str, label: str, overall: pd.DataFrame, venue_df: pd.DataFrame, venue_label: str, entity: str):
        if selection == "DRAW":
            hits, sample = _count(home_all, home_all["goals_for"] == home_all["goals_against"]) if not home_all.empty else (0, 0)
            venue_hits, venue_n = _count(away_all, away_all["goals_for"] == away_all["goals_against"]) if not away_all.empty else (0, 0)
            freq_window = _frac(f"Local L{window}", hits, sample)
            freq_venue = _frac(f"Visita L{window}", venue_hits, venue_n)
            history = _team_history_rows(home_all, "1x2", None, "DRAW", info["home_team"])
            history += _team_history_rows(away_all, "1x2", None, "DRAW", info["away_team"])
            sample_for_gate = sample
            hits_for_gate = hits
        else:
            if overall.empty:
                hits, sample = 0, 0
            else:
                hits, sample = _count(overall, overall["goals_for"] > overall["goals_against"])
            if venue_df.empty:
                venue_hits, venue_n = 0, 0
            else:
                venue_hits, venue_n = _count(venue_df, venue_df["goals_for"] > venue_df["goals_against"])
            freq_window = _frac(f"L{window}", hits, sample)
            freq_venue = _frac(venue_label, venue_hits, venue_n)
            history = _team_history_rows(overall, "1x2", None, selection, entity)
            hits_for_gate, sample_for_gate = hits, sample
        avg_goals = 0.0
        if not overall.empty and selection != "DRAW":
            avg_goals = float(overall["goals_for"].mean())
        elif not home_all.empty:
            avg_goals = float((home_all["goals_for"] + home_all["goals_against"]).mean())
        market = f"1X2 {label}"
        built = _make_pick(
            {
                "pick_id": _pick_id(info["match_id"], entity, market),
                "entity_type": "team",
                "entity": entity,
                "team": entity,
                "league": info["league"],
                "match_id": info["match_id"],
                "match": f"{info['home_team']} vs {info['away_team']}",
                "date": info["date"],
                "market": market,
                "market_code": "h2h",
                "freq_window": freq_window,
                "freq_venue": freq_venue,
                "freq_avg": f"Prom: {avg_goals:.1f}/partido",
                "history": history,
            },
            quotes.get(("h2h", selection, None), {}),
            summary["h2h"][selection],
            hits_for_gate,
            sample_for_gate,
            min_ev,
        )
        if built:
            picks.append(built)

    add_result("HOME", f"Gana {info['home_team']}", home_all, home_venue, "Local", info["home_team"])
    add_result("DRAW", "Empate", home_all, away_all, "Visita", "Empate")
    add_result("AWAY", f"Gana {info['away_team']}", away_all, away_venue, "Visita", info["away_team"])

    total_candidates = []
    for line, probs in summary["totals"].items():
        if home_all.empty or away_all.empty:
            h_hits, h_n = 0, 0
            a_hits, a_n = 0, 0
        else:
            h_hits, h_n = _count(home_all, (home_all["goals_for"] + home_all["goals_against"]) > line)
            a_hits, a_n = _count(away_all, (away_all["goals_for"] + away_all["goals_against"]) > line)
        for selection, side_hits in (("Over", h_hits), ("Under", h_n - h_hits)):
            if selection == "Under":
                side_hits = h_n - h_hits
                away_hits = a_n - a_hits
            else:
                away_hits = a_hits
            market = f"Goles {selection} {line}"
            avg_total = 0.0
            if h_n and a_n:
                avg_total = float(
                    ((home_all["goals_for"] + home_all["goals_against"]).mean()
                     + (away_all["goals_for"] + away_all["goals_against"]).mean()) / 2
                )
            history = _team_history_rows(home_all, "totals", line, selection, info["home_team"])
            history += _team_history_rows(away_all, "totals", line, selection, info["away_team"])
            built = _make_pick(
                {
                    "pick_id": _pick_id(info["match_id"], market, market),
                    "entity_type": "team",
                    "entity": f"{info['home_team']} vs {info['away_team']}",
                    "team": "",
                    "league": info["league"],
                    "match_id": info["match_id"],
                    "match": f"{info['home_team']} vs {info['away_team']}",
                    "date": info["date"],
                    "market": market,
                    "market_code": "totals",
                    "freq_window": _frac(f"Local L{window}", side_hits, h_n),
                    "freq_venue": _frac(f"Visita L{window}", away_hits, a_n),
                    "freq_avg": f"Prom: {avg_total:.1f} goles",
                    "history": history,
                },
                quotes.get(("totals", selection, _line_key(line)), {}),
                probs[selection],
                side_hits,
                h_n,
                min_ev,
            )
            if built:
                rank = built["ev_pct_best"] if built["ev_pct_best"] is not None else -100
                total_candidates.append((rank, built["prob_model"], built))
    total_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    picks.extend(item[2] for item in total_candidates[:2])

    if not home_all.empty:
        btts_h, btts_hn = _count(home_all, (home_all["goals_for"] > 0) & (home_all["goals_against"] > 0))
    else:
        btts_h, btts_hn = 0, 0
    if not away_all.empty:
        btts_a, btts_an = _count(away_all, (away_all["goals_for"] > 0) & (away_all["goals_against"] > 0))
    else:
        btts_a, btts_an = 0, 0
    for selection, hits, sample in (
        ("YES", btts_h, btts_hn),
        ("NO", btts_hn - btts_h, btts_hn),
    ):
        away_hits = btts_a if selection == "YES" else btts_an - btts_a
        market = f"BTTS {'Si' if selection == 'YES' else 'No'}"
        history = _team_history_rows(home_all, "btts", None, selection, info["home_team"])
        history += _team_history_rows(away_all, "btts", None, selection, info["away_team"])
        built = _make_pick(
            {
                "pick_id": _pick_id(info["match_id"], market, market),
                "entity_type": "team",
                "entity": f"{info['home_team']} vs {info['away_team']}",
                "team": "",
                "league": info["league"],
                "match_id": info["match_id"],
                "match": f"{info['home_team']} vs {info['away_team']}",
                "date": info["date"],
                "market": market,
                "market_code": "btts",
                "freq_window": _frac(f"Local L{window}", hits, sample),
                "freq_venue": _frac(f"Visita L{window}", away_hits, btts_an),
                "freq_avg": f"Prom: {summary['lambda_total']:.1f} goles",
                "history": history,
            },
            quotes.get(("btts", selection, None), {}),
            summary["btts"][selection],
            hits,
            sample,
            min_ev,
        )
        if built:
            picks.append(built)
    return picks


def _player_picks(analysis: dict, window: int, min_ev: float) -> list[dict]:
    info = analysis["match_info"]
    def _prop_rank(prop: dict) -> tuple:
        sample = prop["sample_n"] or 0
        rate = (prop["hits_n"] / sample) if sample else 0.0
        strict = 1 if sample >= 4 and rate >= 0.60 else 0
        return (strict, prop["line"] if strict else 0, prop["prob_model"])

    grouped: dict[tuple, dict] = {}
    for prop in analysis["player_props"]:
        key = (prop["player"], str(prop.get("stat_key") or prop["market"]))
        current = grouped.get(key)
        if current is None or _prop_rank(prop) > _prop_rank(current):
            grouped[key] = prop
    picks = []
    for prop in grouped.values():
        market = prop["market"]
        built = _make_pick(
            {
                "pick_id": _pick_id(info["match_id"], prop["player"], market),
                "entity_type": "player",
                "entity": prop["player"],
                "team": prop["team"],
                "league": info["league"],
                "match_id": info["match_id"],
                "match": f"{info['home_team']} vs {info['away_team']}",
                "date": info["date"],
                "market": market,
                "market_code": "player",
                "freq_window": _frac(f"L{prop['sample_n']}", prop["hits_n"], prop["sample_n"]),
                "freq_venue": _frac(prop["venue_label"], prop["venue_hits"], prop["venue_n"]),
                "freq_avg": f"Prom: {prop['avg_per_match']}/partido",
                "history": prop.get("history") or [],
            },
            {},
            prop["prob_model"],
            prop["hits_n"],
            prop["sample_n"],
            min_ev,
        )
        if built:
            picks.append(built)

    def _solidity(item: dict) -> tuple:
        sample = int(item.get("sample_n") or 0)
        hits = int(item.get("hits_n") or 0)
        rate = (hits / sample) if sample else 0.0
        return (sample, rate, float(item.get("prob_model") or 0.0))

    picks.sort(key=_solidity, reverse=True)
    return picks[:3]


def _market_kind(pick: dict) -> str:
    if pick["entity_type"] == "player":
        if "Tarjetas" in pick["market"]:
            return "CARDS"
        if "Faltas" in pick["market"]:
            return "FOULS"
        if "Remates al arco" in pick["market"]:
            return "SOT"
        return "SHOTS"
    code = pick.get("market_code")
    if code == "h2h":
        return "1X2"
    if code == "totals":
        return "GOALS"
    if code == "btts":
        return "BTTS"
    return "TEAM"


def build_featured_picks(
    conn: sqlite3.Connection,
    league_id: str | None = None,
    window: int = 10,
    min_ev_pct: float = 0.0,
    market_kind: str = "ALL",
) -> list[dict]:
    """Tablero de picks con frecuencia alta o EV+ y cuotas de las tres casas."""
    window = clamp_int(window, 5, 30, 10)
    min_ev = clamp_float(min_ev_pct, -20, 50, 0.0)
    league = valid_league_id(league_id) if league_id else None
    if league_id and league is None:
        return []
    kind = valid_market_kind(market_kind)

    upcoming = get_upcoming_matches(
        conn,
        league_id=league,
        only_with_odds=False,
        from_date=date.today().isoformat(),
    )
    if upcoming.empty:
        return []
    horizon = (date.today() + timedelta(days=12)).isoformat()
    soon = upcoming[upcoming["match_date"] <= horizon]
    pool = (soon if not soon.empty else upcoming).head(16)

    picks: list[dict] = []
    for _, match_row in pool.iterrows():
        try:
            analysis = analyze_match(conn, match_row, window=window)
        except Exception as exc:
            safe_id = valid_match_id(match_row.get("match_id")) or "desconocido"
            print(f"[WARN] Partido {safe_id} omitido ({public_error(exc)}).")
            continue
        picks.extend(_team_picks(analysis, window, min_ev))
        picks.extend(_player_picks(analysis, window, min_ev))

    if min_ev > 0:
        picks = [
            p for p in picks
            if p.get("ev_pct_best") is not None and p["ev_pct_best"] >= min_ev
        ]

    if kind == "TEAM":
        picks = [p for p in picks if p["entity_type"] == "team"]
    elif kind == "PLAYER":
        picks = [p for p in picks if p["entity_type"] == "player"]
    elif kind != "ALL":
        picks = [p for p in picks if _market_kind(p) == kind]

    def team_sort_key(pick: dict) -> tuple:
        ev = pick["ev_pct_best"] if pick["ev_pct_best"] is not None else -100.0
        return (ev, pick["prob_model"])

    def player_sort_key(pick: dict) -> tuple:
        # Primero los picks con muestra más grande y mayor porcentaje de acierto.
        sample = int(pick.get("sample_n") or 0)
        hits = int(pick.get("hits_n") or 0)
        rate = (hits / sample) if sample else 0.0
        return (sample, rate, float(pick.get("prob_model") or 0.0))

    team_picks = [p for p in picks if p["entity_type"] == "team"]
    player_picks = [p for p in picks if p["entity_type"] == "player"]
    team_picks.sort(key=team_sort_key, reverse=True)
    player_picks.sort(key=player_sort_key, reverse=True)
    if kind == "ALL":
        return team_picks[:20] + player_picks[:20]
    if kind == "PLAYER":
        return player_picks[:40]
    if kind == "TEAM":
        return team_picks[:40]
    return team_picks[:40] + player_picks[:40]


def scan_all_edges(
    conn: sqlite3.Connection,
    league_id: str | None = None,
    min_ev_pct: float = 0.0,
    window: int = 10,
) -> pd.DataFrame:
    """Barre partidos próximos con cuotas y devuelve cada casa, no solo la mejor."""
    window = clamp_int(window, 5, 30, 10)
    min_ev = clamp_float(min_ev_pct, -20, 50, 0.0)
    league = valid_league_id(league_id) if league_id else None
    if league_id and league is None:
        return pd.DataFrame()
    upcoming = get_upcoming_matches(
        conn,
        league_id=league,
        only_with_odds=True,
        from_date=date.today().isoformat(),
    )
    if upcoming.empty:
        return pd.DataFrame()
    horizon = (date.today() + timedelta(days=12)).isoformat()
    soon = upcoming[upcoming["match_date"] <= horizon]
    pool = (soon if not soon.empty else upcoming).head(16)

    all_edges = []
    for _, mrow in pool.iterrows():
        try:
            res = analyze_match(conn, mrow, window=window)
        except Exception as exc:
            safe_id = valid_match_id(mrow.get("match_id")) or "desconocido"
            print(f"[WARN] Partido {safe_id} omitido ({public_error(exc)}).")
            continue
        all_edges.extend(res["market_edges"])

    if not all_edges:
        return pd.DataFrame()
    df = pd.DataFrame(all_edges)
    return df[df["ev_pct"] >= min_ev].sort_values("ev_pct", ascending=False).reset_index(drop=True)
