import os
from datetime import datetime, timedelta
import requests
from dotenv import load_dotenv
from src.database.db import get_connection
from src.collectors.team_mapper import TeamMapper

load_dotenv()

# Mapeo de nuestras ligas a los sport_keys oficiales de The Odds API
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

TARGET_BOOKMAKERS = {"bet365", "betano", "onexbet"}


class OddsCollector:
    def __init__(self):
        self.api_key = os.getenv("THE_ODDS_API_KEY", "").strip()
        self.conn = get_connection()
        self.mapper = TeamMapper(self.conn)

    def _find_scheduled_match(self, league_id: str, home_id: int, away_id: int, commence_iso: str) -> str | None:
        """Busca el partido SCHEDULED en stat.db tolerando +/- 1 día por diferencia horaria UTC."""
        dt = datetime.fromisoformat(commence_iso.replace("Z", "+00:00"))
        min_date = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
        max_date = (dt + timedelta(days=1)).strftime("%Y-%m-%d")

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
        return row["match_id"] if row else None

    def sync_league_odds(self, league_id: str, markets: str = "h2h,totals") -> None:
        if not self.api_key:
            print("[WARN] THE_ODDS_API_KEY no configurada en .env. Saltando descarga de cuotas.")
            return

        sport_key = ODDS_API_SPORT_KEYS.get(league_id)
        if not sport_key:
            print(f"[INFO] {league_id} no tiene sport_key en The Odds API.")
            return

        url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds"
        params = {
            "apiKey": self.api_key,
            "regions": "eu,uk",
            "markets": markets,
            "oddsFormat": "decimal",
            "bookmakers": ",".join(TARGET_BOOKMAKERS),
        }

        print(f"\n[ODDS] Consultando cuotas para {league_id} ({sport_key})...")
        resp = requests.get(url, params=params, timeout=20)
        if resp.status_code != 200:
            print(f"[WARN] Error HTTP {resp.status_code}: {resp.text[:200]}")
            return

        remaining = resp.headers.get("x-requests-remaining", "?")
        events = resp.json()
        matched_count = 0

        for ev in events:
            home_id = self.mapper.resolve(ev["home_team"], source="TheOddsAPI")
            away_id = self.mapper.resolve(ev["away_team"], source="TheOddsAPI")
            match_id = self._find_scheduled_match(league_id, home_id, away_id, ev["commence_time"])

            if not match_id:
                continue

            matched_count += 1
            for bookie in ev.get("bookmakers", []):
                b_key = bookie["key"]
                for mkt in bookie.get("markets", []):
                    m_key = mkt["key"]
                    for outcome in mkt.get("outcomes", []):
                        selection = outcome["name"]
                        # Normalizar selección h2h a HOME / DRAW / AWAY
                        if m_key == "h2h":
                            if selection == ev["home_team"]:
                                selection = "HOME"
                            elif selection == ev["away_team"]:
                                selection = "AWAY"
                            else:
                                selection = "DRAW"

                        line = outcome.get("point")
                        price = float(outcome["price"])

                        self.conn.execute(
                            """
                            INSERT INTO odds_snapshots (
                                match_id, bookmaker, market, selection, line, odds_decimal
                            )
                            VALUES (?, ?, ?, ?, ?, ?)
                            ON CONFLICT(match_id, bookmaker, market, selection, line) DO UPDATE SET
                                odds_decimal = excluded.odds_decimal,
                                fetched_at = CURRENT_TIMESTAMP
                            """,
                            (match_id, b_key, m_key, selection, line, price),
                        )

        self.conn.commit()
        print(f"  -> {matched_count}/{len(events)} eventos vinculados en stat.db (créditos API restantes: {remaining}).")