import math
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import requests

from src.collectors.team_mapper import TeamMapper, normalize_text, score_names
from src.database.db import DB_PATH, get_connection, init_db
from src.security import (
    ALLOWED_MARKETS,
    CANONICAL_BOOKS,
    canonical_bookmaker,
    load_env,
    parse_markets,
    public_error,
    read_secret,
    valid_league_id,
    valid_match_id,
    valid_odds,
)

load_env()

HTTP_TIMEOUT = 20

# Claves reales de The Odds API. Betano publica como betano_uk, no como betano.
ODDS_API_SPORT_KEYS = {
    "ENG-Premier League": "soccer_epl",
    "ESP-La Liga": "soccer_spain_la_liga",
    "ITA-Serie A": "soccer_italy_serie_a",
    "FRA-Ligue 1": "soccer_france_ligue_one",
    "INT-Champions League": "soccer_uefa_champs_league",
    "INT-Europa League": "soccer_uefa_europa_league",
    "INT-Conference League": "soccer_uefa_europa_conference_league",
    "ARG-Liga Profesional": "soccer_argentina_primera_division",
    "BRA-Serie A": "soccer_brazil_campeonato",
    "INT-Copa Libertadores": "soccer_conmebol_copa_libertadores",
    "INT-Copa Sudamericana": "soccer_conmebol_copa_sudamericana",
}
ALLOWED_SPORT_KEYS = frozenset(ODDS_API_SPORT_KEYS.values())
# Incluye todas las variantes regionales conocidas; cualquier clave se normaliza
# localmente con canonical_bookmaker() hacia CANONICAL_BOOKS.
REQUEST_BOOKS = "bet365,betano,betano_uk,betano_ro,betano_br,onexbet,1xbet"
# regions="eu,uk" cuesta 1 credito por mercado/region y cubre Bet365, Betano y 1xBet.
ODDS_REGIONS = "eu,uk"
_ALLOWED_SELECTIONS = {
    "h2h": frozenset({"HOME", "DRAW", "AWAY"}),
    "totals": frozenset({"Over", "Under"}),
    "btts": frozenset({"YES", "NO"}),
}


