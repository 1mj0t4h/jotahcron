# Verticales (`vertical/`)

Un modo, además de «Normal», es una vertical: un tema en el que trabajan Jota y los personajes (README, sección
«Modos: Agrotech»). Cada vertical es una carpeta aquí, con el mismo nombre que su id:

```
vertical/<id>/vertical.json         la definición
vertical/<id>/<datos>.ejemplo.json  los datos que trae el modo (los que se usan si la persona no puso los suyos)
```

Los datos que trae un modo pueden ser un ejemplo entero (`"ejemplo": true`) o un lote real con partes de ejemplo.
El de `agrotech/` es lo segundo: el Lote de prueba de LoTestigo, que arma `tools/agro_lot_from_lotestigo.py` con los
archivos de ese proyecto (sin internet, sin tocar nada allí). En un archivo así:

- `"ejemplo": false`.
- `"de_ejemplo": ["finanzas", "logistica", "clima.pronostico", …]` lista las partes que todavía son valores de
  ejemplo: un bloque entero o una parte suya. Los personajes y las escenas lo dicen; lo demás se dice como real.
- `"fuente": {"nombre": "LoTestigo", "nota": "datos abiertos de la NASA", "resumen": "…"}`: de dónde sale. `nota`
  es lo que se lee debajo de las escenas de datos reales, `resumen` lo que muestra el panel, y `nombre` lo que dice
  la tecla `D` («lote de LoTestigo») y el aviso cuando el archivo propio de la persona no sirve.
- Una etapa de la campaña que no se observó lleva `"estimada": true`; la que se observó, quién la vio (`"sensor"`,
  `"origen"`, `"margen_dias"`).

## `vertical.json`

| Clave | Qué es |
|---|---|
| `id` | minúsculas, igual que la carpeta (`agrotech`); nunca `normal` |
| `name`, `summary` | lo que muestran la lista de modos y el panel |
| `data.example` | el archivo de ejemplo, dentro de esta carpeta |
| `data.more` | otros lotes de ejemplo (`["lote.rosario.ejemplo.json", …]`): la persona los nombra para elegirlos |
| `data.own` | dónde puede poner la persona sus propios datos, dentro de la carpeta de documentos (`kb/`): `agrotech/lote.json` |
| `host` | el personaje que presenta (`jota`) |
| `tracks` | `{"A": {"title", "areas", "persona"?}, …}`: los temas; `persona` (opcional) da el track a un personaje. Un track sin personaje lo cubre el que presenta |
| `scenes` | `[{"id", "type", "track", "title", "words", "phrases"}]`: las escenas 3D y las palabras que las muestran. Una puede llevar `"general": true` |

Las palabras van sin tildes y en minúsculas. Se pueden agregar palabras; los `id` no se cambian (la página y el
renderer los usan). Cómo elegirlas:

- Una palabra suelta (`words`) vale 1 punto y una frase (`phrases`) vale 2; gana la escena con más puntos. Si
  empatan, gana la del track del personaje que habla y, si no, la que está antes en la lista.
- Una palabra que también se usa para otras cosas no va suelta, va dentro de una frase: «seguro» suelta mostraría
  la escena de seguros con «¿estás seguro?», así que la lista tiene «el seguro», «tengo seguro», «seguro contra»…
  Lo mismo con «zona», «fecha», «planta», «futuro», «bolsa» o «Rosario», y también con «camino» («vamos por buen
  camino»), «tarea», «etapa», «gestión», «riesgo», «origen», «ficha» («me cayó la ficha»), «prima» («mi prima»),
  «cobertura» (la del celular), «tasa» («tasa de error»), «pago» y «pagar», «guardar» y «almacenar» (datos),
  «terminal» y «descarga» (la de la compu), «estrés», «ingreso», «mercado» y «a cuánto está» («¿a cuánto está
  Rosario?» pregunta la distancia).
- Una palabra puede estar en dos escenas de tracks distintos: «cosecha» está en la campaña (track C) y en la
  cosecha con máquinas (track A). Con el personaje del track A es la cosecha; con Jota, la campaña.
- `"general": true` marca la escena para cuando no se nombra nada más (el lote). Sus palabras («lote»,
  «hectárea», «maíz») aparecen hablando de cualquier tema, así que cede ante cualquier otra escena nombrada: «¿cuál
  es el margen de mi lote?» muestra el margen.

Las pruebas `server/tests/js/scenes-match.test.mjs` tienen frases de ejemplo con la escena que deben mostrar y
frases que no deben mostrar ninguna, y leen la tabla `server/tests/data/scene_sentences.json`: unas 350 frases
(preguntas de productores, agrónomos y jurados a cada personaje, respuestas reales del modelo pieza por pieza y
charla de todos los días), cada una con la escena que espera una persona. Al cambiar palabras, la prueba dice qué
frase dejó de acertar; conviene agregar ahí la frase que motivó el cambio. Una definición rota (JSON mal escrito, el id distinto de la carpeta, un archivo fuera de la
carpeta, unos datos de ejemplo que no se pueden calcular) se salta y la consola lo dice; las demás cargan igual. Las
verticales se leen al arrancar: una nueva pide reiniciar.

