# Contexto y Reglas del Proyecto `stat`

## 1. Propósito y Alcance
- `stat` es una aplicación web abierta y gratuita para análisis estadístico de fútbol y detección de Expected Value (EV+).
- Competiciones objetivo: Premier League, LaLiga, Serie A, Ligue 1, UEFA Champions League, Europa League, Conference League, Liga Profesional Argentina, Copa Argentina, Brasileirão Série A, Copa do Brasil, CONMEBOL Libertadores y CONMEBOL Sudamericana.
- Casas de apuestas de referencia: **Bet365**, **Betano**, **1xBet** (vía API) y **BetWarrior** (simulación manual editable en interfaz).

## 2. Reglas de Seguridad Obligatorias
- **SQL Injection:** Todas las consultas a SQLite deben usar parámetros `?`. Si se interpolan nombres de tablas o columnas dinámicas, validarlos estrictamente contra una whitelist explícita.
- **XSS / Inyección HTML:** Nunca renderizar strings provenientes de la base de datos o APIs externas dentro de `st.markdown(..., unsafe_allow_html=True)` sin sanitizar previamente con `html.escape()`.
- **Gestión de secretos:** Jamás hardcodear API keys. Leer exclusivamente desde `os.getenv()` o `st.secrets`.
- **Resiliencia y validación:** Validar rangos numéricos en inputs de usuario (cuotas > 1.01, ventanas > 0), fijar `timeout` en toda petición HTTP externa y capturar excepciones sin exponer trazas internas ni rutas del servidor en la UI.

## 3. Sistema de Diseño UI ("Diseño Web Sostenible" + Arquitectura ScoutPicks)
- **Cero emojis:** Prohibido usar emojis en títulos, botones, etiquetas, tablas o reportes Markdown. Usar tipografía limpia, badges de texto en mayúsculas o íconos SVG minimalistas.
- **Estética Visual (Editorial / Sustainable Web Design):**
  - Fondo principal blanco puro (`#FFFFFF`) y superficies secundarias gris mineral suave (`#F7F8F8`).
  - Contenedores rectangulares con bordes sólidos de alto contraste (`1.5px solid #111111`), esquinas rectas (`border-radius: 0px` o `2px`) y sin sombras difusas (`box-shadow: none`).
  - Tipografía grotesk limpia (`Space Grotesk` / `Inter` / `Plus Jakarta Sans`) con jerarquía fuerte en mayúsculas para navegación y etiquetas.
  - Paleta de acentos planos: Cian eléctrico (`#00A8E8`) para bloques informativos destacados, Verde hoja (`#2ECC71`) para métricas de acierto alto (>= 75%) y EV+, y Ámbar (`#F59E0B`) para alertas.
- **Estructura UX (Inspirada en ScoutPicks sin paywalls):**
  - Barra superior horizontal de navegación + barra de filtros enmarcada (`Competición`, `Tipo de Pick`, `Ventana Móvil`, `EV% Mínimo`).
  - Grilla de **Tarjetas de Picks Destacados** (sin bloqueos Pro) mostrando: Entidad (Jugador/Equipo), Competición y Partido, Mercado/Ángulo estadístico, fracción de acierto (`8/10`, `10/10`) con badge de porcentaje, **cuotas comparadas lado a lado de Bet365, Betano y 1xBet** + input rápido para BetWarrior, y un panel desplegable al hacer clic para auditar el historial partido a partido que respalda ese pick.