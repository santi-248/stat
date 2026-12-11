import sys
from pathlib import Path
import pandas as pd
import streamlit as st

# Asegurar que la raíz del repositorio esté en sys.path (local y Streamlit Cloud)
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.database.db import get_connection, init_db  # noqa: E402
from src.engine.ev import (  # noqa: E402
    analyze_match,
    expected_value,
    fair_odds,
    implied_probability,
    quarter_kelly,
    scan_all_edges,
)
from src.engine.filters import get_upcoming_matches  # noqa: E402
from src.ui.md_exporter import build_match_markdown  # noqa: E402

st.set_page_config(
    page_title="stat — Motor EV+ Fútbol",
    page_icon="📊",
    layout="wide",
)

init_db()


def get_db_stats() -> dict:
    conn = get_connection()
    finished = conn.execute("SELECT COUNT(*) AS c FROM matches WHERE status = 'FINISHED'").fetchone()["c"]
    scheduled = conn.execute("SELECT COUNT(*) AS c FROM matches WHERE status = 'SCHEDULED'").fetchone()["c"]
    players = conn.execute("SELECT COUNT(*) AS c FROM player_match_stats").fetchone()["c"]
    odds = conn.execute("SELECT COUNT(*) AS c FROM odds_snapshots").fetchone()["c"]
    last_upd = conn.execute("SELECT MAX(fetched_at) AS ts FROM odds_snapshots").fetchone()["ts"]
    return {
        "finished": finished,
        "scheduled": scheduled,
        "players": players,
        "odds": odds,
        "last_upd": last_upd or "Sin cuotas aún",
    }