## Las cuentas y lo que sabe cada personaje

Si hay un módulo `server/jotahcron/verticals/<id>/` (o `<id>.py`, con `-` cambiado por `_`), jotahcron lo usa:

- `build(datos, hoy) -> datos`: todas las cuentas, con código normal (el modelo no sabe hacer cuentas). Devuelve los
  datos del archivo con un bloque `calculos` dentro de cada bloque: es lo que dibujan las escenas.
- `validate(datos)`: lanza `Invalid("…")` con una frase en español si el archivo propio de la persona no sirve
  (falta algo, un tipo o un rango no tiene sentido). Entonces se usan los datos de ejemplo y el panel muestra la
  frase. Un JSON mal escrito dice la línea, el texto de alrededor y el error probable (una coma de más, una coma
  decimal, unas comillas que faltan). En Agrotech los montos pueden estar en otra moneda: `"moneda": "pesos"` y
  `"simbolo_moneda": "$"` (los rangos de los montos se agrandan; las claves siguen llamándose `_us`).
- `facts(datos, track) -> [frases]`: la «ficha» de cada track (`None` es el que presenta): frases cortas que ya
  contestan una pregunta, con palabras en vez de símbolos («dólares», «por ciento») y los números como los lee bien
  la voz («12355» sin punto de miles, «86,7» con coma). Unos 280 tokens en total por personaje: la primera pregunta
  después de un cambio de modo o de personaje los lee en frío.
- `FOCUS`, `HOST_FOCUS`: el tema de cada track en pocas palabras (lo que dice el personaje al entrar: «Hola, soy
  Ana. Logística: fletes, acopio y puerto.»).
- `COVERS`: las palabras de cada track para la línea que señala a los otros personajes («Otros temas: Ana ve
  fletes, acopio, silobolsas y puerto; …»). Van las palabras que trae una pregunta («margen», «seguro»,
  «trazabilidad»), no el nombre del área: un modelo chico no llega solo de «margen» a «finanzas». Medido con 30
  preguntas de otro track: con «logística, Ana; finanzas, Luis» el personaje nombró al correcto 13 veces; con
  esta lista, 28. Si cambias estas palabras, vuelve a medir: una sola palabra mueve respuestas que no tienen que
  ver.
- `kind(datos, track) -> "ejemplo" | "propio" | "mixto" | "cifras"` (opcional): qué son las frases de ese
  personaje. Decide el encabezado de su ficha («Datos de ejemplo:», «Datos de la persona:», «Datos del lote:») y el
  final de la regla. «mixto» es un lote real cuyas frases dicen qué es estimado o de ejemplo; «cifras», un track de
  un lote real cuyas cifras son todas de ejemplo (el personaje lo dice al entrar: «Mis cifras son de ejemplo.»).
- `example_marks(datos, track) -> [textos]` (opcional): las cifras y palabras que solo un valor de ejemplo pone en
  una respuesta («43597», «pronóstico», «vigor»). Si una respuesta trae una y no dice «ejemplo», jotahcron agrega
  «Es un dato de ejemplo.» donde termina la frase. El modelo lo dice solo la mayoría de las veces, no todas: que
  un dato de ejemplo se diga como tal no puede depender de eso.
- `estimate_marks(datos, track) -> [textos]` (opcional): lo mismo para las fechas estimadas («10 de marzo», «104
  días»): sin «estimado» o «estimada» en la respuesta, jotahcron agrega «Es una fecha estimada.».
- Cómo escribir un valor de ejemplo en la ficha de un lote real: en una frase propia cuyo nombre lo diga («Margen
  de ejemplo: 503 dólares…»). Medido: juntos en una frase («De ejemplo: vigor…; pronóstico…») el modelo los dijo
  sin la etiqueta 8 veces de 8; con coma («Margen, de ejemplo:»), 6 de 6; como nombre, la conservó en 9 o 10 de 14.

Sin módulo, los datos salen tal cual y los personajes no reciben ficha (solo la línea de su track). `agrotech/` es el
ejemplo completo, con sus pruebas en `server/tests/test_vertical.py` (los números del ejemplo, cada forma de archivo
propio inválido, el mensaje, la ficha y su tamaño). Conviene medir la ficha con el modelo de verdad: preguntas
típicas de cada personaje, varias veces, y ver que el número que sale es el de la línea correcta.

## Las escenas

Cada `type` de `scenes` es un módulo `web/js/holo/scenes/<type>.js` del renderer (docs/CONTRACT.md, «scenes in the
renderer»). Recibe la escena, `current.data` y el personaje en escena. Una vertical nueva puede reusar los tipos que
ya existen o agregar los suyos.
