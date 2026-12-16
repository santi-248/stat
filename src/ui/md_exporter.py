"""Exportacion de reportes Markdown para auditoria con IA (sin emojis)."""

from __future__ import annotations

import math
from datetime import datetime

from src.security import BOOK_LABELS, CANONICAL_BOOKS, clamp_int, valid_odds


def _md(value: object) -> str:
    """Sanea una celda Markdown: sin saltos de linea ni pipes sin escapar."""
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    text = " ".join(text.split())
    return text or "-"


def _prob(value: object) -> float | None:
    try:
        prob = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(prob) or prob <= 0 or prob > 1:
        return None
    return prob


def _fmt_pct(prob: object) -> str:
    p = _prob(prob)
    if p is None:
        try:
            raw = float(prob) * 100
        except (TypeError, ValueError):
            return "-"
        if not math.isfinite(raw):
            return "-"
        return f"{raw:.1f}%"
    return f"{p * 100:.1f}%"


def _fmt_odds(value: object) -> str:
    odds = valid_odds(value)
    if odds is None or odds <= 1.01:
        return "-"
    return f"{odds:.2f}"


def _fmt_ev(value: object) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(num):
        return "-"
    return f"{num:+.2f}%"


def _fmt_plain_pct(value: object) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(num):
        return "-"
    return f"{num:.2f}%"


def _book_cell(pick: dict, book: str) -> str:
    books = pick.get("books") if isinstance(pick.get("books"), dict) else {}
    quote = books.get(book) if isinstance(books, dict) else None
    if not isinstance(quote, dict):
        return "-"
    odds = valid_odds(quote.get("odds"))
    if odds is None or odds <= 1.01:
        return "-"
    ev = quote.get("ev_pct")
    if ev is None:
        prob = _prob(pick.get("prob_model"))
        if prob is not None:
            ev = (prob * odds - 1.0) * 100
    if ev is None:
        return f"{odds:.2f}"
    ev_txt = _fmt_ev(ev)
    return f"{odds:.2f} ({ev_txt})"


def _betwarrior_cells(pick: dict) -> tuple[str, str]:
    bw = valid_odds(pick.get("bw_odds"))
    if bw is None or bw <= 1.01:
        return "-", "-"
    prob = _prob(pick.get("prob_model"))
    if prob is None:
        return f"{bw:.2f}", "-"
    ev_pct = (prob * bw - 1.0) * 100.0
    return f"{bw:.2f}", _fmt_ev(ev_pct)


def _row(cells: list[object]) -> str:
    return "| " + " | ".join(_md(cell) for cell in cells) + " |"