def main():
    st.title("📊 stat — Detección de Valor Esperado (EV+)")
    st.caption("Motor estadístico abierto (FBref/Opta + Poisson Dixon-Coles + Frecuencias Empíricas)")

    conn = get_connection()
    stats = get_db_stats()

    # --- SIDEBAR: Parámetros globales ---
    with st.sidebar:
        st.header("⚙️ Parámetros del Modelo")
        window = st.select_slider(
            "Ventana móvil (últimos N partidos)",
            options=[5, 10, 15, 20],
            value=10,
        )
        min_ev = st.slider(
            "EV% mínimo en Scanner",
            min_value=-10.0,
            max_value=20.0,
            value=0.0,
            step=0.5,
        )

        leagues_df = pd.read_sql_query(
            "SELECT DISTINCT l.league_id, l.name FROM leagues l JOIN matches m ON m.league_id = l.league_id ORDER BY l.name",
            conn,
        )
        league_options = {"ALL": "Todas las competiciones"}
        for _, r in leagues_df.iterrows():
            league_options[r["league_id"]] = r["name"]

        selected_league = st.selectbox(
            "Competición",
            options=list(league_options.keys()),
            format_func=lambda k: league_options[k],
        )

        st.divider()
        st.subheader("🗄️ Estado de stat.db")
        st.write(f"- Partidos jugados: **{stats['finished']}**")
        st.write(f"- Partidos próximos: **{stats['scheduled']}**")
        st.write(f"- Box-scores jugadores: **{stats['players']}**")
        st.write(f"- Cuotas activas: **{stats['odds']}**")
        st.caption(f"Última sync cuotas: {stats['last_upd']}")

    league_filter = None if selected_league == "ALL" else selected_league

    tab_scanner, tab_match = st.tabs(["🔥 Scanner EV+ de la Fecha", "🔍 Análisis por Partido + BetWarrior + IA"])

    # --- TAB 1: SCANNER GLOBAL ---
    with tab_scanner:
        st.subheader("Oportunidades detectadas (Bet365 / Betano / 1xBet)")
        edges_df = scan_all_edges(conn, league_id=league_filter, min_ev_pct=min_ev, window=window)

        if edges_df.empty:
            st.info(
                "No hay picks que cumplan el filtro actual con cuotas automáticas cargadas. "
                "Probá bajar el EV% mínimo o entrá a la pestaña **Análisis por Partido** para evaluar cualquier encuentro con cuotas de BetWarrior."
            )
        else:
            display_cols = [
                "date", "league", "match", "pick", "bookmaker",
                "odds", "fair_odds", "prob_model", "ev_pct", "kelly_pct", "rationale",
            ]
            formatted = edges_df[display_cols].copy()
            formatted["prob_model"] = (formatted["prob_model"] * 100).round(1)
            formatted.columns = [
                "Fecha", "Liga", "Partido", "Pick", "Casa",
                "Cuota", "Cuota Justa", "Prob. Modelo (%)", "EV (%)", "Kelly 1/4 (%)", "Respaldo",
            ]
            st.dataframe(
                formatted,
                use_container_width=True,
                hide_index=True,
            )

    # --- TAB 2: ANÁLISIS DETALLADO + BETWARRIOR + .MD ---
    with tab_match:
        upcoming_df = get_upcoming_matches(conn, league_id=league_filter, only_with_odds=False)

        if upcoming_df.empty:
            st.warning("No hay partidos SCHEDULED cargados para esta competición.")
            return

        upcoming_df["label"] = (
            upcoming_df["match_date"]
            + " | "
            + upcoming_df["league_name"]
            + " — "
            + upcoming_df["home_team"]
            + " vs "
            + upcoming_df["away_team"]
            + upcoming_df["odds_count"].apply(lambda c: f" ({c} cuotas)" if c > 0 else "")
        )

        selected_idx = st.selectbox(
            "Seleccioná un partido próximo:",
            options=upcoming_df.index.tolist(),
            format_func=lambda idx: upcoming_df.loc[idx, "label"],
        )

        match_row = upcoming_df.loc[selected_idx]
        analysis = analyze_match(conn, match_row, window=window)
        info = analysis["match_info"]
        summary = analysis["model_summary"]

        # Métricas principales del partido
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"λ Goles {info['home_team']}", f"{summary['lambda_home']}")
        c2.metric(f"λ Goles {info['away_team']}", f"{summary['lambda_away']}")
        c3.metric(
            f"1X2 ({info['home_team'][:12]} / Emp / {info['away_team'][:12]})",
            f"{summary['h2h']['HOME']*100:.0f}% / {summary['h2h']['DRAW']*100:.0f}% / {summary['h2h']['AWAY']*100:.0f}%",
        )
        c4.metric("Ambos Anotan (BTTS Sí)", f"{summary['btts']['YES']*100:.1f}%", f"Justa: {fair_odds(summary['btts']['YES'])}")

        st.divider()

        # Tabla de probabilidades base (1X2, Totals, BTTS)
        col_left, col_right = st.columns([1.2, 1])

        with col_left:
            st.markdown("#### 📐 Probabilidades y Cuotas Justas del Modelo")
            base_rows = [
                {"Mercado": f"1X2 — Gana {info['home_team']}", "Prob. Modelo": summary["h2h"]["HOME"], "Cuota Justa": fair_odds(summary["h2h"]["HOME"]), "Muestra": f"L{window}"},
                {"Mercado": "1X2 — Empate", "Prob. Modelo": summary["h2h"]["DRAW"], "Cuota Justa": fair_odds(summary["h2h"]["DRAW"]), "Muestra": f"L{window}"},
                {"Mercado": f"1X2 — Gana {info['away_team']}", "Prob. Modelo": summary["h2h"]["AWAY"], "Cuota Justa": fair_odds(summary["h2h"]["AWAY"]), "Muestra": f"L{window}"},
                {"Mercado": "BTTS — Sí", "Prob. Modelo": summary["btts"]["YES"], "Cuota Justa": fair_odds(summary["btts"]["YES"]), "Muestra": "Poisson DC"},
                {"Mercado": "BTTS — No", "Prob. Modelo": summary["btts"]["NO"], "Cuota Justa": fair_odds(summary["btts"]["NO"]), "Muestra": "Poisson DC"},
            ]
            for line_val, pd_tot in summary["totals"].items():
                base_rows.append({
                    "Mercado": f"Goles Over {line_val}",
                    "Prob. Modelo": pd_tot["Over"],
                    "Cuota Justa": fair_odds(pd_tot["Over"]),
                    "Muestra": summary["totals_samples"][line_val],
                })
                base_rows.append({
                    "Mercado": f"Goles Under {line_val}",
                    "Prob. Modelo": pd_tot["Under"],
                    "Cuota Justa": fair_odds(pd_tot["Under"]),
                    "Muestra": summary["totals_samples"][line_val],
                })

            base_df = pd.DataFrame(base_rows)
            base_df_disp = base_df.copy()
            base_df_disp["Prob. Modelo"] = (base_df_disp["Prob. Modelo"] * 100).round(1).astype(str) + "%"
            st.dataframe(base_df_disp, use_container_width=True, hide_index=True)

        # --- CALCULADORA MANUAL BETWARRIOR ---
        with col_right:
            st.markdown("#### 🦁 Simulador Manual BetWarrior (EV en vivo)")
            st.caption("Elegí cualquier línea del partido o de jugadores, ingresá la cuota de BetWarrior y calculá tu ventaja al instante.")

            # Construir catálogo completo de mercados evaluables (partido + player props)
            selectable_markets = {
                row["Mercado"]: row["Prob. Modelo"]
                for _, row in base_df.iterrows()
            }
            for prop in analysis["player_props"]:
                label = f"[Jugador] {prop['player']} — {prop['market']} ({prop['hits']})"
                selectable_markets[label] = prop["prob_model"]

            chosen_mkt = st.selectbox("Mercado / Selección", options=list(selectable_markets.keys()))
            p_mod = selectable_markets[chosen_mkt]
            f_odd = fair_odds(p_mod)

            bw_odd = st.number_input(
                "Cuota ofrecida en BetWarrior (decimal)",
                min_value=1.01,
                max_value=100.0,
                value=float(max(1.05, round(f_odd * 1.05, 2))),
                step=0.05,
            )

            bw_ev = expected_value(p_mod, bw_odd) * 100
            bw_kelly = quarter_kelly(p_mod, bw_odd) * 100
            bw_imp = implied_probability(bw_odd) * 100

            m1, m2, m3 = st.columns(3)
            m1.metric("EV% BetWarrior", f"{bw_ev:+.2f}%", delta="Valor +" if bw_ev > 0 else "Sin valor")
            m2.metric("Cuota Justa Modelo", f"{f_odd:.2f}", f"Prob: {p_mod*100:.1f}%")
            m3.metric("Quarter-Kelly", f"{bw_kelly:.2f}%", f"Imp: {bw_imp:.1f}%")

            if "bw_saved" not in st.session_state:
                st.session_state["bw_saved"] = {}

            match_bw_list = st.session_state["bw_saved"].setdefault(info["match_id"], [])

            b_col1, b_col2 = st.columns(2)
            if b_col1.button("➕ Agregar al reporte .md", use_container_width=True):
                match_bw_list.append({
                    "pick": chosen_mkt,
                    "odds": round(bw_odd, 2),
                    "fair_odds": f_odd,
                    "prob_model": p_mod,
                    "ev_pct": round(bw_ev, 2),
                    "kelly_pct": round(bw_kelly, 2),
                })
            if match_bw_list and b_col2.button("🗑️ Limpiar simulaciones", use_container_width=True):
                st.session_state["bw_saved"][info["match_id"]] = []
                match_bw_list = []

            if match_bw_list:
                st.dataframe(pd.DataFrame(match_bw_list), use_container_width=True, hide_index=True)

        # Cuotas automáticas de casas (Bet365, Betano, 1xBet)
        st.markdown("#### 🏦 Cuotas Automáticas Detectadas (Bet365 / Betano / 1xBet)")
        if analysis["market_edges"]:
            edges_m = pd.DataFrame(analysis["market_edges"])[
                ["pick", "bookmaker", "odds", "fair_odds", "prob_model", "ev_pct", "kelly_pct", "rationale"]
            ].copy()
            edges_m["prob_model"] = (edges_m["prob_model"] * 100).round(1)
            edges_m.columns = ["Pick", "Casa", "Cuota", "Cuota Justa", "Prob. Modelo (%)", "EV (%)", "Kelly 1/4 (%)", "Respaldo"]
            st.dataframe(edges_m, use_container_width=True, hide_index=True)
        else:
            st.info("Este partido todavía no tiene cuotas sincronizadas desde The Odds API.")

        # Player Props
        st.markdown("#### 👟 Top Player Props (Apariciones >= 45 min)")
        if analysis["player_props"]:
            props_df = pd.DataFrame(analysis["player_props"]).head(15).copy()
            props_df["prob_model"] = (props_df["prob_model"] * 100).round(1)
            props_df.columns = ["Equipo", "Jugador", "Mercado", "Prom/Partido", "Min/Partido", "Acierto", "Prob. Modelo (%)", "Cuota Justa"]
            st.dataframe(props_df, use_container_width=True, hide_index=True)
        else:
            st.caption("Sin suficientes apariciones >= 45 min registradas para estos equipos.")

        # --- EXPORTADOR MARKDOWN PARA IA ---
        st.divider()
        st.markdown("#### 🤖 Exportar Reporte `.md` para Auditoría Táctica con IA")
        md_content = build_match_markdown(analysis, window=window, betwarrior_picks=match_bw_list)

        filename = f"stat_{info['home_team'].lower().replace(' ', '_')}_vs_{info['away_team'].lower().replace(' ', '_')}.md"
        st.download_button(
            label="⬇️ Descargar archivo .md para IA",
            data=md_content,
            file_name=filename,
            mime="text/markdown",
        )
        with st.expander("📋 Ver o copiar el Markdown directo (1 clic arriba a la derecha del bloque)"):
            st.code(md_content, language="markdown")


if __name__ == "__main__":
    main()