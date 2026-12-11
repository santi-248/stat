# Arquitectura y Alcance — `stat` (v1.0)

## 1. Propósito
Motor abierto ($0/mes) para detectar apuestas de valor esperado positivo (EV+) en fútbol mediante frecuencias empíricas condicionales, distribuciones de Poisson ajustadas por rival y comparación contra cuotas reales de mercado.

## 2. Competiciones Objetivo
- **Europa:** Premier League, LaLiga, Serie A, Ligue 1, UEFA Champions League, UEFA Europa League, UEFA Conference League.
- **Sudamérica:** Liga Profesional Argentina, Copa Argentina, Brasileirão Série A, Copa do Brasil, CONMEBOL Libertadores, CONMEBOL Sudamericana.

## 3. Casas de Apuestas de Referencia
- **Automáticas (vía API):** Bet365, Betano, 1xBet.
- **Manual (en interfaz):** BetWarrior (input editable en vivo para recalcular EV%).

## 4. Arquitectura de 4 Capas
1. **Ingesta (`src/collectors/`):** Extracción incremental de estadísticas (FBref/Sofascore vía `soccerdata`) y cuotas pre-partido (OddsPapi / The Odds API).
2. **Persistencia (`data/stat.db`):** Base relacional SQLite almacenada en el repositorio para evitar consultas duplicadas y servir datos instantáneos a la web.
3. **Motor Analítico (`src/engine/`):** Muestras móviles (L5, L10, L20), filtros por condición (local/visitante) y minutos jugados (>= 45'), ajuste defensivo por rival, Poisson y cálculo de Edge %.
4. **Interfaz y Exportación (`src/ui/`):** App web en Streamlit desplegada en Streamlit Community Cloud (Modo Cero Instalación) + exportador de reportes `.md` estructurados para auditoría táctica con IA.

## 5. Definition of Done (DoD v1.0)
- [ ] Ingesta sin duplicados en `stat.db` para las ligas configuradas.
- [ ] Normalización de nombres de equipos entre fuentes de stats y casas de apuestas.
- [ ] Cálculo transparente de probabilidad modelo, cuota justa (fair odds) y EV%.
- [ ] Web funcional con edición manual de cuota (BetWarrior) y descarga de `.md` para IA.
- [ ] Actualización automática vía GitHub Actions + despliegue público en Streamlit Cloud.