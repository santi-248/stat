import numpy as np
import pandas as pd
from scipy.stats import poisson


def _shrunk_rate(series: pd.Series, prior: float, prior_weight: float = 4.0) -> float:
    """
    Suavizado bayesiano (shrinkage) hacia el promedio de la liga.
    Evita extremos irreales (ej. 0.0 o 5.0 goles) cuando la muestra tiene pocos partidos.
    """
    clean = series.dropna()
    n = len(clean)
    if n == 0:
        return prior
    return float((clean.sum() + prior * prior_weight) / (n + prior_weight))


def estimate_expected_goals(
    home_all: pd.DataFrame,
    away_all: pd.DataFrame,
    home_venue: pd.DataFrame,
    away_venue: pd.DataFrame,
    baselines: dict[str, float],
) -> tuple[float, float]:
    """
    Calcula lambda_home y lambda_away combinando forma general (60%) + condición local/visita (40%),
    ajustado por la fuerza ofensiva propia y fragilidad defensiva del rival.
    """
    mu_h = baselines["avg_home_goals"]
    mu_a = baselines["avg_away_goals"]
    mu_avg = (mu_h + mu_a) / 2.0

    # Tasas ofensivas y defensivas suavizadas
    h_gf_all = _shrunk_rate(home_all["goals_for"], mu_avg)
    h_ga_all = _shrunk_rate(home_all["goals_against"], mu_avg)
    h_gf_home = _shrunk_rate(home_venue["goals_for"], mu_h)
    h_ga_home = _shrunk_rate(home_venue["goals_against"], mu_a)

    a_gf_all = _shrunk_rate(away_all["goals_for"], mu_avg)
    a_ga_all = _shrunk_rate(away_all["goals_against"], mu_avg)
    a_gf_away = _shrunk_rate(away_venue["goals_for"], mu_a)
    a_ga_away = _shrunk_rate(away_venue["goals_against"], mu_h)

    # Índices relativos respecto a la media de la liga
    home_atk = 0.60 * (h_gf_all / mu_avg) + 0.40 * (h_gf_home / mu_h)
    home_def = 0.60 * (h_ga_all / mu_avg) + 0.40 * (h_ga_home / mu_a)

    away_atk = 0.60 * (a_gf_all / mu_avg) + 0.40 * (a_gf_away / mu_a)
    away_def = 0.60 * (a_ga_all / mu_avg) + 0.40 * (a_ga_away / mu_h)

    lambda_home = float(np.clip(mu_h * home_atk * away_def, 0.25, 4.50))
    lambda_away = float(np.clip(mu_a * away_atk * home_def, 0.20, 4.20))
    return lambda_home, lambda_away


def poisson_score_matrix(
    lambda_home: float,
    lambda_away: float,
    max_goals: int = 8,
    rho: float = -0.07,
) -> np.ndarray:
    """
    Matriz de probabilidad de marcadores exactos P(X=i, Y=j) con ajuste Dixon-Coles
    para marcadores bajos (0-0, 1-0, 0-1, 1-1).
    """
    goals = np.arange(0, max_goals + 1)
    p_home = poisson.pmf(goals, lambda_home)
    p_away = poisson.pmf(goals, lambda_away)
    matrix = np.outer(p_home, p_away)

    # Ajuste Dixon-Coles en la esquina superior izquierda (2x2)
    tau_00 = max(0.0, 1.0 - lambda_home * lambda_away * rho)
    tau_10 = max(0.0, 1.0 + lambda_away * rho)
    tau_01 = max(0.0, 1.0 + lambda_home * rho)
    tau_11 = max(0.0, 1.0 - rho)

    matrix[0, 0] *= tau_00
    matrix[1, 0] *= tau_10
    matrix[0, 1] *= tau_01
    matrix[1, 1] *= tau_11

    matrix /= matrix.sum()
    return matrix


