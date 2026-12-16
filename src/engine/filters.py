import sqlite3

import pandas as pd

from src.security import clamp_int, valid_date, valid_league_id, valid_venue


def get_upcoming_matches(
    conn: sqlite3.Connection,
    league_id: str | None = None,
    only_with_odds: bool = False,
    from_date: str | None = None,
) -> pd.DataFrame:
    """Devuelve partidos SCHEDULED ordenados por fecha con nombres canónicos."""
    query = """
    SELECT
        m.match_id,
        m.league_id,
        l.name AS league_name,
        m.season,
        m.match_date,
        m.home_team_id,
        ht.canonical_name AS home_team,
        m.away_team_id,
        at.canonical_name AS away_team,
        (SELECT COUNT(*) FROM odds_snapshots o WHERE o.match_id = m.match_id) AS odds_count
    FROM matches m
    JOIN leagues l ON l.league_id = m.league_id
    JOIN teams ht ON ht.team_id = m.home_team_id
    JOIN teams at ON at.team_id = m.away_team_id
    WHERE m.status = 'SCHEDULED'
    """
    params: list = []
    league = valid_league_id(league_id) if league_id else None
    if league_id and league is None:
        return pd.DataFrame()
    if league:
        query += " AND m.league_id = ?"
        params.append(league)
    start_date = valid_date(from_date) if from_date else None
    if start_date:
        query += " AND m.match_date >= ?"
        params.append(start_date)

    query += " ORDER BY m.match_date ASC, m.match_id ASC"
    df = pd.read_sql_query(query, conn, params=params)

    if only_with_odds and not df.empty:
        df = df[df["odds_count"] > 0].reset_index(drop=True)
    return df


def get_league_baselines(
    conn: sqlite3.Connection,
    league_id: str,
    before_date: str | None = None,
) -> dict[str, float]:
    """Calcula promedios base de goles en la liga para normalizar ataque/defensa."""
    league = valid_league_id(league_id)
    if league is None:
        return {"avg_home_goals": 1.48, "avg_away_goals": 1.16, "sample_size": 0}

    query = """
    SELECT
        AVG(home_goals) AS avg_home_goals,
        AVG(away_goals) AS avg_away_goals,
        COUNT(*) AS sample_size
    FROM matches
    WHERE league_id = ?
      AND status = 'FINISHED'
      AND home_goals IS NOT NULL
      AND away_goals IS NOT NULL
    """
    params: list = [league]
    before = valid_date(before_date) if before_date else None
    if before:
        query += " AND match_date < ?"
        params.append(before)

    row = conn.execute(query, params).fetchone()
    if not row or not row["sample_size"]:
        return {"avg_home_goals": 1.48, "avg_away_goals": 1.16, "sample_size": 0}

    return {
        "avg_home_goals": float(row["avg_home_goals"] or 1.48),
        "avg_away_goals": float(row["avg_away_goals"] or 1.16),
        "sample_size": int(row["sample_size"]),
    }


def get_team_history(
    conn: sqlite3.Connection,
    team_id: int,
    before_date: str | None = None,
    venue: str = "ALL",
    limit: int = 10,
) -> pd.DataFrame:
    """Últimos N partidos jugados de un equipo, con rival y métricas de equipo si existen."""
    try:
        team_id = int(team_id)
    except (TypeError, ValueError):
        return pd.DataFrame()
    limit = clamp_int(limit, 1, 30, 10)
    venue = valid_venue(venue)

    query = """
    SELECT
        m.match_id,
        m.match_date,
        CASE WHEN m.home_team_id = ? THEN 1 ELSE 0 END AS is_home,
        CASE WHEN m.home_team_id = ? THEN m.home_goals ELSE m.away_goals END AS goals_for,
        CASE WHEN m.home_team_id = ? THEN m.away_goals ELSE m.home_goals END AS goals_against,
        CASE WHEN m.home_team_id = ? THEN m.home_xg ELSE m.away_xg END AS xg_for,
        CASE WHEN m.home_team_id = ? THEN m.away_xg ELSE m.home_xg END AS xg_against,
        CASE WHEN m.home_team_id = ? THEN at.canonical_name ELSE ht.canonical_name END AS opponent,
        ts.shots,
        ts.shots_on_target,
        ts.fouls,
        ts.yellow_cards,
        ts.red_cards
    FROM matches m
    JOIN teams ht ON ht.team_id = m.home_team_id
    JOIN teams at ON at.team_id = m.away_team_id
    LEFT JOIN team_match_stats ts
        ON ts.match_id = m.match_id AND ts.team_id = ?
    WHERE m.status = 'FINISHED'
      AND m.home_goals IS NOT NULL
      AND m.away_goals IS NOT NULL
      AND (m.home_team_id = ? OR m.away_team_id = ?)
    """
    params: list = [team_id, team_id, team_id, team_id, team_id, team_id, team_id, team_id, team_id]

    before = valid_date(before_date) if before_date else None
    if before:
        query += " AND m.match_date < ?"
        params.append(before)

    if venue == "HOME":
        query += " AND m.home_team_id = ?"
        params.append(team_id)
    elif venue == "AWAY":
        query += " AND m.away_team_id = ?"
        params.append(team_id)

    query += " ORDER BY m.match_date DESC LIMIT ?"
    params.append(limit)
    return pd.read_sql_query(query, conn, params=params)


def get_player_history(
    conn: sqlite3.Connection,
    team_id: int,
    before_date: str | None = None,
    min_minutes: int = 45,
    limit: int = 10,
) -> pd.DataFrame:
    """Últimas apariciones con minutos mínimos, incluyendo rival y condición local/visita."""
    try:
        team_id = int(team_id)
    except (TypeError, ValueError):
        return pd.DataFrame()
    limit = clamp_int(limit, 1, 30, 10)
    min_minutes = clamp_int(min_minutes, 0, 120, 45)

    query = """
    SELECT
        p.player_name,
        p.position,
        m.match_id,
        m.match_date,
        CASE WHEN m.home_team_id = p.team_id THEN 1 ELSE 0 END AS is_home,
        CASE WHEN m.home_team_id = p.team_id THEN at.canonical_name ELSE ht.canonical_name END AS opponent,
        p.minutes,
        p.goals,
        p.assists,
        p.shots,
        p.shots_on_target,
        p.xg,
        p.xa,
        p.fouls_committed,
        p.fouls_drawn,
        p.tackles,
        p.yellow_cards,
        p.red_cards
    FROM player_match_stats p
    JOIN matches m ON m.match_id = p.match_id
    JOIN teams ht ON ht.team_id = m.home_team_id
    JOIN teams at ON at.team_id = m.away_team_id
    WHERE p.team_id = ?
      AND m.status = 'FINISHED'
      AND p.minutes >= ?
    """
    params: list = [team_id, min_minutes]
    before = valid_date(before_date) if before_date else None
    if before:
        query += " AND m.match_date < ?"
        params.append(before)

    query += " ORDER BY m.match_date DESC"
    df = pd.read_sql_query(query, conn, params=params)
    if df.empty:
        return df
    return df.groupby("player_name", group_keys=False).head(limit).reset_index(drop=True)