def build_picks_markdown(picks: list[dict], window: int = 10) -> str:
    """Reporte .md de los picks marcados, con cuotas de las tres casas y BetWarrior."""
    window = clamp_int(window, 1, 60, 10)
    safe_picks = [pick for pick in (picks or []) if isinstance(pick, dict)]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Reporte estadístico stat",
        f"- **Generado:** {now_str}",
        f"- **Ventana:** últimos {window} partidos",
        f"- **Picks incluidos:** {len(safe_picks)}",
        "",
        "## Picks seleccionados",
    ]
    if not safe_picks:
        lines.append("- Ningún pick fue marcado para este reporte.")
    else:
        lines.extend([
            "| Entidad | Partido | Mercado | Frecuencia | Prob. modelo | Cuota justa | "
            "Bet365 | Betano | 1xBet | BetWarrior | EV BetWarrior |",
            "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ])
        for pick in safe_picks:
            entity = pick.get("entity", "-")
            team = pick.get("team")
            if team and team != entity:
                entity = f"{entity} ({team})"
            freq_parts = [
                pick.get("freq_window"),
                pick.get("freq_venue"),
                pick.get("freq_avg"),
            ]
            freq = "; ".join(str(part) for part in freq_parts if part)
            bw_odds, bw_ev = _betwarrior_cells(pick)
            match_info = f"{pick.get('match', '-')} ({pick.get('date', '-')})"
            lines.append(
                _row(
                    [
                        entity,
                        match_info,
                        pick.get("market", "-"),
                        freq or "-",
                        _fmt_pct(pick.get("prob_model")),
                        _fmt_odds(pick.get("fair_odds")),
                        _book_cell(pick, "bet365"),
                        _book_cell(pick, "betano"),
                        _book_cell(pick, "onexbet"),
                        bw_odds,
                        bw_ev,
                    ]
                )
            )

        lines.extend(["", "## Historial de respaldo"])
        for pick in safe_picks:
            lines.append(f"### {_md(pick.get('entity', '-'))} — {_md(pick.get('market', '-'))}")
            lines.append(
                f"{_md(pick.get('match', '-'))} · {_md(pick.get('league', '-'))} · "
                f"{_md(pick.get('date', '-'))}"
            )
            history = pick.get("history") or []
            if not isinstance(history, list) or not history:
                lines.append("- Sin filas de historial en la muestra.")
                lines.append("")
                continue
            lines.extend([
                "| Fecha | Equipo | Rival | Condición | Minutos | Valor | Cumplió |",
                "| :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
            ])
            for row in history:
                if not isinstance(row, dict):
                    continue
                cumplio = "Sí" if row.get("hit") else "No"
                team = row.get("team") or pick.get("entity", "-")
                lines.append(
                    _row(
                        [
                            row.get("date", "-"),
                            team,
                            row.get("opponent", "-"),
                            row.get("venue", "-"),
                            row.get("minutes", "-"),
                            row.get("value", "-"),
                            cumplio,
                        ]
                    )
                )
            lines.append("")

    lines.extend([
        "---",
        "### Instrucción para auditoría con IA",
        "> Evalúa estos números del modelo frente al contexto del partido: bajas, rotación, "
        "estilo de juego, clima y árbitro. Indica qué picks con EV positivo tienen respaldo "
        "futbolístico y cuáles conviene descartar. Las cuotas BetWarrior fueron cargadas a mano.",
    ])
    return "\n".join(lines)


def build_match_markdown(
    analysis: dict,
    window: int = 10,
    betwarrior_picks: list[dict] | None = None,
) -> str:
    """Reporte de un partido con probabilidades, cuotas por casa y player props."""
    window = clamp_int(window, 1, 60, 10)
    analysis = analysis if isinstance(analysis, dict) else {}
    info = analysis.get("match_info") if isinstance(analysis.get("match_info"), dict) else {}
    summary = analysis.get("model_summary") if isinstance(analysis.get("model_summary"), dict) else {}
    edges = analysis.get("market_edges") if isinstance(analysis.get("market_edges"), list) else []
    props = analysis.get("player_props") if isinstance(analysis.get("player_props"), list) else []
    quotes = analysis.get("quotes") if isinstance(analysis.get("quotes"), dict) else {}
    bw_picks = betwarrior_picks or []
    home_team = info.get("home_team", "Local")
    away_team = info.get("away_team", "Visitante")
    h2h = summary.get("h2h") if isinstance(summary.get("h2h"), dict) else {}
    btts = summary.get("btts") if isinstance(summary.get("btts"), dict) else {}
    samples = summary.get("sample_sizes") if isinstance(summary.get("sample_sizes"), dict) else {}
    totals = summary.get("totals") if isinstance(summary.get("totals"), dict) else {}
    totals_samples = (
        summary.get("totals_samples") if isinstance(summary.get("totals_samples"), dict) else {}
    )
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    def justa(prob: object) -> str:
        p = _prob(prob)
        return f"{(1 / p):.2f}" if p is not None else "-"

    lines = [
        f"# Reporte estadístico stat — {_md(home_team)} vs {_md(away_team)}",
        f"- **Competición:** {_md(info.get('league', '-'))}",
        f"- **Fecha del partido:** {_md(info.get('date', '-'))}",
        (
            f"- **Ventana analizada:** últimos {window} partidos "
            f"(muestra efectiva: {_md(samples.get('home', 0))} local / "
            f"{_md(samples.get('away', 0))} visita)"
        ),
        f"- **Generado:** {now_str}",
        "",
        "## 1. Proyección del modelo",
        (
            f"- **Goles esperados:** {_md(home_team)} **{_md(summary.get('lambda_home', '-'))}** — "
            f"**{_md(summary.get('lambda_away', '-'))}** {_md(away_team)} "
            f"(total **{_md(summary.get('lambda_total', '-'))}**)"
        ),
        (
            f"- **1X2:** Local **{_fmt_pct(h2h.get('HOME'))}** (justa `{justa(h2h.get('HOME'))}`) | "
            f"Empate **{_fmt_pct(h2h.get('DRAW'))}** (`{justa(h2h.get('DRAW'))}`) | "
            f"Visitante **{_fmt_pct(h2h.get('AWAY'))}** (`{justa(h2h.get('AWAY'))}`)"
        ),
        (
            f"- **Ambos anotan:** Sí **{_fmt_pct(btts.get('YES'))}** (`{justa(btts.get('YES'))}`) | "
            f"No **{_fmt_pct(btts.get('NO'))}** (`{justa(btts.get('NO'))}`)"
        ),
        "",
        "### Líneas de goles",
        "| Línea | Prob. Over | Cuota justa Over | Prob. Under | Cuota justa Under | Respaldo |",
        "| :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for line_val, probs_dict in totals.items():
        if not isinstance(probs_dict, dict):
            continue
        p_ov = probs_dict.get("Over")
        p_un = probs_dict.get("Under")
        sample_txt = totals_samples.get(line_val, "-")
        lines.append(
            _row([
                line_val,
                _fmt_pct(p_ov),
                justa(p_ov),
                _fmt_pct(p_un),
                justa(p_un),
                sample_txt,
            ])
        )

    lines.extend(["", "## 2. Cuotas por casa"])
    if quotes:
        lines.extend([
            "### Comparador de cuotas (Bet365 / Betano / 1xBet)",
            "| Mercado | Selección | Línea | Bet365 | Betano | 1xBet |",
            "| :--- | :--- | :---: | :---: | :---: | :---: |",
        ])
        for key, by_book in quotes.items():
            if not isinstance(by_book, dict):
                continue
            if isinstance(key, (tuple, list)) and len(key) == 3:
                market, selection, line = key
            else:
                market, selection, line = key, "-", "-"
            quote_cells = []
            for book in CANONICAL_BOOKS:
                odds = valid_odds(by_book.get(book))
                quote_cells.append(f"{odds:.2f}" if odds is not None and odds > 1.01 else "-")
            lines.append(
                _row([market, selection, "-" if line is None else line, *quote_cells])
            )
    if edges:
        lines.extend([
            "### Detalle de valor esperado por casa",
            "| Mercado | Casa | Cuota | Cuota justa | Prob. modelo | EV% | Quarter-Kelly |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            book = str(edge.get("bookmaker", ""))
            label = BOOK_LABELS.get(book, book)
            lines.append(
                _row([
                    edge.get("pick", "-"),
                    label,
                    _fmt_odds(edge.get("odds")),
                    _fmt_odds(edge.get("fair_odds")),
                    _fmt_pct(edge.get("prob_model")),
                    _fmt_ev(edge.get("ev_pct")),
                    _fmt_plain_pct(edge.get("kelly_pct", 0.0)),
                ])
            )
    else:
        lines.append("- Sin cuotas automáticas cargadas para este partido.")

    if bw_picks:
        lines.extend([
            "",
            "## 3. Simulación manual BetWarrior",
            "| Selección | Cuota BetWarrior | Cuota justa | Prob. modelo | EV% | Quarter-Kelly |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for bw in bw_picks:
            if not isinstance(bw, dict):
                continue
            lines.append(
                _row([
                    bw.get("pick", "-"),
                    _fmt_odds(bw.get("odds")),
                    _fmt_odds(bw.get("fair_odds")),
                    _fmt_pct(bw.get("prob_model")),
                    _fmt_ev(bw.get("ev_pct")),
                    _fmt_plain_pct(bw.get("kelly_pct")),
                ])
            )

    lines.extend(["", "## 4. Player props (apariciones de al menos 45 minutos)"])
    if props:
        lines.extend([
            "| Equipo | Jugador | Mercado | Promedio | Min/partido | Acierto | Prob. modelo | Cuota justa |",
            "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for prop in props[:12]:
            if not isinstance(prop, dict):
                continue
            lines.append(
                _row([
                    prop.get("team", "-"),
                    prop.get("player", "-"),
                    prop.get("market", "-"),
                    prop.get("avg_per_match", "-"),
                    prop.get("avg_minutes", "-"),
                    prop.get("hits", "-"),
                    _fmt_pct(prop.get("prob_model")),
                    _fmt_odds(prop.get("fair_odds")),
                ])
            )
    else:
        lines.append("- Sin muestra suficiente para player props de estos equipos.")

    lines.extend([
        "",
        "---",
        "### Instrucción para auditoría con IA",
        "> Evalúa estos números frente a bajas, rotación, estilo de juego, clima y árbitro. "
        "Indica qué picks con EV positivo tienen respaldo y cuáles conviene descartar.",
    ])
    return "\n".join(lines)