def derive_match_probabilities(
    home_all: pd.DataFrame,
    away_all: pd.DataFrame,
    home_venue: pd.DataFrame,
    away_venue: pd.DataFrame,
    baselines: dict[str, float],
) -> dict:
    """
    Devuelve probabilidades híbridas (70% Poisson Dixon-Coles + 30% frecuencia empírica)
    para mercados 1X2, Totals (Over/Under) y BTTS, junto con las muestras de respaldo.
    """
    lam_h, lam_a = estimate_expected_goals(home_all, away_all, home_venue, away_venue, baselines)
    mat = poisson_score_matrix(lam_h, lam_a)

    # Probabilidades puras de Poisson
    p_home_pois = float(np.tril(mat, -1).sum())
    p_draw_pois = float(np.trace(mat))
    p_away_pois = float(np.triu(mat, 1).sum())

    # Frecuencias empíricas en las muestras recientes
    h_n = len(home_all)
    a_n = len(away_all)

    if h_n > 0 and a_n > 0:
        h_wins = int((home_all["goals_for"] > home_all["goals_against"]).sum())
        a_losses = int((away_all["goals_for"] < away_all["goals_against"]).sum())
        emp_home = (h_wins / h_n + a_losses / a_n) / 2.0

        h_draws = int((home_all["goals_for"] == home_all["goals_against"]).sum())
        a_draws = int((away_all["goals_for"] == away_all["goals_against"]).sum())
        emp_draw = (h_draws / h_n + a_draws / a_n) / 2.0

        h_losses = int((home_all["goals_for"] < home_all["goals_against"]).sum())
        a_wins = int((away_all["goals_for"] > away_all["goals_against"]).sum())
        emp_away = (h_losses / h_n + a_wins / a_n) / 2.0

        w_pois = 0.70
        p_home = w_pois * p_home_pois + (1 - w_pois) * emp_home
        p_draw = w_pois * p_draw_pois + (1 - w_pois) * emp_draw
        p_away = w_pois * p_away_pois + (1 - w_pois) * emp_away
        total_1x2 = p_home + p_draw + p_away
        p_home, p_draw, p_away = p_home / total_1x2, p_draw / total_1x2, p_away / total_1x2
    else:
        p_home, p_draw, p_away = p_home_pois, p_draw_pois, p_away_pois

    # Probabilidades de totales de goles (0.5 a 4.5)
    totals_probs = {}
    totals_samples = {}
    grid_i, grid_j = np.indices(mat.shape)
    total_goals_grid = grid_i + grid_j

    for line in [0.5, 1.5, 2.5, 3.5, 4.5]:
        p_over_pois = float(mat[total_goals_grid > line].sum())
        if h_n > 0 and a_n > 0:
            h_over = int(((home_all["goals_for"] + home_all["goals_against"]) > line).sum())
            a_over = int(((away_all["goals_for"] + away_all["goals_against"]) > line).sum())
            emp_over = (h_over / h_n + a_over / a_n) / 2.0
            p_over = 0.70 * p_over_pois + 0.30 * emp_over
            sample_txt = f"Over {line} en {h_over}/{h_n} (L) y {a_over}/{a_n} (V)"
        else:
            p_over = p_over_pois
            sample_txt = "Prior de liga (sin historial previo)"

        totals_probs[line] = {"Over": p_over, "Under": 1.0 - p_over}
        totals_samples[line] = sample_txt

    # Ambos anotan (BTTS)
    p_btts_yes = float(mat[1:, 1:].sum())

    return {
        "lambda_home": round(lam_h, 2),
        "lambda_away": round(lam_a, 2),
        "lambda_total": round(lam_h + lam_a, 2),
        "h2h": {"HOME": p_home, "DRAW": p_draw, "AWAY": p_away},
        "totals": totals_probs,
        "totals_samples": totals_samples,
        "btts": {"YES": p_btts_yes, "NO": 1.0 - p_btts_yes},
        "sample_sizes": {"home": h_n, "away": a_n},
    }