class OddsCollector:
    def __init__(self, db_path: Path | None = None, debug_books: bool = False):
        self.db_path = Path(db_path) if db_path is not None else DB_PATH
        init_db(self.db_path)
        self.api_key = read_secret("THE_ODDS_API_KEY")
        self.conn = get_connection(self.db_path)
        self.mapper = TeamMapper(self.conn)
        self.debug_books = bool(debug_books)

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def _get_events(self, sport_key: str, markets: str) -> list | None:
        if sport_key not in ALLOWED_SPORT_KEYS:
            print("[WARN] Competicion no permitida para The Odds API.")
            return None
        market_list = parse_markets(markets)
        url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds"
        attempts = [
            {"regions": ODDS_REGIONS, "markets": market_list, "bookmakers": REQUEST_BOOKS},
            {"regions": ODDS_REGIONS, "markets": "h2h,totals", "bookmakers": REQUEST_BOOKS},
            {"regions": ODDS_REGIONS, "markets": "h2h,totals"},
        ]
        last_status = None
        for extra in attempts:
            params = {"apiKey": self.api_key, "oddsFormat": "decimal", **extra}
            try:
                resp = requests.get(url, params=params, timeout=HTTP_TIMEOUT)
            except requests.Timeout:
                print("[WARN] Timeout al consultar cuotas.")
                return None
            except requests.RequestException:
                print("[WARN] Error de red al consultar cuotas.")
                return None

            last_status = resp.status_code
            if resp.status_code == 429:
                print("[WARN] Limite de The Odds API (429). Se reintenta en la proxima corrida.")
                return None
            if resp.status_code in {401, 403}:
                print("[WARN] La clave de The Odds API fue rechazada.")
                return None
            if resp.status_code == 422:
                continue
            if resp.status_code != 200:
                print(f"[WARN] Error HTTP {resp.status_code} al consultar cuotas.")
                return None
            try:
                payload = resp.json()
            except ValueError:
                print("[WARN] La respuesta de cuotas no es JSON.")
                return None
            if not isinstance(payload, list):
                print("[WARN] Formato inesperado en la respuesta de cuotas.")
                return None
            remaining = str(resp.headers.get("x-requests-remaining", "?"))[:20]
            print(f"  -> Creditos API restantes: {remaining}")
            return payload

        print(f"[WARN] The Odds API rechazo los mercados solicitados (HTTP {last_status}).")
        return None

    def _find_scheduled_match(
        self,
        league_id: str,
        home_id: int | None,
        away_id: int | None,
        home_name: str,
        away_name: str,
        commence_iso: str,
    ) -> tuple[str, int, int] | None:
        try:
            dt = datetime.fromisoformat(str(commence_iso).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        min_date = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
        max_date = (dt + timedelta(days=1)).strftime("%Y-%m-%d")

        if home_id is not None and away_id is not None:
            row = self.conn.execute(
                """
                SELECT match_id FROM matches
                WHERE league_id = ?
                  AND home_team_id = ?
                  AND away_team_id = ?
                  AND status = 'SCHEDULED'
                  AND match_date BETWEEN ? AND ?
                LIMIT 1
                """,
                (league_id, home_id, away_id, min_date, max_date),
            ).fetchone()
            if row:
                return str(row["match_id"]), int(home_id), int(away_id)

        candidates = self.conn.execute(
            """
            SELECT
                m.match_id,
                m.home_team_id,
                m.away_team_id,
                ht.canonical_name AS home_name,
                at.canonical_name AS away_name
            FROM matches m
            JOIN teams ht ON ht.team_id = m.home_team_id
            JOIN teams at ON at.team_id = m.away_team_id
            WHERE m.league_id = ?
              AND m.status = 'SCHEDULED'
              AND m.match_date BETWEEN ? AND ?
            LIMIT 400
            """,
            (league_id, min_date, max_date),
        ).fetchall()

        best = None
        best_score = 0.0
        second = 0.0
        for cand in candidates:
            cand_home_id = int(cand["home_team_id"])
            cand_away_id = int(cand["away_team_id"])
            home_score = 1.0 if home_id == cand_home_id else score_names(home_name, str(cand["home_name"]))
            away_score = 1.0 if away_id == cand_away_id else score_names(away_name, str(cand["away_name"]))
            if home_score < 0.84 or away_score < 0.84:
                continue
            score = (home_score + away_score) / 2.0
            if score > best_score:
                second = best_score
                best_score = score
                best = cand
            elif score > second:
                second = score
        if best is not None and best_score >= 0.88 and (best_score - second) >= 0.03:
            return str(best["match_id"]), int(best["home_team_id"]), int(best["away_team_id"])
        return None

    def _normalize_selection(self, market: str, selection: str, home_team: str, away_team: str) -> str | None:
        label = str(selection or "").strip()
        if market == "h2h":
            if label.lower() in {"draw", "empate", "x"}:
                return "DRAW"
            home_score = score_names(label, home_team)
            away_score = score_names(label, away_team)
            if label == home_team or normalize_text(label) == normalize_text(home_team):
                return "HOME"
            if label == away_team or normalize_text(label) == normalize_text(away_team):
                return "AWAY"
            if home_score >= 0.94 and home_score > away_score:
                return "HOME"
            if away_score >= 0.94 and away_score > home_score:
                return "AWAY"
            return None
        low = label.lower()
        if market == "totals":
            if low == "over":
                return "Over"
            if low == "under":
                return "Under"
            return None
        if market == "btts":
            if low in {"yes", "y", "si"}:
                return "YES"
            if low in {"no", "n"}:
                return "NO"
            return None
        return None

    def _save_price(
        self,
        match_id: str,
        book: str,
        market: str,
        selection: str,
        line: float | None,
        price: float,
    ) -> None:
        match_id = valid_match_id(match_id) or ""
        if not match_id or book not in CANONICAL_BOOKS or market not in ALLOWED_MARKETS:
            return
        if selection not in _ALLOWED_SELECTIONS.get(market, frozenset()):
            return
        safe_price = valid_odds(price)
        if safe_price is None:
            return
        if line is not None:
            try:
                line = float(line)
            except (TypeError, ValueError):
                return
            if not math.isfinite(line) or line < 0 or line > 20:
                return
            line = round(line, 2)
        if line is None:
            self.conn.execute(
                """
                DELETE FROM odds_snapshots
                WHERE match_id = ? AND bookmaker = ? AND market = ? AND selection = ? AND line IS NULL
                """,
                (match_id, book, market, selection),
            )
        else:
            self.conn.execute(
                """
                DELETE FROM odds_snapshots
                WHERE match_id = ? AND bookmaker = ? AND market = ? AND selection = ? AND line = ?
                """,
                (match_id, book, market, selection, line),
            )
        self.conn.execute(
            """
            INSERT INTO odds_snapshots (match_id, bookmaker, market, selection, line, odds_decimal)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (match_id, book, market, selection, line, safe_price),
        )

    def sync_league_odds(self, league_id: str, markets: str = "h2h,totals,btts") -> None:
        league_id = valid_league_id(league_id) or ""
        if league_id not in ODDS_API_SPORT_KEYS:
            print("[INFO] Liga fuera del catalogo de The Odds API.")
            return
        if not self.api_key:
            print("[WARN] THE_ODDS_API_KEY no configurada. Saltando descarga de cuotas.")
            return

        market_list = parse_markets(markets)
        sport_key = ODDS_API_SPORT_KEYS[league_id]
        print(f"\n[ODDS] Consultando cuotas para {league_id} ({sport_key})...")
        try:
            events = self._get_events(sport_key, market_list)
        except Exception as exc:
            print(f"[WARN] Error controlado al consultar cuotas ({public_error(exc)}).")
            return
        if events is None:
            return

        if self.debug_books:
            raw_books: dict[str, str] = {}
            for event in events:
                if not isinstance(event, dict):
                    continue
                for bookie in event.get("bookmakers") or []:
                    if not isinstance(bookie, dict):
                        continue
                    raw_key = str(bookie.get("key") or "").strip()
                    if not raw_key:
                        continue
                    raw_title = str(bookie.get("title") or bookie.get("name") or "").strip()
                    if raw_key not in raw_books or (raw_title and not raw_books[raw_key]):
                        raw_books[raw_key] = raw_title
            if raw_books:
                detail = ", ".join(
                    f"{key}({title or key}) -> {canonical_bookmaker(key) or 'ignorado'}"
                    for key, title in sorted(raw_books.items())
                )
                print(f"  [DEBUG] Bookmakers API: {detail}")
            else:
                print("  [DEBUG] Bookmakers API: sin bookmakers en la respuesta.")

        matched = 0
        stored = {book: 0 for book in CANONICAL_BOOKS}
        for event in events:
            if not isinstance(event, dict):
                continue
            home_name = str(event.get("home_team") or "").strip()[:120]
            away_name = str(event.get("away_team") or "").strip()[:120]
            commence = event.get("commence_time")
            if not home_name or not away_name or not commence:
                continue
            home_id = self.mapper.match_existing(home_name)
            away_id = self.mapper.match_existing(away_name)
            found = self._find_scheduled_match(
                league_id, home_id, away_id, home_name, away_name, str(commence)
            )
            if not found:
                continue
            match_id, matched_home_id, matched_away_id = found
            matched += 1
            # Aprender el alias de The Odds API para futuras sincronizaciones.
            self.mapper.link_alias(home_name, matched_home_id, "TheOddsAPI")
            self.mapper.link_alias(away_name, matched_away_id, "TheOddsAPI")

            for bookie in event.get("bookmakers") or []:
                if not isinstance(bookie, dict):
                    continue
                book = canonical_bookmaker(bookie.get("key"))
                if book is None:
                    continue
                for market in bookie.get("markets") or []:
                    if not isinstance(market, dict):
                        continue
                    market_key = str(market.get("key") or "")
                    if market_key not in ALLOWED_MARKETS:
                        continue
                    for outcome in market.get("outcomes") or []:
                        if not isinstance(outcome, dict):
                            continue
                        selection = self._normalize_selection(
                            market_key,
                            str(outcome.get("name") or ""),
                            home_name,
                            away_name,
                        )
                        price = valid_odds(outcome.get("price"))
                        if selection is None or price is None:
                            continue
                        raw_line = outcome.get("point")
                        line = None
                        if raw_line is not None:
                            try:
                                line = float(raw_line)
                            except (TypeError, ValueError):
                                continue
                            if not math.isfinite(line) or line < 0 or line > 20:
                                continue
                        try:
                            self._save_price(match_id, book, market_key, selection, line, price)
                        except sqlite3.Error:
                            continue
                        stored[book] += 1

        self.conn.commit()
        print(
            f"  -> {matched}/{len(events)} eventos vinculados. "
            f"Cuotas guardadas: Bet365 {stored['bet365']}, Betano {stored['betano']}, 1xBet {stored['onexbet']}."
        )
