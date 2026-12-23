"""Aplicación web stat: diseño editorial sostenible, picks con historial auditable."""

from __future__ import annotations

import sqlite3
import sys
from datetime import date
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
    build_featured_picks,
    expected_value,
    fair_odds,
    implied_probability,
    quarter_kelly,
    scan_all_edges,
)
from src.engine.filters import get_upcoming_matches  # noqa: E402
from src.security import (  # noqa: E402
    BOOK_LABELS,
    CANONICAL_BOOKS,
    escape,
    public_error,
    sanitize_filename,
    valid_market_kind,
    valid_odds,
)
from src.ui.md_exporter import build_match_markdown, build_picks_markdown  # noqa: E402

st.set_page_config(
    page_title="stat — Motor EV+ Fútbol",
    layout="wide",
)

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap');

html, body, .stApp, [data-testid="stAppViewContainer"] {
    background-color: #FFFFFF !important;
    color: #111111;
    font-family: 'Inter', 'Plus Jakarta Sans', sans-serif;
}
[data-testid="stHeader"] {
    background-color: #FFFFFF;
    border-bottom: 1.5px solid #111111;
}
[data-testid="stToolbar"] { right: 1rem; }
.block-container {
    padding-top: 1.25rem;
    padding-bottom: 3rem;
    max-width: 1400px;
}
h1, h2, h3, h4, h5, h6 {
    font-family: 'Space Grotesk', 'Inter', sans-serif !important;
    color: #111111 !important;
    letter-spacing: -0.02em;
}
p, li, label, span, div {
    font-family: 'Inter', 'Plus Jakarta Sans', sans-serif;
}
.stButton > button, .stDownloadButton > button {
    background-color: #FFFFFF;
    color: #111111;
    border: 1.5px solid #111111;
    border-radius: 0px;
    box-shadow: none;
    font-family: 'Space Grotesk', sans-serif;
    font-weight: 600;
    font-size: 0.78rem;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    min-height: 2.5rem;
}
.stButton > button:hover, .stDownloadButton > button:hover {
    background-color: #111111;
    color: #FFFFFF;
    border-color: #111111;
}
[data-testid="stVerticalBlockBorderWrapper"] {
    border: 1.5px solid #111111 !important;
    border-radius: 0px !important;
    box-shadow: none !important;
    background-color: #FFFFFF;
}
[data-testid="stExpander"] {
    border: 1.5px solid #111111 !important;
    border-radius: 0px !important;
    box-shadow: none !important;
    background-color: #F7F8F8;
}
[data-testid="stExpander"] summary {
    font-family: 'Space Grotesk', sans-serif;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-size: 0.8rem;
}
[data-baseweb="select"] > div,
[data-baseweb="input"],
.stNumberInput input,
.stTextInput input {
    border-radius: 0px !important;
    border-color: #111111 !important;
    background-color: #FFFFFF !important;
    font-family: 'Inter', sans-serif;
}
[data-baseweb="tab-list"] {
    gap: 0px;
    border-bottom: 1.5px solid #111111;
    margin-bottom: 1.25rem;
}
[data-baseweb="tab"] {
    background-color: #F7F8F8;
    border: 1.5px solid #111111;
    border-bottom: none;
    border-radius: 0px !important;
    padding: 0.6rem 1.2rem;
    margin-right: 0.4rem;
    font-family: 'Space Grotesk', sans-serif;
    font-weight: 600;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    font-size: 0.78rem;
    color: #111111;
}
[data-baseweb="tab"][aria-selected="true"] {
    background-color: #111111;
    color: #FFFFFF;
}
[data-baseweb="tab"][aria-selected="true"] p {
    color: #FFFFFF !important;
}
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] {
    display: none;
}
.stDataFrame {
    border: 1.5px solid #111111;
    border-radius: 0px;
}
[data-testid="stAlert"] {
    border-radius: 0px !important;
    border: 1.5px solid #111111;
    box-shadow: none;
}
.stat-topbar {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 1rem;
    flex-wrap: wrap;
    border: 1.5px solid #111111;
    background-color: #FFFFFF;
    padding: 1rem 1.25rem;
    margin-bottom: 0.75rem;
}
.stat-brand {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.65rem;
    font-weight: 700;
    letter-spacing: -0.04em;
    line-height: 1;
    color: #111111;
}
.stat-brand-sub {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #111111;
    margin-top: 0.35rem;
}
.stat-nav-note {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.7rem;
    font-weight: 600;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    background-color: #00A8E8;
    color: #111111;
    border: 1.5px solid #111111;
    padding: 0.3rem 0.6rem;
}
.stat-status-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 0px;
    border: 1.5px solid #111111;
    background-color: #F7F8F8;
    margin-bottom: 1.25rem;
}
.stat-status-item {
    border-right: 1.5px solid #111111;
    padding: 0.55rem 0.85rem;
    min-width: 140px;
    flex: 1;
}
.stat-status-item:last-child { border-right: none; }
.stat-label {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.66rem;
    font-weight: 600;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: #111111;
}
.stat-status-value {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1rem;
    font-weight: 600;
    color: #111111;
    margin-top: 0.15rem;
}
.filter-title {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    margin-bottom: 0.35rem;
}
.pick-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.75rem;
    border-bottom: 1.5px solid #111111;
    padding-bottom: 0.65rem;
    margin-bottom: 0.65rem;
}
.pick-entity {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.25rem;
    font-weight: 700;
    line-height: 1.15;
    color: #111111;
}
.pick-type {
    display: inline-block;
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.62rem;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    background-color: #00A8E8;
    border: 1.5px solid #111111;
    padding: 0.1rem 0.35rem;
    margin-bottom: 0.3rem;
}
.hit-badge {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.05rem;
    font-weight: 700;
    text-align: center;
    border: 1.5px solid #111111;
    padding: 0.35rem 0.55rem;
    min-width: 84px;
    line-height: 1.1;
    flex-shrink: 0;
}
.hit-badge.good { background-color: #2ECC71; color: #111111; }
.hit-badge.mid { background-color: #F7F8F8; color: #111111; }
.hit-badge small {
    display: block;
    font-size: 0.66rem;
    font-weight: 600;
    letter-spacing: 0.04em;
}
.pick-context {
    font-size: 0.8rem;
    color: #111111;
    margin-bottom: 0.45rem;
}
.pick-market {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1rem;
    font-weight: 600;
    color: #111111;
    margin-bottom: 0.35rem;
}
.pick-prob {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    margin-bottom: 0.6rem;
}
.tag {
    display: inline-block;
    font-size: 0.7rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    border: 1.5px solid #111111;
    padding: 0.14rem 0.4rem;
    background-color: #FFFFFF;
    color: #111111;
}
.tag.green { background-color: #2ECC71; }
.tag.cyan { background-color: #00A8E8; }
.tag.amber { background-color: #F59E0B; }
.freq-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 0.2rem;
    background-color: #F7F8F8;
    border: 1.5px solid #111111;
    padding: 0.5rem 0.6rem;
    margin-bottom: 0.65rem;
    font-size: 0.78rem;
}
.odds-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0px;
    border: 1.5px solid #111111;
    margin-bottom: 0.6rem;
}
.book-cell {
    padding: 0.4rem 0.45rem;
    border-right: 1.5px solid #111111;
    background-color: #FFFFFF;
    min-width: 0;
}
.book-cell:last-child { border-right: none; }
.book-cell.best { background-color: #EAFBF1; border-top: 3px solid #2ECC71; }
.book-name {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.62rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}
.book-price {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.05rem;
    font-weight: 700;
    margin-top: 0.1rem;
}
.book-meta {
    font-size: 0.68rem;
    margin-top: 0.05rem;
    color: #111111;
}
.bw-ev {
    border: 1.5px solid #111111;
    padding: 0.4rem 0.55rem;
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.78rem;
    font-weight: 600;
    margin-top: 0.15rem;
    margin-bottom: 0.35rem;
}
.bw-ev.positive { background-color: #2ECC71; color: #111111; }
.bw-ev.negative { background-color: #F59E0B; color: #111111; }
.bw-ev.muted { background-color: #F7F8F8; color: #111111; font-weight: 500; }
.hist-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.75rem;
    background-color: #FFFFFF;
}
.hist-table th {
    text-align: left;
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.64rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    border-bottom: 1.5px solid #111111;
    padding: 0.35rem 0.3rem;
    background-color: #F7F8F8;
}
.hist-table td {
    border-bottom: 1px solid #D9DDDD;
    padding: 0.3rem;
    vertical-align: top;
}
.hit-yes {
    display: inline-block;
    background-color: #2ECC71;
    border: 1px solid #111111;
    padding: 0.05rem 0.3rem;
    font-size: 0.65rem;
    font-weight: 700;
}
.hit-no {
    display: inline-block;
    background-color: #F7F8F8;
    border: 1px solid #111111;
    padding: 0.05rem 0.3rem;
    font-size: 0.65rem;
    font-weight: 600;
}
.metric-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 0px;
    border: 1.5px solid #111111;
    margin-bottom: 1rem;
}
.metric-cell {
    border-right: 1.5px solid #111111;
    padding: 0.7rem 0.8rem;
    background-color: #F7F8F8;
    min-width: 0;
}
.metric-cell:last-child { border-right: none; }
.metric-label {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.64rem;
    font-weight: 600;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}
.metric-value {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 1.3rem;
    font-weight: 700;
    margin-top: 0.15rem;
    word-break: break-word;
}
.metric-sub {
    font-size: 0.7rem;
    margin-top: 0.1rem;
}
.section-title {
    font-family: 'Space Grotesk', sans-serif;
    font-size: 0.88rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    border-left: 5px solid #00A8E8;
    padding-left: 0.55rem;
    margin: 1.1rem 0 0.65rem 0;
}
.info-box {
    border: 1.5px solid #111111;
    border-left: 7px solid #00A8E8;
    background-color: #F7F8F8;
    padding: 0.8rem 0.9rem;
    font-size: 0.85rem;
    margin: 0.6rem 0 1rem 0;
}
.warn-box {
    border: 1.5px solid #111111;
    border-left: 7px solid #F59E0B;
    background-color: #FFF9EB;
    padding: 0.8rem 0.9rem;
    font-size: 0.85rem;
    margin: 0.6rem 0 1rem 0;
}
@media (max-width: 900px) {
    .metric-cell { border-right: none; border-bottom: 1.5px solid #111111; }
    .metric-cell:last-child { border-bottom: none; }
    .odds-grid { grid-template-columns: 1fr; }
    .book-cell { border-right: none; border-bottom: 1.5px solid #111111; }
    .book-cell:last-child { border-bottom: none; }
}
</style>
"""


def _inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def get_db_stats(conn: sqlite3.Connection) -> dict:
    finished = conn.execute("SELECT COUNT(*) AS c FROM matches WHERE status = 'FINISHED'").fetchone()["c"]
    scheduled = conn.execute("SELECT COUNT(*) AS c FROM matches WHERE status = 'SCHEDULED'").fetchone()["c"]
    players = conn.execute("SELECT COUNT(*) AS c FROM player_match_stats").fetchone()["c"]
    odds = conn.execute("SELECT COUNT(*) AS c FROM odds_snapshots").fetchone()["c"]
    last_upd = conn.execute("SELECT MAX(fetched_at) AS ts FROM odds_snapshots").fetchone()["ts"]
    return {
        "finished": int(finished or 0),
        "scheduled": int(scheduled or 0),
        "players": int(players or 0),
        "odds": int(odds or 0),
        "last_upd": str(last_upd) if last_upd else "Sin cuotas",
    }


def render_header(stats: dict) -> None:
    st.markdown(
        f"""
        <div class="stat-topbar">
            <div>
                <div class="stat-brand">STAT</div>
                <div class="stat-brand-sub">Motor estadístico abierto · EV+ fútbol</div>
            </div>
            <div class="stat-nav-note">FBREF + SOFASCORE · POISSON DIXON-COLES · FRECUENCIAS EMPÍRICAS</div>
        </div>
        <div class="stat-status-strip">
            <div class="stat-status-item">
                <div class="stat-label">Partidos jugados</div>
                <div class="stat-status-value">{escape(stats['finished'])}</div>
            </div>
            <div class="stat-status-item">
                <div class="stat-label">Partidos próximos</div>
                <div class="stat-status-value">{escape(stats['scheduled'])}</div>
            </div>
            <div class="stat-status-item">
                <div class="stat-label">Box-scores jugadores</div>
                <div class="stat-status-value">{escape(stats['players'])}</div>
            </div>
            <div class="stat-status-item">
                <div class="stat-label">Cuotas activas</div>
                <div class="stat-status-value">{escape(stats['odds'])}</div>
            </div>
            <div class="stat-status-item">
                <div class="stat-label">Última sync cuotas</div>
                <div class="stat-status-value">{escape(stats['last_upd'])}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _metric_grid(items: list[tuple[str, str, str]]) -> None:
    cells = []
    for label, value, sub in items:
        cells.append(
            '<div class="metric-cell">'
            f'<div class="metric-label">{escape(label)}</div>'
            f'<div class="metric-value">{escape(value)}</div>'
            f'<div class="metric-sub">{escape(sub)}</div>'
            "</div>"
        )
    st.markdown(f'<div class="metric-grid">{"".join(cells)}</div>', unsafe_allow_html=True)


def _freq_pct(pick: dict) -> int:
    sample = int(pick.get("sample_n") or 0)
    hits = int(pick.get("hits_n") or 0)
    if sample <= 0:
        return 0
    return max(0, min(100, round(100 * hits / sample)))


def _pick_odds_html(pick: dict) -> str:
    books = pick.get("books") if isinstance(pick.get("books"), dict) else {}
    best_book = pick.get("best_book")
    cells = []
    for book in CANONICAL_BOOKS:
        quote = books.get(book) if isinstance(books, dict) else None
        label = BOOK_LABELS.get(book, book)
        odds = None
        ev_pct = None
        if isinstance(quote, dict):
            odds = valid_odds(quote.get("odds"))
            raw_ev = quote.get("ev_pct")
            try:
                if raw_ev is not None:
                    ev_pct = float(raw_ev)
            except (TypeError, ValueError):
                ev_pct = None
        is_best = best_book == book and odds is not None
        cls = "book-cell best" if is_best else "book-cell"
        if odds is None:
            price_html = "SIN CUOTA"
            meta_html = "—"
        else:
            price_html = f"{odds:.2f}"
            if ev_pct is None:
                meta_html = "—"
            else:
                meta_html = f"EV {ev_pct:+.2f}%"
        best_tag = '<div class="book-meta"><span class="tag green">MEJOR</span></div>' if is_best else ""
        cells.append(
            f'<div class="{cls}">'
            f'<div class="book-name">{escape(label)}</div>'
            f'<div class="book-price">{escape(price_html)}</div>'
            f'<div class="book-meta">{escape(meta_html)}</div>'
            f"{best_tag}"
            "</div>"
        )
    return f'<div class="odds-grid">{"".join(cells)}</div>'


def render_history(pick: dict) -> None:
    history = pick.get("history") if isinstance(pick.get("history"), list) else []
    if not history:
        st.caption("Sin filas de historial en la muestra.")
        return
    rows_html = []
    for row in history[:30]:
        if not isinstance(row, dict):
            continue
        hit = bool(row.get("hit"))
        hit_html = '<span class="hit-yes">SÍ</span>' if hit else '<span class="hit-no">NO</span>'
        rows_html.append(
            "<tr>"
            f"<td>{escape(row.get('date', '-'))}</td>"
            f"<td>{escape(row.get('opponent', '-'))}</td>"
            f"<td>{escape(row.get('venue', '-'))}</td>"
            f"<td>{escape(row.get('minutes', '-'))}</td>"
            f"<td>{escape(row.get('value', '-'))}</td>"
            f"<td>{hit_html}</td>"
            "</tr>"
        )
    table = (
        '<table class="hist-table">'
        "<thead><tr>"
        "<th>Fecha</th><th>Rival</th><th>Condición L/V</th>"
        "<th>Minutos jugados</th>"
        f"<th>{escape('Stat lograda' if pick.get('entity_type') == 'player' else 'Valor obtenido')}</th>"
        "<th>Cumplió</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody></table>"
    )
    st.markdown(table, unsafe_allow_html=True)


def render_pick_card(
    pick: dict,
    index: int,
    selected_out: list[dict],
) -> None:
    with st.container(border=True):
        entity = str(pick.get("entity") or "-")
        is_player = pick.get("entity_type") == "player"
        type_label = "JUGADOR" if is_player else "EQUIPO"
        pct = _freq_pct(pick)
        badge_cls = "hit-badge good" if pct >= 75 else "hit-badge mid"
        sample_n = int(pick.get("sample_n") or 0)
        hits_n = int(pick.get("hits_n") or 0)
        context = f"{pick.get('league', '-')} · {pick.get('match', '-')} · {pick.get('date', '-')}"
        prob = float(pick.get("prob_model") or 0)
        fair = pick.get("fair_odds", "-")
        try:
            fair_txt = f"{float(fair):.2f}"
        except (TypeError, ValueError):
            fair_txt = "-"

        st.markdown(
            f"""
            <div class="pick-head">
                <div>
                    <div class="pick-type">{escape(type_label)}</div>
                    <div class="pick-entity">{escape(entity)}</div>
                </div>
                <div class="{badge_cls}">
                    {escape(f"L{sample_n}: {hits_n}/{sample_n}")}
                    <small>{escape(f"{pct}%")}</small>
                </div>
            </div>
            <div class="pick-context">{escape(context)}</div>
            <div class="pick-market">{escape(pick.get("market", "-"))}</div>
            <div class="pick-prob">
                <span class="tag cyan">PROB. MODELO {escape(f"{prob * 100:.1f}%")}</span>
                <span class="tag">CUOTA JUSTA {escape(fair_txt)}</span>
                <span class="tag">MUESTRA L{escape(sample_n)}</span>
            </div>
            <div class="freq-grid">
                <div>{escape(pick.get("freq_window", "-"))}</div>
                <div>{escape(pick.get("freq_venue", "-"))}</div>
                <div>{escape(pick.get("freq_avg", "-"))}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(_pick_odds_html(pick), unsafe_allow_html=True)

        pick_key = str(pick.get("pick_id") or f"pick_{index}")
        bw_raw = st.number_input(
            "CUOTA BETWARRIOR (OPCIONAL)",
            min_value=0.0,
            max_value=1000.0,
            value=0.0,
            step=0.05,
            format="%.2f",
            key=f"pick_bw_{pick_key}",
            help="Deja 0 si no tienes cuota. Ingresa una cuota decimal mayor a 1.01.",
        )
        bw_valid = valid_odds(bw_raw) if bw_raw and bw_raw > 0 else None
        if bw_raw and bw_raw <= 1.01:
            st.markdown(
                '<div class="bw-ev negative">CUOTA INVÁLIDA: DEBE SER MAYOR A 1.01</div>',
                unsafe_allow_html=True,
            )
        elif bw_valid is not None:
            ev_pct = expected_value(prob, bw_valid) * 100.0
            kelly_pct = quarter_kelly(prob, bw_valid) * 100.0
            cls = "bw-ev positive" if ev_pct > 0 else "bw-ev negative"
            st.markdown(
                f'<div class="{cls}">EV BETWARRIOR {escape(f"{ev_pct:+.2f}%")} '
                f'· KELLY 1/4 {escape(f"{kelly_pct:.2f}%")}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="bw-ev muted">SIN CUOTA BETWARRIOR CARGADA</div>',
                unsafe_allow_html=True,
            )

        selected = st.checkbox(
            "INCLUIR EN REPORTE .MD",
            key=f"pick_selected_{pick_key}",
        )
        if selected:
            pick_copy = dict(pick)
            if bw_valid is not None and bw_valid > 1.01:
                pick_copy["bw_odds"] = round(bw_valid, 2)
            selected_out.append(pick_copy)

        with st.expander("VER HISTORIAL DE RESPALDO"):
            render_history(pick)


def render_picks_tab(
    conn: sqlite3.Connection,
    league_filter: str | None,
    window: int,
    min_ev: float,
    market_kind: str,
) -> None:
    st.markdown('<div class="section-title">Picks destacados</div>', unsafe_allow_html=True)
    try:
        picks = build_featured_picks(
            conn,
            league_id=league_filter,
            window=window,
            min_ev_pct=min_ev,
            market_kind=market_kind,
        )
    except Exception as exc:
        st.error(f"No se pudieron generar los picks destacados ({public_error(exc)}).")
        return

    if not picks:
        st.markdown(
            '<div class="info-box">No hay picks destacados con los filtros actuales. '
            "Prueba ampliar la competición, bajar el EV% mínimo o revisar el análisis por partido.</div>",
            unsafe_allow_html=True,
        )
        return

    team_count = sum(1 for p in picks if p.get("entity_type") == "team")
    player_count = sum(1 for p in picks if p.get("entity_type") == "player")
    ev_count = sum(
        1 for p in picks
        if p.get("ev_pct_best") is not None and float(p.get("ev_pct_best") or 0) > 0
    )
    _metric_grid([
        ("Picks mostrados", str(len(picks)), f"Ventana móvil L{window}"),
        ("Mercados de equipo", str(team_count), "1X2 · Goles · BTTS"),
        ("Player props", str(player_count), "Remates · Al arco · Faltas · Tarjetas"),
        ("Con EV+ automático", str(ev_count), f"Filtro EV ≥ {min_ev:+.1f}%"),
    ])

    selected_picks: list[dict] = []
    columns = st.columns(2, gap="medium")
    for idx, pick in enumerate(picks):
        with columns[idx % 2]:
            render_pick_card(pick, idx, selected_picks)

    st.markdown('<div class="section-title">Reporte .md para auditoría</div>', unsafe_allow_html=True)
    if selected_picks:
        st.caption(f"Picks marcados: {len(selected_picks)}. Incluye BetWarrior si cargaste una cuota válida.")
    else:
        st.caption("Marca uno o más picks con la casilla INCLUIR EN REPORTE .MD para exportarlos.")
    md_content = build_picks_markdown(selected_picks, window=window)
    file_name = sanitize_filename(f"stat_picks_{date.today().isoformat()}", "stat_picks") + ".md"
    st.download_button(
        label="DESCARGAR PICKS .MD",
        data=md_content,
        file_name=file_name,
        mime="text/markdown",
        disabled=not selected_picks,
    )
    with st.expander("VER MARKDOWN DE PICKS"):
        st.code(md_content, language="markdown")


def render_scanner_tab(
    conn: sqlite3.Connection,
    league_filter: str | None,
    window: int,
    min_ev: float,
    market_kind: str,
) -> None:
    st.markdown('<div class="section-title">Scanner EV+ con cuotas automáticas</div>', unsafe_allow_html=True)
    kind = valid_market_kind(market_kind)
    if kind in {"PLAYER", "SHOTS", "SOT", "FOULS", "CARDS"}:
        st.markdown(
            '<div class="info-box">El scanner automático cubre mercados de equipo con cuotas de '
            "Bet365, Betano y 1xBet. Para player props usa la pestaña PICKS DESTACADOS o "
            "ANÁLISIS POR PARTIDO con el simulador BetWarrior.</div>",
            unsafe_allow_html=True,
        )
        return
    try:
        edges_df = scan_all_edges(
            conn,
            league_id=league_filter,
            min_ev_pct=min_ev,
            window=window,
        )
    except Exception as exc:
        st.error(f"No se pudo ejecutar el scanner ({public_error(exc)}).")
        return

    if not edges_df.empty and kind in {"1X2", "GOALS", "BTTS"}:
        market_map = {"1X2": "h2h", "GOALS": "totals", "BTTS": "btts"}
        edges_df = edges_df[edges_df["market"] == market_map[kind]].reset_index(drop=True)

    if edges_df.empty:
        st.markdown(
            '<div class="info-box">No hay oportunidades con cuotas automáticas para el filtro actual. '
            "Prueba bajar el EV% mínimo o revisa ANÁLISIS POR PARTIDO para evaluar con BetWarrior.</div>",
            unsafe_allow_html=True,
        )
        return

    formatted_rows = []
    for _, row in edges_df.head(120).iterrows():
        book = str(row.get("bookmaker", ""))
        best_book = row.get("best_book")
        is_best = best_book is not None and book == best_book
        formatted_rows.append({
            "Fecha": str(row.get("date", "-")),
            "Competición": str(row.get("league", "-")),
            "Partido": str(row.get("match", "-")),
            "Pick": str(row.get("pick", "-")),
            "Casa": BOOK_LABELS.get(book, book),
            "Cuota": round(float(row.get("odds", 0) or 0), 2),
            "Cuota Justa": round(float(row.get("fair_odds", 0) or 0), 2),
            "Prob. Modelo (%)": round(float(row.get("prob_model", 0) or 0) * 100, 1),
            "EV (%)": round(float(row.get("ev_pct", 0) or 0), 2),
            "Kelly 1/4 (%)": round(float(row.get("kelly_pct", 0) or 0), 2),
            "Mejor cuota": "SÍ" if is_best else "",
            "Respaldo": str(row.get("rationale", "-")),
        })
    st.dataframe(
        pd.DataFrame(formatted_rows),
        width="stretch",
        hide_index=True,
    )
    st.caption(
        "Las cuotas de Bet365, Betano y 1xBet se listan por selección; la columna MEJOR CUOTA "
        "resalta la casa con mayor precio decimal."
    )


def _default_bw_odds(fair: float) -> float:
    try:
        fair_num = float(fair)
    except (TypeError, ValueError):
        fair_num = 2.0
    if fair_num <= 0 or fair_num > 900:
        fair_num = 2.0
    return float(max(1.05, min(1000.0, round(fair_num * 1.05, 2))))


def render_match_tab(
    conn: sqlite3.Connection,
    league_filter: str | None,
    window: int,
) -> None:
    st.markdown('<div class="section-title">Análisis por partido</div>', unsafe_allow_html=True)
    try:
        upcoming_df = get_upcoming_matches(
            conn,
            league_id=league_filter,
            only_with_odds=False,
            from_date=date.today().isoformat(),
        )
    except Exception as exc:
        st.error(f"No se pudieron cargar los partidos próximos ({public_error(exc)}).")
        return

    if upcoming_df.empty:
        st.markdown(
            '<div class="info-box">No hay partidos SCHEDULED cargados para esta competición.</div>',
            unsafe_allow_html=True,
        )
        return

    labels = {}
    for idx, row in upcoming_df.iterrows():
        odds_count = int(row.get("odds_count") or 0)
        suffix = f" ({odds_count} cuotas)" if odds_count > 0 else ""
        labels[idx] = (
            f"{row['match_date']} | {row['league_name']} — "
            f"{row['home_team']} vs {row['away_team']}{suffix}"
        )

    selected_idx = st.selectbox(
        "SELECCIONA UN PARTIDO PRÓXIMO",
        options=upcoming_df.index.tolist(),
        format_func=lambda idx: labels.get(idx, str(idx)),
        key="match_selector",
    )
    match_row = upcoming_df.loc[selected_idx]
    try:
        analysis = analyze_match(conn, match_row, window=window)
    except Exception as exc:
        st.error(f"No se pudo analizar el partido ({public_error(exc)}).")
        return
    info = analysis["match_info"]
    summary = analysis["model_summary"]

    home_team = str(info["home_team"])
    away_team = str(info["away_team"])
    _metric_grid([
        (f"λ goles {home_team}", f"{summary['lambda_home']}", "Poisson Dixon-Coles"),
        (f"λ goles {away_team}", f"{summary['lambda_away']}", f"Total {summary['lambda_total']}"),
        (
            "1X2 modelo",
            (
                f"{summary['h2h']['HOME'] * 100:.0f}% / "
                f"{summary['h2h']['DRAW'] * 100:.0f}% / "
                f"{summary['h2h']['AWAY'] * 100:.0f}%"
            ),
            f"{home_team[:14]} / Empate / {away_team[:14]}",
        ),
        (
            "Ambos anotan (Sí)",
            f"{summary['btts']['YES'] * 100:.1f}%",
            f"Cuota justa {fair_odds(summary['btts']['YES'])}",
        ),
    ])

    col_left, col_right = st.columns([1.15, 1])

    with col_left:
        st.markdown(
            '<div class="section-title">Probabilidades y cuotas justas del modelo</div>',
            unsafe_allow_html=True,
        )
        base_rows = [
            {
                "Mercado": f"1X2 — Gana {home_team}",
                "Prob. Modelo": summary["h2h"]["HOME"],
                "Cuota Justa": fair_odds(summary["h2h"]["HOME"]),
                "Muestra": f"L{window}",
            },
            {
                "Mercado": "1X2 — Empate",
                "Prob. Modelo": summary["h2h"]["DRAW"],
                "Cuota Justa": fair_odds(summary["h2h"]["DRAW"]),
                "Muestra": f"L{window}",
            },
            {
                "Mercado": f"1X2 — Gana {away_team}",
                "Prob. Modelo": summary["h2h"]["AWAY"],
                "Cuota Justa": fair_odds(summary["h2h"]["AWAY"]),
                "Muestra": f"L{window}",
            },
            {
                "Mercado": "BTTS — Sí",
                "Prob. Modelo": summary["btts"]["YES"],
                "Cuota Justa": fair_odds(summary["btts"]["YES"]),
                "Muestra": "Poisson DC",
            },
            {
                "Mercado": "BTTS — No",
                "Prob. Modelo": summary["btts"]["NO"],
                "Cuota Justa": fair_odds(summary["btts"]["NO"]),
                "Muestra": "Poisson DC",
            },
        ]
        for line_val, pd_tot in summary["totals"].items():
            base_rows.append({
                "Mercado": f"Goles Over {line_val}",
                "Prob. Modelo": pd_tot["Over"],
                "Cuota Justa": fair_odds(pd_tot["Over"]),
                "Muestra": summary["totals_samples"].get(line_val, "-"),
            })
            base_rows.append({
                "Mercado": f"Goles Under {line_val}",
                "Prob. Modelo": pd_tot["Under"],
                "Cuota Justa": fair_odds(pd_tot["Under"]),
                "Muestra": summary["totals_samples"].get(line_val, "-"),
            })
        base_df = pd.DataFrame(base_rows)
        base_display = base_df.copy()
        base_display["Prob. Modelo"] = (base_display["Prob. Modelo"] * 100).round(1).astype(str) + "%"
        st.dataframe(base_display, width="stretch", hide_index=True)

    with col_right:
        st.markdown(
            '<div class="section-title">Simulador manual BetWarrior</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            "Elige cualquier línea del partido o de jugadores, carga la cuota de BetWarrior "
            "y calcula tu ventaja al instante."
        )
        selectable_markets: dict[str, float] = {}
        for _, row in base_df.iterrows():
            selectable_markets[str(row["Mercado"])] = float(row["Prob. Modelo"])
        for prop in analysis.get("player_props", []):
            label = f"[Jugador] {prop['player']} — {prop['market']} ({prop['hits']})"
            selectable_markets[label] = float(prop["prob_model"])

        chosen_mkt = st.selectbox(
            "MERCADO / SELECCIÓN",
            options=list(selectable_markets.keys()),
            key="sim_market_select",
        )
        p_mod = selectable_markets.get(chosen_mkt, 0.0)
        f_odd = fair_odds(p_mod)
        bw_odd = st.number_input(
            "CUOTA OFRECIDA BETWARRIOR (DECIMAL)",
            min_value=1.02,
            max_value=1000.0,
            value=_default_bw_odds(f_odd),
            step=0.05,
            format="%.2f",
        )
        safe_bw = valid_odds(bw_odd)
        if safe_bw is None or safe_bw <= 1.01:
            st.markdown(
                '<div class="bw-ev negative">CUOTA INVÁLIDA: DEBE SER MAYOR A 1.01</div>',
                unsafe_allow_html=True,
            )
            bw_ev = 0.0
            bw_kelly = 0.0
            bw_imp = 0.0
        else:
            bw_ev = expected_value(p_mod, safe_bw) * 100.0
            bw_kelly = quarter_kelly(p_mod, safe_bw) * 100.0
            bw_imp = implied_probability(safe_bw) * 100.0
            st.markdown(
                f'<div class="bw-ev {"positive" if bw_ev > 0 else "negative"}">'
                f'EV BETWARRIOR {escape(f"{bw_ev:+.2f}%")}</div>',
                unsafe_allow_html=True,
            )

        _metric_grid([
            ("EV% BetWarrior", f"{bw_ev:+.2f}%", "Valor positivo" if bw_ev > 0 else "Sin valor"),
            ("Cuota justa modelo", f"{f_odd:.2f}", f"Prob. {p_mod * 100:.1f}%"),
            ("Quarter-Kelly", f"{bw_kelly:.2f}%", f"Prob. implícita {bw_imp:.1f}%"),
        ])

        if "bw_saved" not in st.session_state:
            st.session_state["bw_saved"] = {}
        match_bw_list = st.session_state["bw_saved"].setdefault(info["match_id"], [])

        button_col1, button_col2 = st.columns(2)
        if button_col1.button("AGREGAR AL REPORTE .MD"):
            if safe_bw is not None and safe_bw > 1.01:
                match_bw_list.append({
                    "pick": chosen_mkt,
                    "odds": round(safe_bw, 2),
                    "fair_odds": f_odd,
                    "prob_model": round(p_mod, 4),
                    "ev_pct": round(bw_ev, 2),
                    "kelly_pct": round(bw_kelly, 2),
                })
        if match_bw_list and button_col2.button("LIMPIAR SIMULACIONES"):
            st.session_state["bw_saved"][info["match_id"]] = []
            match_bw_list = []

        if match_bw_list:
            st.dataframe(pd.DataFrame(match_bw_list), width="stretch", hide_index=True)

    st.markdown(
        '<div class="section-title">Cuotas automáticas Bet365 / Betano / 1xBet</div>',
        unsafe_allow_html=True,
    )
    if analysis["market_edges"]:
        edges_m = pd.DataFrame(analysis["market_edges"])
        edges_display = pd.DataFrame({
            "Pick": edges_m["pick"].astype(str),
            "Casa": edges_m["bookmaker"].map(lambda b: BOOK_LABELS.get(str(b), str(b))),
            "Cuota": edges_m["odds"].astype(float).round(2),
            "Cuota Justa": edges_m["fair_odds"].astype(float).round(2),
            "Prob. Modelo (%)": (edges_m["prob_model"].astype(float) * 100).round(1),
            "EV (%)": edges_m["ev_pct"].astype(float).round(2),
            "Kelly 1/4 (%)": edges_m["kelly_pct"].astype(float).round(2),
            "Respaldo": edges_m["rationale"].astype(str),
        })
        st.dataframe(edges_display, width="stretch", hide_index=True)
    else:
        st.markdown(
            '<div class="info-box">Este partido todavía no tiene cuotas sincronizadas desde '
            "The Odds API.</div>",
            unsafe_allow_html=True,
        )

    st.markdown(
        '<div class="section-title">Top player props (apariciones ≥ 45 min)</div>',
        unsafe_allow_html=True,
    )
    if analysis["player_props"]:
        prop_rows = []
        for prop in analysis["player_props"][:15]:
            prop_rows.append({
                "Equipo": prop.get("team", "-"),
                "Jugador": prop.get("player", "-"),
                "Mercado": prop.get("market", "-"),
                "Prom/Partido": prop.get("avg_per_match", "-"),
                "Min/Partido": prop.get("avg_minutes", "-"),
                "Acierto": prop.get("hits", "-"),
                "Condición": (
                    f"{prop.get('venue_label', 'Muestra')}: "
                    f"{prop.get('venue_hits', 0)}/{prop.get('venue_n', 0)}"
                ),
                "Prob. Modelo (%)": round(float(prop.get("prob_model", 0) or 0) * 100, 1),
                "Cuota Justa": prop.get("fair_odds", "-"),
            })
        st.dataframe(pd.DataFrame(prop_rows), width="stretch", hide_index=True)
    else:
        st.caption("Sin suficientes apariciones ≥ 45 min registradas para estos equipos.")

    st.markdown(
        '<div class="section-title">Exportar reporte .md para auditoría táctica con IA</div>',
        unsafe_allow_html=True,
    )
    md_content = build_match_markdown(analysis, window=window, betwarrior_picks=match_bw_list)
    base_name = sanitize_filename(
        f"stat_{home_team}_vs_{away_team}_{info['date']}",
        "stat_partido",
    )
    st.download_button(
        label="DESCARGAR ARCHIVO .MD",
        data=md_content,
        file_name=f"{base_name}.md",
        mime="text/markdown",
    )
    with st.expander("VER O COPIAR EL MARKDOWN"):
        st.code(md_content, language="markdown")


def main() -> None:
    _inject_css()
    try:
        init_db()
        conn = get_connection()
    except Exception as exc:
        st.error(f"No se pudo inicializar la base de datos ({public_error(exc)}).")
        return

    try:
        try:
            stats = get_db_stats(conn)
        except sqlite3.Error as exc:
            st.error(f"No se pudo leer el estado de la base de datos ({public_error(exc)}).")
            return

        render_header(stats)

        with st.container(border=True):
            st.markdown('<div class="filter-title">Filtros del motor</div>', unsafe_allow_html=True)
            filter_cols = st.columns([1.4, 1.1, 0.9, 1.2])
            try:
                leagues_df = pd.read_sql_query(
                    "SELECT DISTINCT l.league_id, l.name FROM leagues l "
                    "JOIN matches m ON m.league_id = l.league_id ORDER BY l.name",
                    conn,
                )
            except sqlite3.Error:
                leagues_df = pd.DataFrame(columns=["league_id", "name"])
            league_options: dict[str, str] = {"ALL": "Todas las competiciones"}
            for _, row in leagues_df.iterrows():
                league_id = str(row["league_id"])
                league_options[league_id] = str(row["name"])

            with filter_cols[0]:
                selected_league = st.selectbox(
                    "COMPETICIÓN",
                    options=list(league_options.keys()),
                    format_func=lambda key: league_options.get(key, key),
                    key="filter_league",
                )
            with filter_cols[1]:
                market_kind_options = {
                    "ALL": "Todos los picks",
                    "TEAM": "Mercados de equipo",
                    "PLAYER": "Player props",
                    "1X2": "1X2",
                    "GOALS": "Goles Over/Under",
                    "BTTS": "Ambos anotan",
                    "SHOTS": "Remates",
                    "SOT": "Remates al arco",
                    "FOULS": "Faltas",
                    "CARDS": "Tarjetas",
                }
                selected_kind = st.selectbox(
                    "TIPO DE PICK",
                    options=list(market_kind_options.keys()),
                    format_func=lambda key: market_kind_options.get(key, key),
                    key="filter_kind",
                )
            with filter_cols[2]:
                window = st.select_slider(
                    "VENTANA MÓVIL",
                    options=[5, 10, 15, 20],
                    value=10,
                    key="filter_window",
                )
            with filter_cols[3]:
                min_ev = st.slider(
                    "EV% MÍNIMO",
                    min_value=-10.0,
                    max_value=20.0,
                    value=0.0,
                    step=0.5,
                    key="filter_min_ev",
                )

        league_filter = None if selected_league == "ALL" else selected_league

        tab_picks, tab_scanner, tab_match = st.tabs([
            "PICKS DESTACADOS",
            "SCANNER EV+",
            "ANÁLISIS POR PARTIDO",
        ])

        with tab_picks:
            render_picks_tab(conn, league_filter, int(window), float(min_ev), selected_kind)
        with tab_scanner:
            render_scanner_tab(conn, league_filter, int(window), float(min_ev), selected_kind)
        with tab_match:
            render_match_tab(conn, league_filter, int(window))
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


if __name__ == "__main__":
    main()