def evaluate_player_props(
    player_df: pd.DataFrame,
    team_name: str,
    min_sample: int = 3,
    upcoming_venue: str = "ALL",
) -> list[dict]:
    """
    Calcula frecuencias empíricas y probabilidad Poisson para mercados de jugadores
    (remates, remates al arco, faltas cometidas/recibidas y tarjetas amarillas)
    en apariciones de >= 45 min.
    """
    if player_df.empty:
        return []

    # (columna, etiqueta, líneas, frecuencia mínima opcional)
    props_specs = [
        ("shots", "Remates", [0.5, 1.5, 2.5], None),
        ("shots_on_target", "Remates al arco", [0.5, 1.5], None),
        ("fouls_committed", "Faltas cometidas", [0.5, 1.5], None),
        ("fouls_drawn", "Faltas recibidas", [0.5, 1.5], None),
        ("yellow_cards", "Tarjetas amarillas", [0.5], 0.35),
    ]

    results = []
    for player_name, grp in player_df.groupby("player_name"):
        n = len(grp)
        if n < min_sample:
            continue

        avg_min = round(float(grp["minutes"].mean()), 1)
        for col, label, lines, min_freq in props_specs:
            if col not in grp.columns:
                continue
            try:
                mean_val = float(grp[col].mean())
            except (TypeError, ValueError):
                continue
            if not np.isfinite(mean_val) or mean_val <= 0.15:
                continue

            for line in lines:
                hits = int((grp[col] > line).sum())
                emp_prob = hits / n
                if min_freq is not None and emp_prob < min_freq:
                    continue
                pois_prob = float(1.0 - poisson.cdf(int(line), mean_val))
                prob_model = round(0.55 * emp_prob + 0.45 * pois_prob, 4)

                venue_hits, venue_n = 0, 0
                venue_label = "Local" if upcoming_venue == "HOME" else "Visita" if upcoming_venue == "AWAY" else "Muestra"
                if "is_home" in grp.columns and upcoming_venue in {"HOME", "AWAY"}:
                    want_home = 1 if upcoming_venue == "HOME" else 0
                    venue_grp = grp[grp["is_home"].astype(int) == want_home]
                    venue_n = int(len(venue_grp))
                    venue_hits = int((venue_grp[col] > line).sum()) if venue_n else 0

                history = []
                ordered = grp.sort_values("match_date", ascending=False) if "match_date" in grp.columns else grp
                for _, hrow in ordered.iterrows():
                    raw_val = hrow[col]
                    numeric_val = None
                    try:
                        if pd.notna(raw_val):
                            numeric_val = float(raw_val)
                    except (TypeError, ValueError):
                        numeric_val = None
                    if numeric_val is not None and not np.isfinite(numeric_val):
                        numeric_val = None
                    value = int(numeric_val) if numeric_val is not None else 0
                    is_home = 0
                    try:
                        if "is_home" in hrow.index and pd.notna(hrow["is_home"]):
                            is_home = int(hrow["is_home"])
                    except (TypeError, ValueError):
                        is_home = 0
                    opponent = "-"
                    if "opponent" in hrow.index and pd.notna(hrow["opponent"]):
                        opponent = str(hrow["opponent"])
                    minutes = 0
                    try:
                        if "minutes" in hrow.index and pd.notna(hrow["minutes"]):
                            minutes = int(hrow["minutes"])
                    except (TypeError, ValueError):
                        minutes = 0
                    date_txt = str(hrow["match_date"])[:10] if "match_date" in hrow.index else "-"
                    history.append({
                        "date": date_txt,
                        "opponent": opponent,
                        "venue": "L" if is_home == 1 else "V",
                        "minutes": minutes,
                        "value": value,
                        "hit": bool(numeric_val > line) if numeric_val is not None else False,
                    })

                if min_freq is not None or prob_model >= 0.50:
                    results.append({
                        "team": team_name,
                        "player": player_name,
                        "market": f"{label} Over {line}",
                        "stat_key": col,
                        "line": line,
                        "avg_per_match": round(mean_val, 2),
                        "avg_minutes": avg_min,
                        "hits": f"{hits}/{n}",
                        "hits_n": hits,
                        "sample_n": n,
                        "venue_label": venue_label,
                        "venue_hits": venue_hits,
                        "venue_n": venue_n,
                        "history": history,
                        "prob_model": prob_model,
                        "fair_odds": round(1.0 / prob_model, 2),
                    })

    return sorted(results, key=lambda x: x["prob_model"], reverse=True)