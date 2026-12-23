# stat

Motor estadístico abierto para análisis de fútbol y detección de valor esperado positivo (EV+). Combina ingesta histórica (FBref / Sofascore vía `soccerdata`), modelado probabilístico (Poisson bivariado con ajuste Dixon-Coles y frecuencias empíricas) y comparación contra cuotas pre-partido (1xBet, Betano y simulador manual para BetWarrior).

> **Estado actual:** en transición arquitectónica hacia un frontend estático en Next.js y un pipeline Python/SQLite reproducible. Ver [ESTADO_ACTUAL.md](ESTADO_ACTUAL.md) y [docs/PLAN_STAT.md](docs/PLAN_STAT.md).

## Arquitectura del Proyecto

```text
stat/
├── .devcontainer/       # Configuración Dev Container (Python 3.12)
├── .github/workflows/   # CI (pytest + ruff) y actualización de datos
├── config/              # Diccionarios portables de ligas y alias de equipos
├── data/                # Base de datos SQLite (stat.db)
├── docs/                # Arquitectura, plan de desarrollo y capturas
├── scripts/             # CLI de descarga, validación, recolección y motor
├── src/
│   ├── collectors/      # Ingesta incremental de estadísticas y cuotas
│   ├── database/        # Esquema SQLite relacional y conexiones
│   ├── engine/          # Filtros contextuales, Poisson/Empírico y EV+
│   ├── ui/              # App web actual en Streamlit y exportador Markdown
│   └── security.py      # Validación, whitelist SQL, escape HTML y secretos
├── tests/               # Pruebas automatizadas con pytest
├── pyproject.toml       # Configuración de pytest y ruff
├── requirements.txt     # Dependencias de ejecución fijadas (Python 3.12)
├── requirements-dev.txt # Dependencias de desarrollo (pytest, ruff)
└── AGENTS.md            # Reglas de seguridad, alcance y sistema de diseño
```

## Requisitos e Instalación Local (Python 3.12)

```bash
python -m venv .venv312
# Windows PowerShell:
.venv312\Scripts\Activate.ps1
# Linux / macOS:
# source .venv312/bin/activate

pip install --upgrade pip
pip install -r requirements.txt -r requirements-dev.txt
```

Variables de entorno (crear `.env` a partir de `.env.example`, nunca commitear valores reales):
- `THE_ODDS_API_KEY`: clave de The Odds API v4 para descarga de cuotas.
- `ODDSPAPI_KEY`: reservada en `.env.example` (aún no integrada en código).

## Descarga y Validación de `stat.db`

La persistencia remota de `data/stat.db` está preparada para **GitHub Releases** (tag `data-latest`).

> **Aviso de visibilidad:** el repositorio `santi-248/stat` es **público**, por lo que cualquier asset subido a GitHub Releases (`stat.db`, `stat-prev.db`, `stat.db.sha256`) también será descargable públicamente.

Para descargar y verificar la base en una copia limpia del proyecto (requiere que el release `data-latest` exista):

```bash
python scripts/download_db.py
```

Para validar integridad referencial y comprobar que las filas no hayan caído respecto de una versión previa:

```bash
python scripts/validate_db.py --db data/stat.db
python scripts/validate_db.py --db data/stat.db --previous data/stat-prev.db
```

## Ejecución

- **App web actual (Streamlit):**
  ```bash
  streamlit run src/ui/app.py
  ```
- **Inicializar base vacía:**
  ```bash
  python -m src.database.db
  ```
- **Ejecutar motor por consola (solo lectura):**
  ```bash
  python -m scripts.run_engine
  ```

## Tests y Linter

```bash
ruff check .
pytest
```
