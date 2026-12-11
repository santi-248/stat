import os
import re
import shutil
import time
from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT_DIR / "config"
SD_CACHE_DIR = ROOT_DIR / "soccerdata"

# Configurar SOCCERDATA_DIR antes de importar soccerdata para usar nuestro league_dict.json
(SD_CACHE_DIR / "config").mkdir(parents=True, exist_ok=True)
if (CONFIG_DIR / "league_dict.json").exists():
    shutil.copy2(CONFIG_DIR / "league_dict.json", SD_CACHE_DIR / "config" / "league_dict.json")
os.environ["SOCCERDATA_DIR"] = str(SD_CACHE_DIR)

import soccerdata as sd  # noqa: E402
from src.database.db import get_connection, init_db  # noqa: E402
from src.collectors.team_mapper import TeamMapper  # noqa: E402

# Catálogo de competiciones con su temporada activa y región
LEAGUES_CONFIG = {
    "ENG-Premier League": {"name": "Premier League", "region": "Europa", "season": "2627"},
    "ESP-La Liga": {"name": "LaLiga", "region": "Europa", "season": "2627"},
    "ITA-Serie A": {"name": "Serie A", "region": "Europa", "season": "2627"},
    "FRA-Ligue 1": {"name": "Ligue 1", "region": "Europa", "season": "2627"},
    "INT-Champions League": {"name": "UEFA Champions League", "region": "Europa", "season": "2627"},
    "INT-Europa League": {"name": "UEFA Europa League", "region": "Europa", "season": "2627"},
    "INT-Conference League": {"name": "UEFA Conference League", "region": "Europa", "season": "2627"},
    "ARG-Liga Profesional": {"name": "Liga Profesional Argentina", "region": "Sudamérica", "season": "2026"},
    "ARG-Copa Argentina": {"name": "Copa Argentina", "region": "Sudamérica", "season": "2026"},
    "BRA-Serie A": {"name": "Brasileirão Série A", "region": "Sudamérica", "season": "2026"},
    "BRA-Copa do Brasil": {"name": "Copa do Brasil", "region": "Sudamérica", "season": "2026"},
    "INT-Copa Libertadores": {"name": "CONMEBOL Libertadores", "region": "Sudamérica", "season": "2026"},
    "INT-Copa Sudamericana": {"name": "CONMEBOL Sudamericana", "region": "Sudamérica", "season": "2026"},
}


