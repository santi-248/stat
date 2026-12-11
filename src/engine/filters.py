import sqlite3
import pandas as pd


def get_upcoming_matches(
    conn: sqlite3.Connection,
    league_id: str | None = None,
    only_with_odds: bool = False,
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
    if league_id:
        query += " AND m.league_id = ?"
        params.append(league_id)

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
    params: list = [league_id]
    if before_date:
        query += " AND match_date < ?"
        params.append(before_date)

    row = conn.execute(query, params).fetchone()
    if not row or not row["sample_size"]:
        # Priors estándar de fútbol si aún no hay partidos jugados en la liga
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
    """
    Obtiene los últimos N partidos jugados de un equipo (ALL, HOME o AWAY),
    enriquecidos con team_match_stats (remates, SOT, faltas, tarjetas) si existen.
    """
    query = """
    SELECT
        m.match_id,
        m.match_date,
        CASE WHEN m.home_team_id = ? THEN 1 ELSE 0 END AS is_home,
        CASE WHEN m.home_team_id = ? THEN m.home_goals ELSE m.away_goals END AS goals_for,
        CASE WHEN m.home_team_id = ? THEN m.away_goals ELSE m.home_goals END AS goals_against,
        CASE WHEN m.home_team_id = ? THEN m.home_xg ELSE m.away_xg END AS xg_for,
        CASE WHEN m.home_team_id = ? THEN m.away_xg ELSE m.home_xg END AS xg_against,
        ts.shots,
        ts.shots_on_target,
        ts.fouls,
        ts.yellow_cards,
        ts.red_cards
    FROM matches m
    LEFT JOIN team_match_stats ts
        ON ts.match_id = m.match_id AND ts.team_id = ?
    WHERE m.status = 'FINISHED'
      AND m.home_goals IS NOT NULL
      AND m.away_goals IS NOT NULL
      AND (m.home_team_id = ? OR m.away_team_id = ?)
    """
    params: list = [team_id, team_id, team_id, team_id, team_id, team_id, team_id, team_id]

    if before_date:
        query += " AND m.match_date < ?"
        params.append(before_date)

    if venue.upper() == "HOME":
        query += " AND m.home_team_id = ?"
        params.append(team_id)
    elif venue.upper() == "AWAY":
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
    """
    Obtiene las últimas apariciones con >= min_minutes de los jugadores de un equipo.
    """
    query = """
    SELECT
        p.player_name,
        p.position,
        m.match_id,
        m.match_date,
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
    WHERE p.team_id = ?
      AND m.status = 'FINISHED'
      AND p.minutes >= ?
    """
    params: list = [team_id, min_minutes]

    if before_date:
        query += " AND m.match_date < ?"
        params.append(before_date)

    query += " ORDER BY m.match_date DESC"
    df = pd.read_sql_query(query, conn, params=params)
    if df.empty:
        return df

    # Conservar hasta `limit` partidos más recientes por jugador
    return df.groupby("player_name", group_keys=False).head(limit).reset_index(drop=True)