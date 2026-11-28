# secinvestor

Mercado de lotes agrícolas tokenizados con bonos. Cada lote es un token, y el inversor sigue su rentabilidad y su
trazabilidad en una vista de trading con velas verdes y rojas, al lado del lote seleccionado.

## Bono en lugar de certificado de participación

Con un certificado de participación (CP) el inversor es socio del resultado: si el lote pierde por sequía, granizo o
mal manejo, el inversor pierde con él. En secinvestor el inversor compra un bono del lote:

- **Piso garantizado.** El cupón (por ejemplo 10 % anual hasta el vencimiento) se paga aunque el lote rinda menos.
- **El productor responde.** Si el lote pierde, el productor cubre la diferencia con seguro, cosecha prendada y fondo
  de garantía.
- **Excedente compartido.** Si el lote gana más que el cupón, el inversor cobra además una parte de lo que sobra.
- **Reputación pública.** Cada atraso o incumplimiento queda marcado en el perfil del productor y baja su puntaje.

## Arrancar

Doble clic en `feature\secinvestor\start.cmd`. Usa el entorno `.venv` de la carpeta principal (si no existe, ejecuta
antes `setup.ps1`), arranca Ollama y el servidor de Jota si hace falta (en una ventana minimizada, puerto 8765) y abre
`http://127.0.0.1:8790` en el navegador. La primera vez el navegador pide permiso para el micrófono. Opciones:
`start.cmd -Port 8791`, `-JotaPort 8766`, `-NoBrowser`. Para detenerlo, Ctrl+C en la ventana negra: también cierra a
Jota si lo arrancó él.

Sin Ollama la web funciona igual y Jota contesta con respuestas cortas armadas con los datos del lote.

## Pantallas

- **Mercado** (`#/`): los tres lotes de prueba (Casilda, Rosario y Tandil) con el valor del token, el cambio en
  24 horas, la curva de 45 días, la rentabilidad esperada, el piso y el pago esperado del bono y la reputación del
  productor.
- **Lote** (`#/lote/casilda`, `#/lote/rosario`, `#/lote/tandil`): velas diarias o semanales con medias de 7 y 25
  días, volumen, etapas de la campaña e imágenes satelitales marcadas. Al pasar el mouse por una vela se ve por qué se
  movió ese día. Debajo: qué movió el token en 150 días, escenarios bono frente a CP, métricas del lote (NDVI, lluvia,
  humedad, rinde, margen), trazabilidad y el historial del productor. A la derecha: el mapa de vigor del lote y el
  simulador del bono.
- **Bono vs CP** (`#/bonos`): la comparación y los escenarios de los tres lotes.

## Jota

El botón de abajo a la derecha abre a Jota, el mismo holograma de jotahcron, a pantalla completa encima del dashboard.
Si se abre desde un lote, Jota se centra en ese lote y lo presenta; si se abre desde el mercado, presenta los tres. Se le
habla como siempre y dibuja sus escenas del lote, el margen, el clima o los precios. Para volver al dashboard: `Esc`,
el botón «Volver al dashboard» o decirle «salir», «quiero ver el dashboard», «volvé al tablero».

Al abrirlo, Jota pasa al modo Agrotech si estaba en otro modo. Si el servidor de Jota no está en marcha, el botón abre
un chat de texto con los mismos datos y gráficas.

## Cómo se calcula el valor del token

El token arranca en 100 (el valor nominal del bono). Cada día su valor es `100 × (1 + rentabilidad esperada del lote)`,
y la rentabilidad sale de los mismos cálculos del modo Agrotech: precio del grano por rinde esperado, menos flete,
comercialización y costos por hectárea. El rinde esperado de cada día se ajusta con la lluvia de los 60 días previos
frente a lo normal y con el índice verde (NDVI) durante el crecimiento, y el peso del resultado crece con el avance de
la campaña. A eso se suma un movimiento chico de oferta y demanda, que cierra en cero el último día para que el valor
de hoy coincida con los números del lote.

## Datos

- Lotes: `vertical/agrotech/lote.ejemplo.json` (Casilda), `lote.rosario.ejemplo.json` y `lote.tandil.ejemplo.json`.
  En Casilda el lote, la siembra, el verdor, la lluvia y el suelo son datos satelitales abiertos reales; el resto es de
  ejemplo. Rosario y Tandil son de ejemplo.
- Bonos y productores: `feature/secinvestor/datos/bonos.json` (cupón, participación, garantías, suscripción e
  historial de cada productor). Todo de ejemplo.

## Archivos

- `servidor.py`: servidor web y API (`/api/lotes`, `/api/lotes/{id}`, `/api/holograma`, `/api/jota`).
- `mercado.py`: valor del token, velas, motivos, bono, escenarios y reputación.
- `jota.py`: elige el tema y la gráfica de cada pregunta y le pasa a Jota los datos del lote.
- `web/`: la página (`index.html`, `estilos.css`, `app.js`, `graficas.js`, `holograma.js`, `jota.js`), sin dependencias
  externas.
- Pruebas: `server/tests/test_secinvestor.py`.

Esta versión es una demostración: no suscribe bonos ni mueve dinero.