def parse_score(score_val) -> tuple[int | None, int | None]:
    """Extrae (goles_local, goles_visitante) de strings tipo '2–1' o '(4) 1–1 (3)'."""
    if pd.isna(score_val):
        return None, None
    match = re.search(r"(\d+)\s*[–-]\s*(\d+)", str(score_val))
    if not match:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _flatten_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Convierte columnas MultiIndex de FBref en nombres planos fáciles de buscar."""
    if isinstance(df.columns, pd.MultiIndex):
        new_cols = []
        for col in df.columns:
            group, name = str(col[0]).strip(), str(col[1]).strip()
            if not name or name.startswith("Unnamed"):
                new_cols.append(group)
            elif not group or group.startswith("Unnamed"):
                new_cols.append(name)
            else:
                new_cols.append(f"{group}_{name}")
        df = df.copy()
        df.columns = new_cols
    return df


def _safe_num(row: pd.Series, candidates: list[str], is_float: bool = False):
    for col in candidates:
        if col in row.index and pd.notna(row[col]):
            try:
                val = float(row[col])
                return val if is_float else int(val)
            except (ValueError, TypeError):
                continue
    return 0.0 if is_float else 0


class StatsCollector:
    def __init__(self):
        init_db()
        self.conn = get_connection()
        self.mapper = TeamMapper(self.conn)
        self._seed_leagues()

    def _seed_leagues(self) -> None:
        for league_id, meta in LEAGUES_CONFIG.items():
            self.conn.execute(
                """
                INSERT OR IGNORE INTO leagues (league_id, name, region, source)
                VALUES (?, ?, ?, 'FBref')
                """,
                (league_id, meta["name"], meta["region"]),
            )
        self.conn.commit()

    def sync_league(self, league_id: str, season: str | None = None, max_new_matches: int = 10) -> None:
        meta = LEAGUES_CONFIG[league_id]
        target_season = season or meta["season"]
        print(f"\n[STATS] Sincronizando {league_id} (temporada {target_season})...")

        try:
            fbref = sd.FBref(leagues=league_id, seasons=target_season)
            schedule = fbref.read_schedule().reset_index()
        except Exception as e:
            print(f"[WARN] No se pudo leer el fixture de {league_id}: {e}")
            return

        new_finished_ids = []

        for _, row in schedule.iterrows():
            raw_game_id = row.get("game_id")
            home_raw = row.get("home_team")
            away_raw = row.get("away_team")
            date_val = row.get("date")

            if pd.isna(home_raw) or pd.isna(away_raw) or pd.isna(date_val):
                continue

            match_date = str(date_val)[:10]
            home_id = self.mapper.resolve(str(home_raw), source="FBref")
            away_id = self.mapper.resolve(str(away_raw), source="FBref")

            home_goals, away_goals = parse_score(row.get("score"))
            status = "FINISHED" if (home_goals is not None and pd.notna(raw_game_id)) else "SCHEDULED"

            # Si aún no tiene game_id (partido futuro), generamos una clave determinística
            match_id = (
                str(raw_game_id)
                if pd.notna(raw_game_id)
                else f"{league_id}_{match_date}_{home_id}_{away_id}"
            )

            home_xg = float(row["home_xg"]) if "home_xg" in row and pd.notna(row["home_xg"]) else None
            away_xg = float(row["away_xg"]) if "away_xg" in row and pd.notna(row["away_xg"]) else None
            referee = str(row["referee"]) if "referee" in row and pd.notna(row["referee"]) else None

            # Si existía un partido futuro con ID sintético y ahora ya tiene game_id oficial, lo reemplazamos
            if pd.notna(raw_game_id):
                synthetic_id = f"{league_id}_{match_date}_{home_id}_{away_id}"
                self.conn.execute("DELETE FROM matches WHERE match_id = ?", (synthetic_id,))

            self.conn.execute(
                """
                INSERT INTO matches (
                    match_id, league_id, season, match_date, status,
                    home_team_id, away_team_id, home_goals, away_goals, home_xg, away_xg, referee
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                    status = excluded.status,
                    home_goals = excluded.home_goals,
                    away_goals = excluded.away_goals,
                    home_xg = COALESCE(excluded.home_xg, matches.home_xg),
                    away_xg = COALESCE(excluded.away_xg, matches.away_xg),
                    referee = COALESCE(excluded.referee, matches.referee),
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    match_id, league_id, target_season, match_date, status,
                    home_id, away_id, home_goals, away_goals, home_xg, away_xg, referee,
                ),
            )

            if status == "FINISHED":
                exists = self.conn.execute(
                    "SELECT 1 FROM player_match_stats WHERE match_id = ? LIMIT 1",
                    (match_id,),
                ).fetchone()
                if not exists:
                    new_finished_ids.append((match_id, home_id, away_id, home_goals, away_goals, home_xg, away_xg))

        self.conn.commit()
        print(f"  -> Fixture actualizado. Partidos jugados pendientes de box-score: {len(new_finished_ids)}")

        # Descargar estadísticas detalladas de jugadores y equipos para los partidos nuevos
        for idx, (match_id, home_id, away_id, h_goals, a_goals, h_xg, a_xg) in enumerate(
            new_finished_ids[:max_new_matches], start=1
        ):
            print(f"  -> [{idx}/{min(len(new_finished_ids), max_new_matches)}] Descargando box-score {match_id}...")
            self._ingest_match_boxscore(fbref, match_id, home_id, away_id, h_goals, a_goals, h_xg, a_xg)
            time.sleep(3)  # Pausa cortés para evitar HTTP 429 en FBref

    def _ingest_match_boxscore(
        self, fbref, match_id: str, home_id: int, away_id: int,
        h_goals: int, a_goals: int, h_xg: float | None, a_xg: float | None
    ) -> None:
        try:
            summary_df = fbref.read_player_match_stats(stat_type="summary", match_id=match_id).reset_index()
            summary_df = _flatten_columns(summary_df)
        except Exception as e:
            print(f"     [WARN] Sin box-score para {match_id}: {e}")
            return

        # Intentar leer 'misc' para faltas cometidas/recibidas si está disponible
        misc_lookup = {}
        try:
            misc_df = fbref.read_player_match_stats(stat_type="misc", match_id=match_id).reset_index()
            misc_df = _flatten_columns(misc_df)
            for _, mrow in misc_df.iterrows():
                key = (str(mrow.get("team", "")), str(mrow.get("player", "")))
                misc_lookup[key] = {
                    "fls": _safe_num(mrow, ["Performance_Fls", "Fls"]),
                    "fld": _safe_num(mrow, ["Performance_Fld", "Fld"]),
                }
        except Exception:
            pass

        team_totals = {
            home_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
            away_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
        }

        for _, prow in summary_df.iterrows():
            player_name = str(prow.get("player", "")).strip()
            team_raw = str(prow.get("team", "")).strip()
            if not player_name or player_name.lower() in {"squad total", "opponent total"}:
                continue

            team_id = self.mapper.resolve(team_raw, source="FBref")
            minutes = _safe_num(prow, ["Min", "Playing Time_Min"])
            goals = _safe_num(prow, ["Performance_Gls", "Gls"])
            assists = _safe_num(prow, ["Performance_Ast", "Ast"])
            shots = _safe_num(prow, ["Performance_Sh", "Sh"])
            sot = _safe_num(prow, ["Performance_SoT", "SoT"])
            xg = _safe_num(prow, ["Expected_xG", "xG"], is_float=True)
            xa = _safe_num(prow, ["Expected_xA", "xA"], is_float=True)
            tackles = _safe_num(prow, ["Performance_Tkl", "Tkl"])
            yc = _safe_num(prow, ["Performance_CrdY", "CrdY"])
            rc = _safe_num(prow, ["Performance_CrdR", "CrdR"])
            pos = str(prow.get("Pos", "")) if pd.notna(prow.get("Pos")) else None

            extra = misc_lookup.get((team_raw, player_name), {"fls": 0, "fld": 0})
            fls, fld = extra["fls"], extra["fld"]

            self.conn.execute(
                """
                INSERT OR REPLACE INTO player_match_stats (
                    match_id, team_id, player_name, position, minutes,
                    goals, assists, shots, shots_on_target, xg, xa,
                    fouls_committed, fouls_drawn, tackles, yellow_cards, red_cards
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id, team_id, player_name, pos, minutes,
                    goals, assists, shots, sot, xg, xa,
                    fls, fld, tackles, yc, rc,
                ),
            )

            if team_id in team_totals:
                team_totals[team_id]["shots"] += shots
                team_totals[team_id]["sot"] += sot
                team_totals[team_id]["fouls"] += fls
                team_totals[team_id]["yc"] += yc
                team_totals[team_id]["rc"] += rc

        # Persistir métricas agregadas por equipo para el partido
        for tid, is_home, goals, xg in [
            (home_id, 1, h_goals, h_xg),
            (away_id, 0, a_goals, a_xg),
        ]:
            tot = team_totals[tid]
            self.conn.execute(
                """
                INSERT OR REPLACE INTO team_match_stats (
                    match_id, team_id, is_home, goals, xg,
                    shots, shots_on_target, fouls, yellow_cards, red_cards
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id, tid, is_home, goals, xg,
                    tot["shots"], tot["sot"], tot["fouls"], tot["yc"], tot["rc"],
                ),
            )

        self.conn.commit()