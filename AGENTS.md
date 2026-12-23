# Contexto y Reglas del Proyecto `stat`

## 1. Propósito y Alcance
- `stat` es una aplicación web abierta y gratuita para análisis estadístico de fútbol y detección de Expected Value (EV+).
- Competiciones objetivo: Premier League, LaLiga, Serie A, Ligue 1, UEFA Champions League, Europa League, Conference League, Liga Profesional Argentina, Copa Argentina, Brasileirão Série A, Copa do Brasil, CONMEBOL Libertadores y CONMEBOL Sudamericana.
- Alcance inicial MVP (ver `docs/PLAN_STAT.md`): Premier League, LaLiga, Serie A, Ligue 1, Liga Profesional y Brasileirão.
- Casas de apuestas de referencia: **Bet365**, **Betano**, **1xBet** (vía API, solo si tienen cuota real) y **BetWarrior** (simulación manual editable en interfaz, vacía por defecto).

## 2. Reglas de Seguridad Obligatorias
- **SQL Injection:** Todas las consultas a SQLite deben usar parámetros `?`. Si se interpolan nombres de tablas o columnas dinámicas, validarlos estrictamente contra una whitelist explícita.
- **XSS / Inyección HTML:**
  - En Python/Streamlit legacy: nunca renderizar strings provenientes de la base de datos o APIs externas dentro de `st.markdown(..., unsafe_allow_html=True)` sin sanitizar previamente con `html.escape()`.
  - En React/Next.js: prohibido usar `dangerouslySetInnerHTML`, `innerHTML` o interpolar strings de JSON externos en URLs sin validar esquema (`https:`/`http:` o rutas relativas seguras). Renderizar siempre como texto escapado por React y validar payloads JSON contra el contrato de datos.
- **Gestión de secretos:** Jamás hardcodear API keys ni incluirlas en archivos JSON estáticos públicos (`NEXT_PUBLIC_*` prohibido para secretos). Leer exclusivamente desde `os.getenv()` / `st.secrets` / GitHub Actions Secrets.
- **Resiliencia y validación:** Validar rangos numéricos en inputs de usuario tanto en Python como en React (cuotas `> 1.01`, ventanas `> 0`), fijar `timeout` en toda petición HTTP externa y capturar excepciones sin exponer trazas internas ni rutas del servidor en la UI.

## 3. Sistema de Diseño UI y Arquitectura Frontend
- **App deportiva, modo oscuro, primero celular (360 px) y luego escritorio.**
- **Paleta de color:**
  - Fondo principal: `#0E1116`
  - Superficie (tarjetas/paneles): `#171B22`
  - Texto principal: `#F2F4F8`
  - Texto secundario: `#9AA4B2`
  - Verde (positivo / acierto / confirmado): `#2ED47A`
  - Cian (informativo / acción / destacado): `#38BDF8`
  - Ámbar (alerta / datos viejos / revisar): `#F5A623`
  - Rojo (error / negativo): `#F87171`
- **Estilo y tipografía:** tarjetas con `border-radius: 14px`, separación generosa, tipografía `Inter` y números tabulares (`font-variant-numeric: tabular-nums`).
- **Accesibilidad e íconos:** íconos SVG, **sin emojis** en interfaz, botones, tablas ni reportes Markdown. El color nunca es la única señal (acompañar siempre con texto, etiqueta o ícono). Contraste mínimo WCAG AA.
- **Lenguaje claro:** todo término técnico ("cuota justa", "EV", "muestra", etc.) tiene explicación al tocarlo o pasar el cursor.
- **Diseño móvil:** sin tablas anchas en celular (usar tarjetas o listas compactas en 360 px, sin scroll horizontal).
- **Arquitectura:** frontend en **Next.js estático** (exportación estática); **Python** solo para ingesta de datos, base SQLite y motor estadístico que genera JSON públicos. Se mantienen las reglas de seguridad de la sección 2 adaptadas a React.
