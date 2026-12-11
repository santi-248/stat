# stat

Motor estadístico abierto ($0/mes) para análisis de fútbol y detección de valor esperado positivo (EV+). Combina extracción de datos históricos (FBref / Sofascore vía `soccerdata`), modelado probabilístico (Poisson bivariado con ajuste Dixon-Coles + frecuencias empíricas condicionales) y comparación de cuotas pre-partido (Bet365, Betano, 1xBet y simulador manual para BetWarrior).

## Arquitectura del Proyecto

```text
stat/
├── .github/workflows/   # Automatización de actualización de datos (GitHub Actions)
├── config/              # Diccionarios portables de ligas y alias de equipos
├── data/                # Base de datos SQLite (stat.db)
├── docs/                # Documentación técnica y arquitectura
├── scripts/             # Scripts CLI de recolección, motor y actualización
├── src/
│   ├── collectors/      # Ingesta incremental de estadísticas y cuotas
│   ├── database/        # Esquema SQLite relacional (3FN) y conexiones
│   ├── engine/          # Filtros contextuales, Poisson/Empírico y cálculo EV+
│   └── ui/              # Web App en Streamlit y exportador Markdown para IA
├── AGENTS.md            # Contexto, reglas de seguridad y guía de diseño para IA
└── requirements.txt