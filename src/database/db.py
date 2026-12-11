import sqlite3
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DB_PATH = ROOT_DIR / "data" / "stat.db"


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    schema_sql = """
    CREATE TABLE IF NOT EXISTS leagues (
        league_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        region TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT 'FBref'
    );

    CREATE TABLE IF NOT EXISTS teams (
        team_id INTEGER PRIMARY KEY AUTOINCREMENT,
        canonical_name TEXT NOT NULL UNIQUE,
        normalized_key TEXT NOT NULL UNIQUE
    );

    CREATE TABLE IF NOT EXISTS team_aliases (
        alias_name TEXT PRIMARY KEY,
        team_id INTEGER NOT NULL,
        source TEXT NOT NULL,
        FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS matches (
        match_id TEXT PRIMARY KEY,
        league_id TEXT NOT NULL,
        season TEXT NOT NULL,
        match_date TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'FINISHED')),
        home_team_id INTEGER NOT NULL,
        away_team_id INTEGER NOT NULL,
        home_goals INTEGER,
        away_goals INTEGER,
        home_xg REAL,
        away_xg REAL,
        referee TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (league_id) REFERENCES leagues(league_id),
        FOREIGN KEY (home_team_id) REFERENCES teams(team_id),
        FOREIGN KEY (away_team_id) REFERENCES teams(team_id)
    );

    CREATE TABLE IF NOT EXISTS team_match_stats (
        match_id TEXT NOT NULL,
        team_id INTEGER NOT NULL,
        is_home INTEGER NOT NULL CHECK (is_home IN (0, 1)),
        goals INTEGER,
        xg REAL,
        shots INTEGER,
        shots_on_target INTEGER,
        corners INTEGER,
        fouls INTEGER,
        yellow_cards INTEGER,
        red_cards INTEGER,
        possession REAL,
        PRIMARY KEY (match_id, team_id),
        FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
        FOREIGN KEY (team_id) REFERENCES teams(team_id)
    );

    CREATE TABLE IF NOT EXISTS player_match_stats (
        match_id TEXT NOT NULL,
        team_id INTEGER NOT NULL,
        player_name TEXT NOT NULL,
        position TEXT,
        minutes INTEGER DEFAULT 0,
        goals INTEGER DEFAULT 0,
        assists INTEGER DEFAULT 0,
        shots INTEGER DEFAULT 0,
        shots_on_target INTEGER DEFAULT 0,
        xg REAL DEFAULT 0.0,
        xa REAL DEFAULT 0.0,
        fouls_committed INTEGER DEFAULT 0,
        fouls_drawn INTEGER DEFAULT 0,
        tackles INTEGER DEFAULT 0,
        yellow_cards INTEGER DEFAULT 0,
        red_cards INTEGER DEFAULT 0,
        PRIMARY KEY (match_id, team_id, player_name),
        FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
        FOREIGN KEY (team_id) REFERENCES teams(team_id)
    );

    CREATE TABLE IF NOT EXISTS odds_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id TEXT NOT NULL,
        bookmaker TEXT NOT NULL,
        market TEXT NOT NULL,
        selection TEXT NOT NULL,
        line REAL,
        odds_decimal REAL NOT NULL,
        fetched_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (match_id, bookmaker, market, selection, line),
        FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS idx_matches_league_date ON matches(league_id, match_date);
    CREATE INDEX IF NOT EXISTS idx_matches_status ON matches(status);
    CREATE INDEX IF NOT EXISTS idx_player_stats_name ON player_match_stats(player_name);
    CREATE INDEX IF NOT EXISTS idx_odds_match ON odds_snapshots(match_id);
    """

    with get_connection(db_path) as conn:
        conn.executescript(schema_sql)
    print(f"[OK] Base de datos inicializada en: {db_path}")


if __name__ == "__main__":
    init_db()