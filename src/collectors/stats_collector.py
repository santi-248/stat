"""Recolector híbrido de estadísticas: FBref primero, Sofascore como respaldo.

Incluye validación de entradas, timeouts estrictos y una subclase controlada de
``soccerdata.Sofascore`` que usa los IDs de torneo declarados en
``config/league_dict.json`` (incluye ligas sudamericanas y copas).
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path

import pandas as pd

from src.security import clamp_int, public_error, valid_date, valid_league_id

ROOT_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT_DIR / "config"
SD_CACHE_DIR = ROOT_DIR / "soccerdata"

(SD_CACHE_DIR / "config").mkdir(parents=True, exist_ok=True)
for config_name in ("league_dict.json", "teamname_replacements.json"):
    source = CONFIG_DIR / config_name
    if source.exists():
        shutil.copy2(source, SD_CACHE_DIR / "config" / config_name)
os.environ["SOCCERDATA_DIR"] = str(SD_CACHE_DIR)

import soccerdata as sd  # noqa: E402

from src.collectors.team_mapper import TeamMapper  # noqa: E402
from src.database.db import DB_PATH, get_connection, init_db  # noqa: E402

HTTP_TIMEOUT = 20
_SOFA_PAUSED = False


def _load_config_league_dict() -> dict:
    """Lee config/league_dict.json para combinar el catálogo FBref local."""
    path = CONFIG_DIR / "league_dict.json"
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(league_id): meta
        for league_id, meta in data.items()
        if isinstance(meta, dict)
    }


CONFIG_LEAGUE_DICT = _load_config_league_dict()


def _fbref_league_map() -> dict[str, str]:
    """Combina el catálogo base de soccerdata con las entradas FBref de config."""
    try:
        mapping = dict(sd.FBref._all_leagues())
    except Exception:
        mapping = {}
    for league_id, meta in CONFIG_LEAGUE_DICT.items():
        fbref_name = meta.get("FBref")
        if isinstance(fbref_name, str) and fbref_name.strip():
            mapping[league_id] = fbref_name.strip()
    return mapping


class SofascoreBlocked(RuntimeError):
    """Sofascore rechazó la petición (403/429). Corta la corrida de forma ordenada."""


LEAGUES_CONFIG = {
    "ENG-Premier League": {
        "name": "Premier League", "region": "Europa", "season": "2627",
        "sofascore_id": 17, "fbref": True,
    },
    "ESP-La Liga": {
        "name": "LaLiga", "region": "Europa", "season": "2627",
        "sofascore_id": 8, "fbref": True,
    },
    "ITA-Serie A": {
        "name": "Serie A", "region": "Europa", "season": "2627",
        "sofascore_id": 23, "fbref": True,
    },
    "FRA-Ligue 1": {
        "name": "Ligue 1", "region": "Europa", "season": "2627",
        "sofascore_id": 34, "fbref": True,
    },
    "INT-Champions League": {
        "name": "UEFA Champions League", "region": "Europa", "season": "2627",
        "sofascore_id": 7, "fbref": True,
    },
    "INT-Europa League": {
        "name": "UEFA Europa League", "region": "Europa", "season": "2627",
        "sofascore_id": 679, "fbref": True,
    },
    "INT-Conference League": {
        "name": "UEFA Conference League", "region": "Europa", "season": "2627",
        "sofascore_id": 17015, "fbref": True,
    },
    "ARG-Liga Profesional": {
        "name": "Liga Profesional Argentina", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 155, "fbref": True,
    },
    "ARG-Copa Argentina": {
        "name": "Copa Argentina", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 1024, "fbref": False,
    },
    "BRA-Serie A": {
        "name": "Brasileirão Série A", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 325, "fbref": True,
    },
    "BRA-Copa do Brasil": {
        "name": "Copa do Brasil", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 373, "fbref": False,
    },
    "INT-Copa Libertadores": {
        "name": "CONMEBOL Libertadores", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 384, "fbref": True,
    },
    "INT-Copa Sudamericana": {
        "name": "CONMEBOL Sudamericana", "region": "Sudamérica", "season": "2026",
        "sofascore_id": 480, "fbref": True,
    },
}


def parse_score(score_val) -> tuple[int | None, int | None]:
    """Extrae (goles_local, goles_visitante) de strings tipo '2-1'."""
    if score_val is None:
        return None, None
    try:
        if pd.isna(score_val):
            return None, None
    except (TypeError, ValueError):
        pass
    match = re.search(r"(\d+)\s*[–-]\s*(\d+)", str(score_val))
    if not match:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _flatten_columns(df: pd.DataFrame) -> pd.DataFrame:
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
                if not math.isfinite(val):
                    continue
                return val if is_float else int(val)
            except (ValueError, TypeError):
                continue
    return 0.0 if is_float else 0


def _as_date(value) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return valid_date(str(value)[:10])


def _as_goals(value) -> int | None:
    try:
        if value is None or pd.isna(value):
            return None
    except (TypeError, ValueError):
        return None
    try:
        num = float(value)
        if not math.isfinite(num) or num < 0 or num > 30:
            return None
        return int(num)
    except (TypeError, ValueError):
        return None


def _as_float(value) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < -10 or num > 50:
        return None
    return num


def _as_event_id(value) -> int | None:
    try:
        if value is None or pd.isna(value):
            return None
        num = int(float(value))
    except (TypeError, ValueError):
        return None
    return num if 0 < num < 10**12 else None


def _nonneg_int(value, hi: int = 10000) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(num):
        return 0
    return max(0, min(hi, int(num)))


def _nonneg_float(value) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num):
        return 0.0
    return max(0.0, min(50.0, num))


def _stat_num(stats: dict, keys: list[str], as_float: bool = False) -> float | int:
    for key in keys:
        if key in stats and stats[key] is not None:
            try:
                val = float(stats[key])
                if not math.isfinite(val):
                    continue
                return val if as_float else _nonneg_int(val)
            except (TypeError, ValueError):
                continue
    return 0.0 if as_float else 0


def _http_request(url: str, headers: dict[str, str]):
    """GET con timeout explícito usando tls_requests y respaldo requests."""
    resp = None
    try:
        import tls_requests

        resp = tls_requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
    except Exception:
        resp = None
    if resp is None:
        try:
            import requests

            resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        except Exception:
            raise ConnectionError("Fallo de red HTTP") from None
    return resp


def _http_get_bytes(url: str) -> bytes:
    """GET con timeout y corte ordenado ante 401/403/429. Sin loggear URLs."""
    global _SOFA_PAUSED
    if _SOFA_PAUSED:
        raise SofascoreBlocked("Sofascore pausado para esta corrida")
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json",
        "Referer": "https://www.sofascore.com/",
    }
    try:
        resp = _http_request(url, headers)
    except ConnectionError:
        print("[WARN] Timeout o error de red en Sofascore.")
        raise

    status = int(getattr(resp, "status_code", 0) or 0)
    if status == 429:
        _SOFA_PAUSED = True
        print("[WARN] Sofascore respondio 429. Se detiene la descarga de esta corrida.")
        raise SofascoreBlocked("HTTP 429")
    if status in {401, 403}:
        _SOFA_PAUSED = True
        print("[WARN] Sofascore denego el acceso. Se omite el resto de la corrida.")
        raise SofascoreBlocked("Acceso denegado")
    if status != 200:
        print(f"[WARN] Sofascore HTTP {status}.")
        raise ConnectionError(f"HTTP {status}")
    content = getattr(resp, "content", b"") or b""
    if not content:
        raise ConnectionError("Respuesta vacia de Sofascore")
    return content


def _http_json(url: str) -> dict | None:
    """GET JSON con timeout. No imprime URLs, cuerpos, claves ni rutas locales."""
    try:
        raw = _http_get_bytes(url)
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except SofascoreBlocked:
        return None
    except (ConnectionError, ValueError, UnicodeError):
        return None
    except Exception as exc:  # defensivo
        print(f"[WARN] Error controlado en Sofascore ({public_error(exc)}).")
        return None
    if not isinstance(payload, dict):
        print("[WARN] Formato inesperado en Sofascore.")
        return None
    return payload


class SafeFBref(sd.FBref):
    """FBref con navegador controlado: timeout, sin URLs en logs y guardado de caché."""

    @classmethod
    def _all_leagues(cls) -> dict[str, str]:
        # soccerdata busca la clave con el nombre de la subclase; combinamos
        # el catálogo base con las ligas declaradas en config/league_dict.json.
        return _fbref_league_map()

    def _download_and_save(
        self,
        url: str,
        filepath: Path | None = None,
        var: str | None = None,
    ) -> io.BytesIO:
        driver = getattr(self, "_driver", None)
        if driver is None:
            try:
                driver = self._init_webdriver()
                self._driver = driver
            except Exception as exc:
                raise ConnectionError("No se pudo iniciar el navegador para FBref") from exc
        try:
            driver.set_page_load_timeout(HTTP_TIMEOUT)
        except Exception:
            pass

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                driver.get(url)
                time.sleep(min(float(getattr(self, "rate_limit", 0) or 0), 7.0))
                try:
                    page_source = self._validate_page(url)
                except Exception as exc:
                    if "CAPTCHA" in str(exc) and attempt < 2:
                        try:
                            self.solve_captcha()
                        except Exception:
                            pass
                        try:
                            driver.get(url)
                        except Exception:
                            pass
                        time.sleep(2.0)
                        page_source = self._validate_page(url)
                    else:
                        raise
                payload = page_source.encode("utf-8")
                if var is not None:
                    names = "|".join([var] if isinstance(var, str) else list(var))
                    pattern = rb"(" + names.encode("utf-8") + rb")[\s\t]*=[\s\t]*JSON\.parse\('(.*)'\)"
                    results = re.findall(pattern, payload)
                    data = {
                        key.decode("unicode_escape"): json.loads(value.decode("unicode_escape"))
                        for key, value in results
                    }
                    payload = json.dumps(data).encode("utf-8")
                if not self.no_store and filepath is not None:
                    try:
                        filepath.parent.mkdir(parents=True, exist_ok=True)
                        filepath.write_bytes(payload)
                    except OSError:
                        pass
                return io.BytesIO(payload)
            except Exception as exc:
                last_error = exc
                if attempt >= 2:
                    break
                try:
                    driver.quit()
                except Exception:
                    pass
                if hasattr(self, "_driver"):
                    del self._driver
                time.sleep(2.0 + attempt * 2.0)
                try:
                    driver = self._init_webdriver()
                    self._driver = driver
                    driver.set_page_load_timeout(HTTP_TIMEOUT)
                except Exception:
                    break
        detail = public_error(last_error) if last_error is not None else "sin respuesta"
        raise ConnectionError(f"FBref no respondio ({detail})")

    def close(self) -> None:
        """Cierra el navegador asociado para no dejar procesos abiertos."""
        driver = getattr(self, "_driver", None)
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
            try:
                del self._driver
            except AttributeError:
                pass


class SafeSofascore(sd.Sofascore):
    """Sofascore con catálogo local de torneos y descargas con timeout."""

    @classmethod
    def _all_leagues(cls) -> dict[str, str]:
        return {
            league_id: str(meta.get("name") or league_id)
            for league_id, meta in LEAGUES_CONFIG.items()
            if meta.get("sofascore_id") is not None
        }

    def read_leagues(self) -> pd.DataFrame:
        rows = []
        selected = set(self.leagues)
        for league_id, meta in LEAGUES_CONFIG.items():
            tournament_id = meta.get("sofascore_id")
            if tournament_id is None or league_id not in selected:
                continue
            rows.append(
                {
                    "league": league_id,
                    "league_id": int(tournament_id),
                    "region": str(meta.get("region") or ""),
                }
            )
        if not rows:
            raise ValueError("Sin torneos Sofascore configurados para la liga solicitada")
        return pd.DataFrame(rows).set_index("league").sort_index()

    def _download_and_save(
        self,
        url: str,
        filepath: Path | None = None,
        var: str | None = None,
    ) -> io.BytesIO:
        payload = _http_get_bytes(url)
        if var is not None:
            names = "|".join([var] if isinstance(var, str) else list(var))
            pattern = rb"(" + names.encode("utf-8") + rb")[\s\t]*=[\s\t]*JSON\.parse\('(.*)'\)"
            results = re.findall(pattern, payload)
            data = {
                key.decode("unicode_escape"): json.loads(value.decode("unicode_escape"))
                for key, value in results
            }
            payload = json.dumps(data).encode("utf-8")
        if not self.no_store and filepath is not None:
            try:
                filepath.parent.mkdir(parents=True, exist_ok=True)
                filepath.write_bytes(payload)
            except OSError:
                pass
        time.sleep(self.rate_limit)
        return io.BytesIO(payload)


class StatsCollector:
    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path is not None else DB_PATH
        init_db(self.db_path)
        self.conn = get_connection(self.db_path)
        self.mapper = TeamMapper(self.conn)
        self._seed_leagues()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def _seed_leagues(self) -> None:
        for league_id, meta in LEAGUES_CONFIG.items():
            source = "FBref" if meta.get("fbref") else "Sofascore"
            self.conn.execute(
                """
                INSERT OR IGNORE INTO leagues (league_id, name, region, source)
                VALUES (?, ?, ?, ?)
                """,
                (league_id, meta["name"], meta["region"], source),
            )
        self.conn.commit()

    def _fbref_supports(self, league_id: str) -> bool:
        if not LEAGUES_CONFIG.get(league_id, {}).get("fbref"):
            return False
        try:
            return league_id in _fbref_league_map()
        except Exception:
            return False

    def _read_fbref(self, league_id: str, season: str):
        if not self._fbref_supports(league_id):
            return None, None
        fbref = None
        try:
            fbref = SafeFBref(leagues=league_id, seasons=season)
            schedule = fbref.read_schedule().reset_index()
        except Exception as exc:
            print(f"[WARN] FBref no resolvio {league_id} ({public_error(exc)}).")
            if fbref is not None:
                fbref.close()
            return None, None
        if schedule is None or schedule.empty:
            print(f"[WARN] FBref no trajo fixture para {league_id}.")
            fbref.close()
            return None, None
        return fbref, schedule

    def _read_sofascore(self, league_id: str, season: str):
        global _SOFA_PAUSED
        if _SOFA_PAUSED:
            print(f"[WARN] {league_id}: Sofascore omitido tras un bloqueo previo.")
            return None
        if LEAGUES_CONFIG.get(league_id, {}).get("sofascore_id") is None:
            print(f"[WARN] {league_id}: sin identificador Sofascore configurado.")
            return None
        try:
            sofa = SafeSofascore(leagues=league_id, seasons=season)
            schedule = sofa.read_schedule().reset_index()
        except SofascoreBlocked:
            return None
        except Exception as exc:
            print(f"[WARN] Sofascore no resolvio {league_id} ({public_error(exc)}).")
            return None
        if schedule is None or schedule.empty:
            print(f"[WARN] Sofascore no trajo fixture para {league_id}.")
            return None
        return schedule

    def sync_league(
        self,
        league_id: str,
        season: str | None = None,
        max_new_matches: int = 25,
    ) -> None:
        league_id = valid_league_id(league_id) or ""
        if league_id not in LEAGUES_CONFIG:
            print("[WARN] Liga fuera del catalogo permitido.")
            return
        meta = LEAGUES_CONFIG[league_id]
        target_season = str(season or meta["season"]).strip()
        if not re.fullmatch(r"\d{4}", target_season):
            print("[WARN] Temporada invalida.")
            return
        max_new_matches = clamp_int(max_new_matches, 0, 60, 25)
        print(f"\n[STATS] Sincronizando {league_id} (temporada {target_season})...")

        fbref, schedule = self._read_fbref(league_id, target_season)
        source = "FBref"
        if schedule is None:
            if LEAGUES_CONFIG[league_id].get("sofascore_id") is not None:
                print(f"[INFO] Respaldo Sofascore para {league_id}.")
                schedule = self._read_sofascore(league_id, target_season)
            source = "Sofascore"
            fbref = None
        if schedule is None:
            return

        self.conn.execute(
            "UPDATE leagues SET source = ? WHERE league_id = ?",
            (source, league_id),
        )
        try:
            if source == "FBref":
                pending = self._upsert_fbref(schedule, league_id, target_season)
            else:
                pending = self._upsert_sofascore(schedule, league_id, target_season)
            self.conn.commit()
        except sqlite3.Error as exc:
            self.conn.rollback()
            print(f"[WARN] No se pudo guardar el fixture de {league_id} ({public_error(exc)}).")
            return
        print(f"  -> Fixture {source}. Partidos jugados sin box-score: {len(pending)}")

        pending.sort(key=lambda item: item["date"], reverse=True)
        batch = pending[:max_new_matches]
        try:
            for idx, item in enumerate(batch, start=1):
                if source == "Sofascore" and _SOFA_PAUSED:
                    print("  -> Descarga Sofascore detenida por bloqueo previo.")
                    break
                print(f"  -> [{idx}/{len(batch)}] Box-score {item['match_id']}...")
                if source == "FBref" and fbref is not None:
                    self._ingest_match_boxscore(
                        fbref,
                        item["match_id"],
                        item["home_id"],
                        item["away_id"],
                        item["home_goals"],
                        item["away_goals"],
                        item["home_xg"],
                        item["away_xg"],
                    )
                    time.sleep(2.5)
                else:
                    self._ingest_sofascore_lineup(
                        item["event_id"],
                        item["match_id"],
                        item["home_id"],
                        item["away_id"],
                        item["home_goals"],
                        item["away_goals"],
                    )
                    time.sleep(1.0)
            self.conn.commit()
        finally:
            if fbref is not None:
                fbref.close()

    def _needs_boxscore(self, match_id: str) -> bool:
        row = self.conn.execute(
            """
            SELECT COUNT(*) AS total, COALESCE(MAX(minutes), 0) AS max_minutes
            FROM player_match_stats
            WHERE match_id = ?
            """,
            (match_id,),
        ).fetchone()
        if row is None:
            return True
        # Un box-score valido debe tener al menos un jugador con minutos > 0.
        # Esto tambien repara filas antiguas guardadas con minutos en cero.
        return int(row["total"] or 0) == 0 or int(row["max_minutes"] or 0) <= 0

    def _upsert_match(
        self,
        match_id: str,
        league_id: str,
        season: str,
        match_date: str,
        status: str,
        home_id: int,
        away_id: int,
        home_goals: int | None,
        away_goals: int | None,
        home_xg: float | None,
        away_xg: float | None,
        referee: str | None,
    ) -> None:
        if status not in {"SCHEDULED", "FINISHED"}:
            return
        safe_date = valid_date(match_date)
        if not safe_date or home_id <= 0 or away_id <= 0:
            return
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
                match_id, league_id, season, safe_date, status,
                home_id, away_id, home_goals, away_goals, home_xg, away_xg, referee,
            ),
        )

    def _upsert_fbref(self, schedule: pd.DataFrame, league_id: str, season: str) -> list[dict]:
        pending = []
        for _, row in schedule.iterrows():
            home_raw = row.get("home_team")
            away_raw = row.get("away_team")
            try:
                if pd.isna(home_raw) or pd.isna(away_raw):
                    continue
            except (TypeError, ValueError):
                continue
            match_date = _as_date(row.get("date"))
            if not match_date:
                continue
            try:
                home_id = self.mapper.resolve(str(home_raw), source="FBref")
                away_id = self.mapper.resolve(str(away_raw), source="FBref")
            except (ValueError, sqlite3.Error):
                continue
            home_goals, away_goals = parse_score(row.get("score"))
            raw_game_id = row.get("game_id")
            has_game = False
            try:
                has_game = raw_game_id is not None and not pd.isna(raw_game_id) and bool(str(raw_game_id).strip())
            except (TypeError, ValueError):
                has_game = False
            status = "FINISHED" if home_goals is not None and has_game else "SCHEDULED"
            match_id = str(raw_game_id).strip() if has_game else f"{league_id}_{match_date}_{home_id}_{away_id}"
            home_xg = _as_float(row.get("home_xg")) if "home_xg" in row else None
            away_xg = _as_float(row.get("away_xg")) if "away_xg" in row else None
            raw_referee = row.get("referee")
            referee = None
            if raw_referee is not None:
                try:
                    if not pd.isna(raw_referee):
                        referee = str(raw_referee)[:80]
                except (TypeError, ValueError):
                    referee = None
            if has_game:
                synthetic_id = f"{league_id}_{match_date}_{home_id}_{away_id}"
                self.conn.execute("DELETE FROM matches WHERE match_id = ?", (synthetic_id,))
            self._upsert_match(
                match_id, league_id, season, match_date, status,
                home_id, away_id, home_goals, away_goals, home_xg, away_xg, referee,
            )
            if status == "FINISHED" and self._needs_boxscore(match_id):
                pending.append({
                    "match_id": match_id,
                    "date": match_date,
                    "home_id": home_id,
                    "away_id": away_id,
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                    "home_xg": home_xg,
                    "away_xg": away_xg,
                    "event_id": None,
                })
        return pending

    def _upsert_sofascore(self, schedule: pd.DataFrame, league_id: str, season: str) -> list[dict]:
        pending = []
        for _, row in schedule.iterrows():
            home_raw = row.get("home_team")
            away_raw = row.get("away_team")
            try:
                if pd.isna(home_raw) or pd.isna(away_raw):
                    continue
            except (TypeError, ValueError):
                continue
            match_date = _as_date(row.get("date"))
            event_id = _as_event_id(row.get("game_id"))
            if not match_date or event_id is None:
                continue
            try:
                home_id = self.mapper.resolve(str(home_raw), source="Sofascore")
                away_id = self.mapper.resolve(str(away_raw), source="Sofascore")
            except (ValueError, sqlite3.Error):
                continue
            home_goals = _as_goals(row.get("home_score"))
            away_goals = _as_goals(row.get("away_score"))
            status = "FINISHED" if home_goals is not None and away_goals is not None else "SCHEDULED"
            match_id = f"sofa_{event_id}"
            self._upsert_match(
                match_id, league_id, season, match_date, status,
                home_id, away_id, home_goals, away_goals, None, None, None,
            )
            if status == "FINISHED" and self._needs_boxscore(match_id):
                pending.append({
                    "match_id": match_id,
                    "date": match_date,
                    "home_id": home_id,
                    "away_id": away_id,
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                    "home_xg": None,
                    "away_xg": None,
                    "event_id": event_id,
                })
        return pending

    def _ingest_match_boxscore(
        self, fbref, match_id: str, home_id: int, away_id: int,
        h_goals: int | None, a_goals: int | None,
        h_xg: float | None, a_xg: float | None,
    ) -> None:
        try:
            summary_df = fbref.read_player_match_stats(
                stat_type="summary",
                match_id=match_id,
                force_cache=True,
            ).reset_index()
            summary_df = _flatten_columns(summary_df)
        except Exception as exc:
            print(f"     [WARN] Sin box-score ({public_error(exc)}).")
            return

        foul_cols = ["Performance_Fls", "Fls", "fls"]
        summary_has_fouls = any(col in summary_df.columns for col in foul_cols)
        misc_lookup = {}
        if not summary_has_fouls:
            try:
                misc_df = fbref.read_player_match_stats(
                    stat_type="misc",
                    match_id=match_id,
                    force_cache=True,
                ).reset_index()
                misc_df = _flatten_columns(misc_df)
                for _, mrow in misc_df.iterrows():
                    key = (str(mrow.get("team", "")), str(mrow.get("player", "")))
                    misc_lookup[key] = {
                        "fls": _safe_num(mrow, ["Performance_Fls", "Fls", "fls"]),
                        "fld": _safe_num(mrow, ["Performance_Fld", "Fld", "fld"]),
                    }
            except Exception:
                pass

        team_totals = {
            home_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
            away_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
        }
        valid_players = 0

        for _, prow in summary_df.iterrows():
            player_name = str(prow.get("player", prow.get("Player", ""))).strip()
            team_raw = str(prow.get("team", prow.get("Team", ""))).strip()
            if not player_name or player_name.lower() in {"squad total", "opponent total"}:
                continue
            try:
                team_id = self.mapper.resolve(team_raw, source="FBref")
            except (ValueError, sqlite3.Error):
                continue
            minutes = _nonneg_int(_safe_num(prow, ["min", "Min", "Playing Time_Min"]), 130)
            goals = _nonneg_int(_safe_num(prow, ["Performance_Gls", "Gls", "gls"]), 20)
            assists = _nonneg_int(_safe_num(prow, ["Performance_Ast", "Ast", "ast"]), 20)
            shots = _nonneg_int(_safe_num(prow, ["Performance_Sh", "Sh", "sh"]), 30)
            sot = _nonneg_int(_safe_num(prow, ["Performance_SoT", "SoT", "sot"]), 30)
            xg = _nonneg_float(_safe_num(prow, ["Expected_xG", "xG", "xg"], is_float=True))
            xa = _nonneg_float(_safe_num(prow, ["Expected_xA", "xA", "xa"], is_float=True))
            tackles = _nonneg_int(
                _safe_num(prow, ["Performance_TklW", "Performance_Tkl", "TklW", "Tkl", "tklw", "tkl"]),
                30,
            )
            yc = _nonneg_int(_safe_num(prow, ["Performance_CrdY", "CrdY", "crdy"]), 3)
            rc = _nonneg_int(_safe_num(prow, ["Performance_CrdR", "CrdR", "crdr"]), 1)
            fls = _nonneg_int(_safe_num(prow, ["Performance_Fls", "Fls", "fls"]), 20)
            fld = _nonneg_int(_safe_num(prow, ["Performance_Fld", "Fld", "fld"]), 20)
            if not summary_has_fouls:
                extra = misc_lookup.get((team_raw, player_name))
                if extra:
                    fls = _nonneg_int(extra.get("fls", 0), 20)
                    fld = _nonneg_int(extra.get("fld", 0), 20)
            raw_pos = prow.get("pos", prow.get("Pos"))
            pos = None
            if raw_pos is not None:
                try:
                    if not pd.isna(raw_pos):
                        pos = str(raw_pos)[:20]
                except (TypeError, ValueError):
                    pos = None
            if minutes > 0:
                valid_players += 1
            self._save_player(
                match_id, team_id, player_name[:80], pos, minutes,
                goals, assists, shots, sot, xg, xa,
                fls, fld, tackles, yc, rc,
            )
            if team_id in team_totals:
                team_totals[team_id]["shots"] += shots
                team_totals[team_id]["sot"] += sot
                team_totals[team_id]["fouls"] += fls
                team_totals[team_id]["yc"] += yc
                team_totals[team_id]["rc"] += rc

        if valid_players == 0:
            print(f"     [WARN] Box-score sin minutos validos para {match_id}.")
        self._save_team_totals(match_id, home_id, away_id, h_goals, a_goals, h_xg, a_xg, team_totals)
        self.conn.commit()

    def _ingest_sofascore_lineup(
        self,
        event_id: int | None,
        match_id: str,
        home_id: int,
        away_id: int,
        h_goals: int | None,
        a_goals: int | None,
    ) -> None:
        if not isinstance(event_id, int) or event_id <= 0:
            return
        payload = _http_json(f"https://api.sofascore.com/api/v1/event/{event_id}/lineups")
        if not payload:
            return
        team_totals = {
            home_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
            away_id: {"shots": 0, "sot": 0, "fouls": 0, "yc": 0, "rc": 0},
        }
        xg_totals = {home_id: 0.0, away_id: 0.0}
        saved_any = False
        for side, team_id in (("home", home_id), ("away", away_id)):
            block = payload.get(side) or {}
            players = block.get("players") if isinstance(block, dict) else None
            if not isinstance(players, list):
                continue
            for entry in players:
                if not isinstance(entry, dict):
                    continue
                person = entry.get("player") or {}
                if not isinstance(person, dict):
                    person = {}
                player_name = str(person.get("name") or "").strip()
                if not player_name:
                    continue
                stats = entry.get("statistics") or {}
                if not isinstance(stats, dict):
                    stats = {}
                shots = _stat_num(stats, ["totalShots", "totalShotsOnGoal"])
                sot = _stat_num(stats, ["onTargetScoringAttempt", "shotsOnGoal"])
                if shots == 0:
                    shots = (
                        sot
                        + _stat_num(stats, ["shotOffTarget"])
                        + _stat_num(stats, ["blockedScoringAttempt"])
                    )
                minutes = _nonneg_int(_stat_num(stats, ["minutesPlayed"]), 130)
                goals = _nonneg_int(_stat_num(stats, ["goals"]), 20)
                assists = _nonneg_int(_stat_num(stats, ["goalAssist", "assists"]), 20)
                xg = _nonneg_float(_stat_num(stats, ["expectedGoals"], as_float=True))
                xa = _nonneg_float(_stat_num(stats, ["expectedAssists"], as_float=True))
                fouls = _nonneg_int(_stat_num(stats, ["fouls"]), 20)
                drawn = _nonneg_int(_stat_num(stats, ["wasFouled"]), 20)
                tackles = _nonneg_int(_stat_num(stats, ["totalTackle", "tackles"]), 30)
                yc = _nonneg_int(_stat_num(stats, ["yellowCards"]), 2)
                rc = _nonneg_int(_stat_num(stats, ["redCards"]), 1)
                if (
                    minutes <= 0 and shots == 0 and sot == 0 and goals == 0
                    and assists == 0 and fouls == 0 and drawn == 0 and tackles == 0
                    and yc == 0 and rc == 0
                ):
                    continue
                raw_pos = person.get("position") or entry.get("position") or ""
                pos = str(raw_pos)[:20] or None
                self._save_player(
                    match_id, team_id, player_name[:80], pos, minutes,
                    goals, assists, shots, sot, xg, xa, fouls, drawn, tackles, yc, rc,
                )
                saved_any = True
                team_totals[team_id]["shots"] += shots
                team_totals[team_id]["sot"] += sot
                team_totals[team_id]["fouls"] += fouls
                team_totals[team_id]["yc"] += yc
                team_totals[team_id]["rc"] += rc
                xg_totals[team_id] += xg

        if not saved_any:
            print(f"     [WARN] Lineups sin estadisticas para {match_id}.")
            return
        self._save_team_totals(
            match_id, home_id, away_id, h_goals, a_goals,
            xg_totals[home_id] or None, xg_totals[away_id] or None, team_totals,
        )
        self.conn.commit()

    def _save_player(
        self, match_id, team_id, player_name, pos, minutes, goals, assists,
        shots, sot, xg, xa, fls, fld, tackles, yc, rc,
    ) -> None:
        if not player_name:
            return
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
                match_id, int(team_id), str(player_name)[:80],
                str(pos)[:20] if pos else None,
                _nonneg_int(minutes, 130), _nonneg_int(goals, 20),
                _nonneg_int(assists, 20), _nonneg_int(shots, 30),
                _nonneg_int(sot, 30), _nonneg_float(xg), _nonneg_float(xa),
                _nonneg_int(fls, 20), _nonneg_int(fld, 20),
                _nonneg_int(tackles, 30), _nonneg_int(yc, 3), _nonneg_int(rc, 1),
            ),
        )

    def _save_team_totals(
        self, match_id, home_id, away_id, h_goals, a_goals,
        h_xg, a_xg, team_totals,
    ) -> None:
        for tid, is_home, goals, xg in (
            (home_id, 1, h_goals, h_xg),
            (away_id, 0, a_goals, a_xg),
        ):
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
                    match_id, int(tid), is_home, _as_goals(goals), _as_float(xg),
                    _nonneg_int(tot["shots"], 60), _nonneg_int(tot["sot"], 60),
                    _nonneg_int(tot["fouls"], 50), _nonneg_int(tot["yc"], 10),
                    _nonneg_int(tot["rc"], 5),
                ),
            )
