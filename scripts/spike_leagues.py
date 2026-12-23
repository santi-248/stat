import pandas as pd

import soccerdata as sd

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 1000)

KEYWORDS = [
    "ENG", "ESP", "ITA", "FRA",
    "Champions", "Europa", "Conference",
    "ARG", "Argentina", "BRA", "Brazil", "Brasileir",
    "Libertadores", "Sudamericana"
]


def filter_leagues(leagues: list[str]) -> list[str]:
    return [lg for lg in leagues if any(k.lower() in lg.lower() for k in KEYWORDS)]


def check_available_leagues():
    print("=" * 60)
    print("1. LIGAS DISPONIBLES POR DEFECTO EN SOCCERDATA")
    print("=" * 60)

    fbref_all = sd.FBref.available_leagues()
    sofa_all = sd.Sofascore.available_leagues()

    print("\n[FBref - Coincidencias con tu lista]:")
    for lg in filter_leagues(fbref_all):
        print(f"  - {lg}")

    print("\n[Sofascore - Coincidencias con tu lista]:")
    for lg in filter_leagues(sofa_all):
        print(f"  - {lg}")

    print("\n(Todas las ligas de FBref):", fbref_all)
    print("(Todas las ligas de Sofascore):", sofa_all)


def test_fbref_sample():
    print("\n" + "=" * 60)
    print("2. PRUEBA DE EXTRACCIÓN FBREF (Premier League 26/27)")
    print("=" * 60)

    # Usamos temporada 2627 (2026-2027) para evitar descargar décadas de historial
    fbref = sd.FBref(leagues="ENG-Premier League", seasons="2627")

    schedule = fbref.read_schedule()
    print(f"\nPartidos en fixture: {len(schedule)}")
    print("Columnas del schedule:", list(schedule.columns))

    # Filtramos partidos ya jugados (que tengan game_id y resultado)
    played = schedule.dropna(subset=["game_id", "score"])
    if played.empty:
        print("No se encontraron partidos jugados en 2627; probando temporada 2526...")
        fbref = sd.FBref(leagues="ENG-Premier League", seasons="2526")
        schedule = fbref.read_schedule()
        played = schedule.dropna(subset=["game_id", "score"])

    sample_match = played.iloc[-1]
    match_id = sample_match["game_id"]
    print(f"\nPartido de muestra: {sample_match.get('home_team')} vs {sample_match.get('away_team')} ({sample_match.get('score')}) | game_id={match_id}")

    # Descargamos box score de jugadores (stat_type='summary' trae goles, remates, SOT, xG, tarjetas, minutos)
    player_stats = fbref.read_player_match_stats(stat_type="summary", match_id=match_id)
    print("\nColumnas de player_match_stats (summary):")
    print(list(player_stats.columns))
    print("\nPrimeras 5 filas de jugadores:")
    print(player_stats.head(5))


def test_sofascore_sample():
    print("\n" + "=" * 60)
    print("3. PRUEBA DE CONECTIVIDAD SOFASCORE")
    print("=" * 60)

    try:
        sofa_leagues = sd.Sofascore.available_leagues()
        target = "ENG-Premier League" if "ENG-Premier League" in sofa_leagues else sofa_leagues[0]
        sofa = sd.Sofascore(leagues=target, seasons="2627")
        sched = sofa.read_schedule()
        print(f"Sofascore OK ({target}) -> {len(sched)} partidos leídos.")
        print("Columnas Sofascore schedule:", list(sched.columns))
    except Exception as e:
        print(f"Aviso en Sofascore: {e}")


if __name__ == "__main__":
    check_available_leagues()
    test_fbref_sample()
    test_sofascore_sample()