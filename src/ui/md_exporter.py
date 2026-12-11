from datetime import datetime


def build_match_markdown(
    analysis: dict,
    window: int = 10,
    betwarrior_picks: list[dict] | None = None,
) -> str:
    """Genera un reporte estructurado en Markdown optimizado para auditoría táctica con IA."""
    info = analysis["match_info"]
    summary = analysis["model_summary"]
    edges = analysis["market_edges"]
    props = analysis["player_props"]
    bw_picks = betwarrior_picks or []

    h2h = summary["h2h"]
    btts = summary["btts"]
    samples = summary["sample_sizes"]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"# Reporte Estadístico `stat` — {info['home_team']} vs {info['away_team']}",
        f"- **Competición:** {info['league']}",
        f"- **Fecha del partido:** {info['date']}",
        f"- **Ventana analizada:** Últimos {window} partidos (muestra efectiva: {samples['home']} local / {samples['away']} visita)",
        f"- **Generado:** {now_str}",
        "",
        "## 1. Proyección Base del Modelo (Poisson Dixon-Coles + Empírico)",
        f"- **Goles esperados ($\lambda$):** {info['home_team']} **{summary['lambda_home']}** — **{summary['lambda_away']}** {info['away_team']} (Total proyectado: **{summary['lambda_total']}**)",
        f"- **Probabilidades 1X2:** Local **{h2h['HOME']*100:.1f}%** (cuota justa `{1/h2h['HOME']:.2f}`) | Empate **{h2h['DRAW']*100:.1f}%** (`{1/h2h['DRAW']:.2f}`) | Visitante **{h2h['AWAY']*100:.1f}%** (`{1/h2h['AWAY']:.2f}`)",
        f"- **Ambos Anotan (BTTS):** Sí **{btts['YES']*100:.1f}%** (`{1/btts['YES']:.2f}`) | No **{btts['NO']*100:.1f}%** (`{1/btts['NO']:.2f}`)",
        "",
        "### Líneas de Goles Totales (Over / Under)",
        "| Línea | Prob. Over | Cuota Justa Over | Prob. Under | Cuota Justa Under | Respaldo Histórico |",
        "| :--- | :---: | :---: | :---: | :---: | :--- |",
    ]

    for line_val, probs_dict in summary["totals"].items():
        p_ov = probs_dict["Over"]
        p_un = probs_dict["Under"]
        sample_txt = summary["totals_samples"].get(line_val, "-")
        lines.append(
            f"| {line_val} | {p_ov*100:.1f}% | {1/p_ov:.2f} | {p_un*100:.1f}% | {1/p_un:.2f} | {sample_txt} |"
        )

    lines.extend(["", "## 2. Mercados Evaluados vs. Casas de Apuestas (EV)"])
    if edges:
        lines.extend([
            "| Mercado / Selección | Casa | Cuota | Cuota Justa | Prob. Modelo | EV% | Quarter-Kelly |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for e in edges:
            lines.append(
                f"| {e['pick']} | {e['bookmaker']} | {e['odds']:.2f} | {e['fair_odds']:.2f} | "
                f"{e['prob_model']*100:.1f}% | **{e['ev_pct']:+.2f}%** | {e['kelly_pct']:.2f}% |"
            )
    else:
        lines.append("- *Sin cuotas automáticas cargadas para este partido todavía.*")

    if bw_picks:
        lines.extend([
            "",
            "## 3. Simulación Manual — Cuotas BetWarrior",
            "| Selección | Cuota BetWarrior | Cuota Justa | Prob. Modelo | EV% | Quarter-Kelly |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for bw in bw_picks:
            lines.append(
                f"| {bw['pick']} | {bw['odds']:.2f} | {bw['fair_odds']:.2f} | "
                f"{bw['prob_model']*100:.1f}% | **{bw['ev_pct']:+.2f}%** | {bw['kelly_pct']:.2f}% |"
            )

    lines.extend(["", "## 4. Top Player Props (Apariciones >= 45 min)"])
    if props:
        lines.extend([
            "| Equipo | Jugador | Mercado | Promedio | Min/Partido | Acierto | Prob. Modelo | Cuota Justa |",
            "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        ])
        for p in props[:12]:
            lines.append(
                f"| {p['team']} | {p['player']} | {p['market']} | {p['avg_per_match']} | "
                f"{p['avg_minutes']}' | {p['hits']} | {p['prob_model']*100:.1f}% | {p['fair_odds']:.2f} |"
            )
    else:
        lines.append("- *Aún no hay suficientes partidos jugados en la base para proyectar player props de estos equipos.*")

    lines.extend([
        "",
        "---",
        "### Instrucción sugerida para auditoría IA:",
        "> Evaluá estos números fríos del modelo frente al contexto cualitativo actual del partido: "
        "posibles bajas/lesiones, rotación por doble competencia, estilo táctico de ambos técnicos, "
        "clima y perfil del árbitro. Indicá cuáles de los picks con EV+ tienen respaldo futbolístico real y cuáles conviene descartar.",
    ])

    return "\n".join(lines)