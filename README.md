# jotahcron

Una compañía de voz que vive en este equipo y se muestra como un holograma. Le hablas a **Jota**, una esfera de luz
que te contesta en voz alta al momento, corto y al grano, como en una conversación. No guarda nada sobre ti: recuerda
solo la conversación desde que abriste jotahcron. Todo funciona sin internet: el modelo de lenguaje (Ollama), el
reconocimiento de voz, la voz y el análisis de los retratos son locales.

## Requisitos

- Windows 10 u 11, Python 3.13 y Google Chrome (o Edge).
- [Ollama](https://ollama.com/download) con dos modelos: `ollama pull gemma4:e2b-it-q4_K_M` (conversación y
  memoria) y `ollama pull embeddinggemma` (búsqueda en documentos y recuerdos). Opcional, y lo más rápido:
  `ollama pull gemma3:1b` para el perfil «Rápido».
- Unos 5 GB de disco para esos modelos y 0,8 GB para los de voz. En marcha ocupa unos 4 GB de RAM
  (medido: 1,1 GB el servidor con las voces y 2,4 GB los modelos en Ollama, más el navegador).
- Micrófono y altavoces. Con auriculares se evita que se oiga a sí misma.
- Opcional: una cámara, para que los personajes puedan mirar cuando se lo pides (ver «Cámara»).

## Instalación

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Crea el entorno `.venv`, instala las dependencias, descarga los modelos de voz (634 MB la primera vez, unos 5 minutos)
y los archivos del análisis facial que animan los retratos (MediaPipe: unos 29 MB de descarga, 35 MB en
`web/vendor/mediapipe/`), y comprueba Ollama. Se puede repetir cuando quieras: solo hace lo que falte (8 segundos si
ya está todo). El análisis facial también se instala o comprueba por separado con
`.venv\Scripts\python.exe scripts\setup_vision.py` (con `--check` solo comprueba).

## Arrancar

Doble clic en `start.cmd`. Arranca Ollama si hace falta, el servidor en `http://127.0.0.1:8765` y el holograma en
Chrome a pantalla completa. En este equipo el holograma aparece a los 12 segundos y las voces están listas a los 17.

- El holograma ocupa siempre una pantalla entera, sin botones ni barras: la segunda pantalla (proyector, monitor)
  si la hay y, si no, la del portátil. Se maneja con teclas (ver «Atajos de teclado»), y el panel se abre encima
  con `S`. Para ir a otra ventana usa `Alt+Tab`; `Alt+F4` cierra el holograma.
- Opciones: `start.cmd -Windowed` (en una ventana), `-Display 1` (elige pantalla), `-NoBrowser` (no abre
  ventanas), `-Port 8780` (otro puerto).
- Para detenerlo pulsa Ctrl+C en la ventana negra (si pregunta «Terminate batch job (Y/N)?», responde Y) o
  ciérrala. Con la memoria encendida (ver «Memoria»), Ctrl+C dedica antes hasta 15 segundos a anotar lo aprendido.

## Cómo hablarle

- Habla con naturalidad. Por defecto no hace falta nombrarla: te escucha sola y contesta en cuanto terminas (unos
  0,5 s de silencio tras una pregunta completa, más si te quedas a media frase; ver «Respuestas rápidas»). Para que
  solo conteste cuando la nombras, ver «Modo de escucha».
- Contesta en una o dos frases cortas, con lo concreto primero, y si no sabe algo lo dice.
- Mientras responde no la interrumpe nada de lo que se oye (otra voz, la tele, un ruido, su propio eco): para
  pararla di **«no»** cerca del micrófono, o pulsa `Esc` (ver «Interrumpir»).
- Con `Espacio` pulsado hablas sin esperar a que te detecte; si estaba hablando, se calla.
- `E` («Escuchar») apaga el micrófono y lo vuelve a encender; mientras está apagado se ve arriba a la derecha un pequeño
  micrófono tachado. Úsalo cuando haya otra conversación o un televisor cerca: en el modo normal contesta a
  cualquier voz (o calibra tu voz con `V` y enciende «Solo mi voz»: ver «Calibrar mi voz»).
- Si tienes que hablar fuerte para que te oiga, pulsa `V`: «Calibrar mi voz» ajusta el umbral a tu voz normal.
- También puedes escribirle desde el panel (`S`).

## Respuestas rápidas

Desde el 2026-11-26 contesta casi al instante y suena más como una persona:

- **Empieza a escuchar antes de que termines.** En tu primera pausa corta (0,28 s) el holograma ya le pasa al
  servidor lo que llevas dicho, que lo transcribe mientras sigue el silencio. Si lo que dijiste es una pregunta o
  una frase completa, basta con medio segundo de silencio (0,48 s) para que conteste. Si te quedaste a media frase
  («cuéntame algo sobre los…», «quiero ir a la playa y…») o dijiste una o dos palabras sueltas, te espera más
  (hasta 1,2 s). Si sigues hablando, lo provisional se descarta y escucha la frase entera, como siempre.
- **Reacción al instante.** Justo después de tu pregunta, el personaje dice algo corto con su propia voz,
  como «Mmm…», «Bueno…», «A ver…», «Okey…», «Eh…» o «Este…», mientras piensa la respuesta. No lo hace siempre
  (8 de cada 10 veces), nunca repite el mismo dos veces seguidas y no lo dice si la respuesta ya está lista.
  Tampoco lo hace si le escribes desde el panel, si solo le pides cambiar de personaje, si mira por la cámara
  (ahí ya dice «Déjame ver…») ni cuando le dices «no». Ese sonido no aparece en los subtítulos ni en la
  conversación, y mientras suena el «no» lo para igual que siempre. Se apaga en el panel → Ajustes → Audio →
  «Reacción al instante».
- **El «Mmm…» ahora es un murmullo de verdad** (2026-11-26). Antes la voz deletreaba las letras («eme, eme, eme»).
  Ahora es un solo «mmm» con la boca cerrada, en la voz de cada personaje, de medio segundo a dos tercios de segundo.
  Además, todas las reacciones suenan más lentas y más suaves que la respuesta, como alguien que está pensando, y
  terminan sin cortarse de golpe. Al arrancar, jotahcron prueba el murmullo de cada voz. Si no le sale limpio (las
  voces Supertonic 3, por ejemplo), ese personaje dice «Okey…», lento y suave. Da igual cómo lo escribas en la
  lista (`Mm`, `Hmm`, `Mhm`): siempre es el murmullo y nunca se deletrea. Otra palabra sin vocales, como `Pff`,
  se ignora.
- **Para que siempre diga «ok…»**, pon en `config.json`, dentro de `audio`: `"reaction_fillers": ["Okey…"]`. Se
  escribe «Okey» porque así la voz lo lee como la palabra («Ok…» casi no suena).
- **Habla mientras va escribiendo.** No espera a tener la primera frase entera: empieza tras unas pocas palabras
  («La capital de Italia…») y sigue por partes («…es Roma.»). Entre parte y parte puede hacer una pausa corta,
  como alguien que piensa mientras habla. Las partes se cortan donde una persona haría una pausa (una coma, antes
  de «y», «pero», «que», «para»…), nunca después de «la», «de» o «y», ni en medio de un número o de un nombre.
  Lo que lees en los subtítulos y en el panel es exactamente lo que escribió el modelo.
- **Ajustes** (en `config.json`, sección `audio`): `early_pause_ms` (0,28 s; 0 lo apaga y vuelve a esperar el
  silencio completo), `complete_silence_ms` (0,48 s) e `incomplete_silence_ms` (1,2 s) para el silencio después
  de una frase completa o a medias, `speak_pieces` (hablar por partes), `reaction`, `reaction_fillers` (la lista
  de sonidos; uno que diga «no» se ignora), `reaction_chance` (0,8), `reaction_delay_ms` (0: la reacción suena en
  cuanto te entendió), `reaction_speed` (0,85: qué tan lenta es la reacción comparada con lo que dice el personaje;
  el murmullo va un poco más lento todavía) y `reaction_gain` (0,7: qué tan fuerte suena comparada con la
  respuesta).
- Si te corta cuando haces una pausa a media frase, sube `complete_silence_ms` (por ejemplo a 650, lo de antes).
- **Lo medido en esta laptop** (16 preguntas antes y 16 después, alternadas, con gemma4:e2b y otros programas
  usando la CPU; medianas desde que dejas de hablar): la reacción suena a los 0,94 s, la respuesta empieza a
  sonar a los 1,74 s (antes 2,41 s) y entre parte y parte quedan en total unos 0,4 s de pausas. Lo que más pesa
  ahora es la transcripción (0,35–0,6 s) y las primeras palabras del modelo. Esto se midió con
  `reaction_delay_ms` en 150; ahora viene en 0 (ver «Medido al integrar todo»).
- **Revisado el 2026-11-26.** Vuelto a medir con la misma prueba: la reacción suena a los 0,94 s y la respuesta a
  los 1,70 s (antes 2,54 s). Se corrigieron cuatro detalles: con `early_pause_ms` por debajo de 0,24 s la
  transcripción adelantada nunca se aprovechaba (ahora sí); si algo falla después del «Mmm…», el personaje ahora
  dice que algo falló en vez de quedarse callado; una respuesta que se corta a medias igual termina bien en el
  holograma; y al cerrar jotahcron mientras transcribe ya no empieza a contestar.
- **Medido al integrar todo (2026-11-26, sin otros programas usando la CPU; 16 preguntas antes y 16 después,
  alternadas):** la reacción suena a los 0,77 s (entre 0,70 y 0,97) y la respuesta empieza a los 1,61 s (entre
  1,36 y 2,10); antes empezaba a los 2,33 s (entre 1,69 y 2,90). La reacción ya no espera 0,15 s
  (`reaction_delay_ms` viene en 0): la primera parte de una respuesta nunca llegó antes de medio segundo, así
  que esa espera solo la atrasaba.

## Calibrar mi voz

Para que te oiga con tu voz normal desde donde sueles estar, y para que solo tu voz la active.

- **Cómo.** Pulsa `V` en el holograma, o panel → Ajustes → Audio → «Calibrar mi voz». Se hace en el aparato que
  está escuchando en ese momento: la ventana de la PC o, si hay un teléfono conectado, el teléfono (lo lanzas
  desde la PC). Mientras dura, el personaje ni escucha ni contesta, y si estaba hablando se calla.
- **Qué te pide.** Primero «Quédate donde sueles estar y habla normal, sin gritar». Luego cinco frases cortas, una
  por una, con un medidor de nivel en vivo. Cuando oye una entera pasa sola a la siguiente; si fue muy corta, muy
  bajita, saturada, con mucho ruido o no se entendió, te la pide otra vez y te dice por qué. `Esc` (o el botón
  «Cancelar» en el teléfono) la cancela. Al final te dice en palabras sencillas qué ajustó.
- **Qué aprende.**
  - **Tu volumen** desde ese lugar y el ruido de la habitación. Con eso pone el umbral de voz unos 10 dB por debajo
    de tu voz normal: te oye sin que levantes la voz, y lo que suena bastante más bajo (otra persona lejos, la tele
    al fondo) no llega. También ajusta el «no» que la para mientras responde: un «no» normal desde tu lugar la
    para; uno dicho lejos, no. La PC y el teléfono tienen micrófonos distintos, así que cada uno guarda el suyo.
  - **Tu voz** (una «huella» de voz). Con «Solo mi voz» encendido, solo tu voz empieza una conversación: otras
    voces, la tele y los ruidos se ignoran sin decir nada (en los datos técnicos, `D`, se ve «otra voz: ignorada»).
    Se enciende sola al terminar bien la calibración.
- **Lo que «Solo mi voz» no hace.**
  - Un «no» es demasiado corto para reconocer una voz: mientras responde, el «no» sigue funcionando por cercanía,
    lo diga quien lo diga. Lo mismo con frases de menos de un segundo («sí», «gracias»): pasan siempre, porque es
    peor ignorarte a ti que dejar pasar a otro.
  - Si el teléfono no tiene tu voz calibrada (la calibraste solo en la PC), en el teléfono oye a todos.
  - No es una cerradura: una voz muy parecida a la tuya (un familiar) puede pasar. Para que otra persona le hable,
    apaga «Solo mi voz» en el panel.
- **El umbral a mano.** Si mueves «Umbral de voz» (o «Fuerza del «no»») en el panel después de calibrar, manda lo
  último que hiciste: se usa tu valor y la calibración queda guardada pero sin usar hasta que vuelvas a calibrar.
  El panel dice qué está calibrado en la PC y en el teléfono y qué se está usando.
- **Ganancia automática.** Una vez calibrado, el navegador deja de subir solo el volumen del micrófono (si no, a los
  pocos segundos una voz lejana sonaría tan fuerte como la tuya). El iPhone puede no hacer caso; aun así la
  calibración vale, porque se midió igual.
- **Privacidad.** La grabación de las frases no se guarda nunca ni se escribe en el registro: solo la huella de voz
  (unos números), el modelo con que se hizo, la fecha y los volúmenes medidos, en la carpeta `.voice/` (fuera del
  repositorio). «Borrar mi voz» en el panel lo borra todo y apaga «Solo mi voz».
- **Ajustes** (en `config.json`, sección `audio`): `only_my_voice` («Solo mi voz»), `calibration_phrases` (de 3 a
  5; 5), `voice_similarity` (0,35: lo parecida que tiene que ser la voz; sube un poco con frases largas),
  `voice_min_speech_s` (1 s: con menos voz no juzga), `voice_dir` (`.voice`) y `auto_gain` (`"auto"`: apagada una
  vez calibrado; `true` o `false` para forzarla).
- **Necesita** el modelo de voz (28 MB, en `models/speaker/`), que instala `scripts\setup_speech.py` (o solo él:
  `--speaker`). Sin él, la calibración ajusta el volumen pero no aprende tu voz. Se carga solo si «Solo mi voz»
  está encendido y hay una voz aprendida, así que no hace más lento el arranque.
- **Qué tan bien funciona.** Medido con las voces sintéticas de la app haciendo de personas distintas: con un
  segundo de voz o más, a la dueña la rechazó menos de 1 de cada 200 veces, y a otra voz la dejó pasar 1 de cada
  10 (1 de cada 25 entre voces muy distintas). No son personas reales: con tu voz de verdad puede ir mejor o peor,
  y si alguna vez te ignora, vuelve a calibrar o baja `voice_similarity`.

## Personajes

- **Jota** (por defecto): una esfera hecha de puntos de luz de muchos tamaños que gira despacio, como un globo,
  ni hombre ni mujer. Es con quien hablas siempre al abrir jotahcron. Mientras te escucha brilla un poco más,
  cuando piensa gira más rápido y cuando habla sus puntos laten con su voz. Su voz es neutra: la masculina de
  España (Sharvard) 5,5 semitonos más aguda, a medio camino entre una voz de hombre y una de mujer; se ajusta en el
  panel con «Tono». Con `"avatar": "orb-plasma"` se ve en cambio como una estrella de plasma azul.
- **Otros personajes:** jotahcron solo trae a Jota. Puedes añadir los tuyos en `config.json`, en
  `personas.list`: copia la entrada de Jota de `config.default.json` y cámbiale `id`, `name`, `gender` y `aliases`
  (con `"voice": "auto:f"` o `"auto:m"` y `"avatar": "auto"`). Después se ajustan en el panel (→ Personajes).

Ninguno tiene personalidad propia: todos contestan igual, en español natural y directo, con la respuesta
concreta primero y en dos frases como mucho (`personas.max_sentences`; si el modelo sigue, se corta ahí). Solo cambian
su nombre, su voz y su aspecto. Así las instrucciones que recibe el modelo son cortas (unos 90 tokens en vez de
450-650) y empieza a contestar antes: en una prueba por texto con `gemma3:1b`, el primer trozo de respuesta llegó a
los 0,26-0,38 s y el turno entero duró 0,5-1,4 s (antes, 1,2-1,6 s y 4,8 s). La fecha y la hora solo se le dicen
cuando preguntas por ellas («¿qué hora es?», «¿qué día es hoy?»).

**Cambiar de personaje.** Si creaste otros personajes, pídeselo al que está activo: «quiero / quisiera / necesito
/ déjame / puedo hablar con Ana», «pásame a Ana», «ponme con Ana», «llama a Ana», «trae a Ana», «que venga Ana»,
«cambia a Ana», «mejor con Ana», en inglés «let me talk to Ana» y «switch to Ana», el nombre solo o con un saludo
(«Ana», «hola Ana»), o empezando por su nombre («Ana, ¿qué hora es?»). «Pásame con Jota» vuelve a Jota. No cambia si
solo lo mencionas («ayer hablé con Ana», «¿qué piensas de Ana?») ni si dices «no quiero hablar con Ana».

El cambio es inmediato, sin despedida. Si la frase traía una pregunta («Ana, ¿qué hora es?»), la contesta el
personaje nuevo; si no, dice solo «Hola, soy Ana. ¿En qué te ayudo?», sin pasar por el modelo. Cada personaje lleva
su propio hilo de la conversación de hoy. Al cerrar jotahcron y volver a abrirlo, vuelve Jota.

**Editarlos** (panel → Personajes). Una tarjeta por personaje con su retrato, nombre, «Otras formas de su nombre»
(lo que el reconocimiento de voz puede escribir al oírlo, por ejemplo «yota» para Jota: si no te entiende cuando
lo pides, añade ahí lo que escribe), voz (la lista muestra las de su género; a Jota, todas) con el botón «Probar
voz», «Tono», «Velocidad», avatar y color, más el botón «Activar» para cambiar sin hablar. Los cambios se guardan
solos.

**Voces.** Vienen con las voces de siempre (Piper), que son las que responden más rápido: Jota usa Sharvard
(España) 5,5 semitonos más aguda; un personaje nuevo usa «Automática», Claude (México) o Sharvard según su género.
En la tarjeta se puede elegir, si está instalada, una voz Supertonic 2: más natural pero algo más lenta en responder
(ver «Cambiar modelo, voz o avatar»).

**Probar voz.** Dice una frase corta («Hola, soy Jota. Así suena mi voz cuando hablamos.») con la voz, el tono y la
velocidad que tiene la tarjeta en ese momento, aunque aún no se hayan guardado. Suena en el panel, no en el
holograma, y no queda en la conversación; si el micrófono la oye, no la toma por algo que dijiste tú.

**Velocidad.** Lo rápido que habla el personaje, del 70 % al 130 % del ritmo de su voz. Se multiplica por la
«Velocidad» de Ajustes → Voz, que vale para todos: con 110 % ahí y 90 % en un personaje, ese personaje habla al
99 %. Viene al 100 %.

**Tono.** Sube o baja la voz del personaje en semitonos (de −6 a +6, en pasos de 0,5) sin cambiar su velocidad. Se
aplica a todo lo que dice con las voces locales (respuestas, saludos y «Decir»); la voz en línea (MP3) se queda sin
cambiar.

**Retratos.** El aspecto de un personaje que crees puede salir de una foto: la primera imagen (`.jpg`, `.jpeg`,
`.png` o `.webp`, por orden alfabético) de su carpeta `characters/<id>/` (la carpeta no se guarda en git). Usa solo
fotos tuyas o con permiso, nunca de personas famosas ni de personajes de cine. El holograma recorta a la persona sobre negro puro y la anima: parpadea,
mueve la mirada, abre la boca al hablar, gira un poco la cabeza, respira y pone expresiones suaves. La ropa y el
pelo oscuros se ven como una superficie tenue de luz. La primera vez que se muestra una foto, el navegador la
analiza (cara, pelo, ropa y fondo) y guarda el resultado: en este equipo tardó 3,6 s la primera foto tras abrir el
navegador (1,6 s de ellos en cargar el análisis) y 1,6-1,8 s cada una de las siguientes. Después usa lo guardado,
hasta que cambias la imagen. Si en una foto no se encuentra la cara, el personaje usa su avatar `.vrm` o, si no
tiene, su busto de líneas de luz, y aparece un aviso.

Para cambiar el aspecto de un personaje, sustituye la imagen de su carpeta (o pon otra que vaya primera por orden
alfabético) y recarga la ventana del holograma con `F5`. Funciona mejor con:

- un busto de frente, con la cara bien visible y sin nada delante (pelo, manos, gafas oscuras);
- al menos 800 píxeles de alto;
- fondo oscuro, que es lo que mejor se separa de la persona.

**Avatares.** Jota es la «Esfera de luz», que dibuja el holograma. Los demás, con «Automático», usan su retrato; si
no lo tienen, `web/avatars/<id>.vrm` y, si tampoco, un busto procedural de líneas de luz femenino o masculino. Un
avatar elegido en su tarjeta manda sobre todo eso. Si en Pantalla → Avatar eliges un archivo, lo usan los
personajes que estén en «Automático». El color de cada personaje sustituye al de la pantalla mientras está activo;
«Igual que la pantalla» lo deja como esté.

**Personalidad, sentimientos y «el juicio» (apagados).** Antes cada personaje tenía un papel (mejora continua,
trazabilidad, rentabilidad), un carácter, sentimientos hacia ti y despedidas, y varios podían debatir en pantalla a la vez. Sigue estando, apagado: `"personas": {"personality": true}` en `config.json` vuelve a dar a cada tarjeta
su rol, quién es, su temperamento y su sensibilidad (vacíos, para escribirlos), y `"personas": {"trio": true,
"start_mode": "trio"}` vuelve a mostrar a varios juntos con su debate. Las dos cosas hacen que conteste más tarde.

## Cambiar la voz y el idioma

Se lo pides hablando y cambia al instante, sin pasar por el modelo:

- **Voz:** «habla como mujer», «háblame como una chica», «pon voz femenina», «habla como hombre», «usa una voz de
  hombre». «Vuelve a tu voz normal» devuelve la de siempre.
- **Idioma:** «habla en inglés» (o «speak English»), «habla en portugués» (o «fala português»), «habla en español».
  Por defecto habla en español. Se puede pedir junto: «habla en inglés y como mujer».

Las voces son locales: en inglés, Amy (mujer) y Ryan (hombre); en portugués de Brasil, Dii (mujer) y Faber (hombre);
`setup.ps1` las instala (unos 270 MB). No cambia lo rápido que contesta: las instrucciones del modelo no cambian, solo
se le pide el idioma en cada mensaje. La primera frase con una voz nueva tarda unos segundos más mientras se carga.
Al cerrar jotahcron vuelve a la voz y el idioma de siempre.

## Interrumpir

Mientras un personaje piensa o habla, **solo un «no» lo para**: un «no» claro y corto («no» o «no, no») dicho cerca
del micrófono. Lo demás que se oiga en ese momento ni lo interrumpe, ni se contesta, ni se guarda: otra voz en la
habitación, la tele, un ruido o su propia voz saliendo por los altavoces.

- `Esc` en el holograma, `Espacio` (mantener para hablar) e «Interrumpir» en el panel lo paran siempre. Escribirle
  en el panel también.
- El «no» tiene que sonar bastante más fuerte que lo normal (panel → Ajustes → Audio → «Fuerza del «no»», 2,5 veces
  por defecto) y ser corto: un «no» largo o una frase entera no lo paran. Si no te hace caso, acércate o baja ese
  ajuste; si se para con ruidos, súbelo.
- Si el personaje dice «no» justo cuando lo dices tú, puede tomar el tuyo por su propio eco y seguir: repítelo.
- Lo que digas mientras responde y no sea «no» se pierde: espera a que termine para seguir.
- En el teléfono no hay teclas: allí solo lo para el «no».
- Con «Pararla con un «no»» apagado (panel → Ajustes → Audio), nada de lo que se dice la para; con «Micrófono
  cerrado mientras habla», el micrófono ni siquiera escucha mientras habla.

## Cámara

Los personajes pueden mirar por la cámara cuando les preguntas algo que necesita ojos («¿qué ves?», «¿cómo me
veo?», «¿qué tengo en la mano?», «mira esto»). Viene apagada.

- **Encenderla y apagarla:** la tecla `C` en el holograma, o panel → Ajustes → Cámara → «Ver por la cámara»: son el
  mismo ajuste y se guarda, así que apagada con `C` sigue apagada la próxima vez. La ventana del holograma abre la
  cámara y, mientras está abierta, muestra fijo arriba a la derecha un pequeño icono de cámara con un punto verde.
  También se cierra si la ventana queda oculta. `start.cmd` da permiso de cámara a su ventana de Chrome; si Chrome
  lo pide igualmente, acéptalo.
- **Qué se envía y adónde:** nada mientras no preguntes. Cuando la pregunta lo necesita, el servidor le pide a la
  ventana del holograma una sola foto (JPEG de 512 píxeles por el lado largo como máximo; se cambia en «Tamaño de
  la foto»), que va por la conexión local al servidor y de ahí solo al modelo de Ollama de este equipo que sabe ver
  (el de conversación, `gemma4:e2b-it-q4_K_M`, si puede; nunca uno en la nube). La foto no se guarda en disco ni en
  el historial, que solo anota tus palabras y «[miró por la cámara]».
- **Lo que tarda:** el personaje dice al instante una frase de espera («Déjame ver…», «Un segundo, te miro.») y la
  respuesta empieza unos segundos después. En una prueba en este equipo, con la cámara simulada de Chrome, la
  frase de espera sonó a los 0,08 s, la foto llegó al servidor 0,3 s después y la respuesta empezó a sonar a los
  5,8 s. La imagen le cuesta al modelo unos 3 s más que una pregunta normal.
- Con la opción apagada o la cámara cerrada, a «¿qué ves?» contesta que ahora no puede ver, sin inventar nada.

## Dibujos

Mientras habla, el personaje a veces se convierte unos segundos en un dibujo sencillo de lo que está nombrando, como
un personaje de dibujos animados que cambia de forma, y luego vuelve y sigue hablando. Si cuenta que a Isaac Newton
le cayó una manzana en la cabeza, justo cuando dice «manzana» aparece una manzana unos 4 segundos. Viene encendido.

- **Cómo se ve:** Jota (la esfera de puntos) es el dibujo: sus puntos vuelan desde la esfera, toman los colores del
  dibujo y forman la figura, que sigue latiendo con la voz; después vuelven a la esfera y se ponen blancos otra vez.
  Un retrato se desvanece mientras una nube de puntos de colores sale de él y forma el
  dibujo, que queda grande, nítido y brillante donde estaba la cara; luego todo vuelve. Alrededor, negro total.
  Funciona en todos los modos de pantalla (también Pepper, pirámide y abanico, con la calibración) y en el teléfono.
- **De dónde salen:** de los emoji a color que ya trae el sistema (Windows, el iPhone): unos 800 dibujos de cosas
  (animales, plantas, comida, lugares, vehículos, el tiempo y el cielo, objetos, herramientas, instrumentos,
  deporte), con un diccionario en español que entiende plurales («las vacas»), nombres de varias palabras («oso
  polar», «pelota de fútbol») y palabras de aquí (palta, frutilla, choclo, durazno, ananá, auto, celular,
  computadora, colectivo, heladera). No usa caras, personas, gestos, corazones, símbolos ni banderas. Todo es local
  e instantáneo: no genera imágenes ni le pregunta nada al modelo.
- **Cuándo dibuja:** no siempre, solo para dar una idea. Como mucho un dibujo por respuesta, uno cada 10 segundos,
  nunca el mismo dos veces seguidas y ninguno en respuestas muy cortas. Solo cuando la palabra se usa como cosa
  («una manzana», «el tractor», «de soja»), y nunca con palabras que casi siempre son otra cosa («sobre», «bajo»,
  «como», «sal», «llama», «vela», «tiempo»…). Si en tu pregunta nombraste algo que se puede dibujar, dibuja eso.
- **Pedirle uno:** «muéstrame un tractor», «dibuja una casa», «quiero ver una vaca», «mostrame», «dibujame»,
  «¿cómo es un ornitorrinco?». Lo dibuja apenas termina de entenderte y lo deja un poco más (6 segundos); el
  personaje dice que te lo muestra y agrega un dato de eso («Te muestro un gato. Los gatos son animales muy
  curiosos.»). No describe el dibujo, porque no lo ve: el dibujo lo elige la página por la palabra, siempre el
  mismo para cada cosa. Si le pides detalles («un gato sentado con ojos verdes»), dibuja el gato de siempre y dice
  solo «un gato». Antes inventaba cómo se veía (en 22 de 24 pedidos de prueba; ahora en ninguno).
- **Tus propias imágenes:** pon un `.png`, `.jpg`, `.webp` o `.svg` en `kb/imagenes/` con el nombre de la palabra:
  `soja.png`, `lote norte.jpg` (también vale `lote_norte.jpg`). Tu imagen gana sobre el emoji de la misma palabra y
  sirve para lo que no tiene emoji. Mejor con fondo transparente (o negro) y la cosa sola; se ven en unos 30
  segundos sin reiniciar. Se usan solo para dibujar: los personajes no las leen como documentos. Ver
  `kb/README.md`.
- **Apagarlo:** panel → Ajustes → Dibujos → «Dibujar lo que nombra». Los tiempos se cambian en `config.json`,
  sección `visuals`: `hold_s` (4, cuánto dura el dibujo), `request_hold_s` (6, cuando lo pides), `gap_s` (10, el
  mínimo entre dos), `form_s` (0,7, lo que tarda en formarse), `back_s` (0,8, lo que tarda en volver) y `min_words`
  (5, las palabras mínimas de una respuesta para dibujar).
- **Gráficas con números** (tu lote, el clima, el flete, el margen…): no son dibujos sino las escenas 3D del modo
  Agrotech (tecla M, «Modos: Agrotech»); en un turno con escena no se dibuja nada.

## Modos: Agrotech

Un modo es el tema en el que trabaja Jota. Hay dos: **Normal** (como siempre) y **Agrotech** (el
campo: tu lote, el clima, la logística y las finanzas, con escenas 3D). Más adelante se agregan otros.

- **Cambiar de modo:** pulsa `M` en el holograma. Aparece «Modo» con la lista: `M` o las flechas para moverte,
  `Enter` o el número (`1` Normal, `2` Agrotech) para elegir, `Esc` para salir sin cambiar nada. Se aplica al
  momento, se cierra y aparece «Modo Agrotech» o «Modo Normal». Para volver, `M` y `1`: nunca queda pegado en
  Agrotech. También se cambia en el panel → Opciones avanzadas → Modo. El teléfono no tiene selector: sigue a la PC.
  El micrófono, que antes estaba en `M`, ahora está en `E` («Escuchar»).
- **Por voz:** di solo «modo agrotech» o «modo normal» (también «modo agro», «pon el modo agrotech», «vuelve al
  modo normal», «sal del modo agrotech», «Jota, modo agrotech»). Contesta al instante «Modo Agrotech.» o «Modo
  normal.», sin pensar. Tiene que ser una frase corta, de seis palabras como mucho y solo con eso: «¿qué es el modo
  agrotech?» o «pon el modo agrotech y dime cuántos camiones necesito» no cambian nada. Se apaga con
  `vertical.voice_switch` en `config.json`. El cambio vale desde la pregunta siguiente: lo que está respondiendo no
  se corta y cada personaje recuerda lo que venían hablando. «Agrotech» no es una palabra del español y el
  reconocedor a veces escribe otra cosa («modo arte»); entonces no cambia nada. «Modo normal» lo entiende siempre, y
  la tecla `M` es la forma segura.
- **El lote: el Lote de prueba de LoTestigo.** El lote que trae el modo es el del proyecto LoTestigo: 86,7 hectáreas en Casilda, Santa Fe. No es un ejemplo inventado: jotahcron lo arma con los
  archivos de ese proyecto y cada dato se dice como lo que es.
  - **Real** (datos abiertos de la NASA y capas públicas que procesó LoTestigo): el contorno y la ubicación (33,08°
    S, 61,19° O, a 80 metros de altura); la siembra del 7 de septiembre, con 6 días de margen, detectada por el
    radar NISAR y verificada; el verdor (índice 0,34 el 31 de octubre, en subida desde 0,23, satélite HLS); la
    lluvia (76 milímetros en los 30 días al 14 de noviembre, 16 por ciento menos de lo normal, y cada mes desde
    mayo, satélite IMERG); el suelo (franco arcillo limoso, de SoilGrids, y 20,7 por ciento de humedad el 2 de
    noviembre, satélite SMAP); el uso del suelo (cultivo cada año de 2020 a 2025, según MODIS); la trazabilidad
    (un paso de siete: la siembra); y los chequeos territoriales (Casilda a 830 metros, todo el lote a menos de
    3000 metros, donde la ley restringe la aplicación aérea de productos de clase A y B; el bosque nativo
    protegido más cercano, a 1370 metros).
  - **Estimado** (así lo dicen): que el cultivo es maíz, y las fechas que vienen (floración el 12 de diciembre,
    cosecha el 10 de marzo).
  - **De ejemplo** (LoTestigo no tiene esos datos del lote): el rinde esperado y por eso las toneladas y los
    camiones, las zonas de vigor y la zona a revisar, el pronóstico y el riesgo de helada, las tareas, y toda la
    logística y las finanzas (fletes, precios, costos, seguro, crédito).
  - **Lo que no existe:** la rotación. MODIS ve que hubo cultivo cada año, no cuál; los personajes dicen «la
    rotación no está registrada» y no inventan una.
  - La lluvia y el verdor llegan hasta la fecha en que LoTestigo procesó el lote (mediados de noviembre): por eso
    los personajes dicen «al 14 de noviembre» y no «este mes».
- **Tus tres lotes:** además del de Casilda (maíz, datos reales de LoTestigo), el modo trae dos lotes de ejemplo:
  **Rosario** (La Rinconada, en Zavalla: 120 hectáreas de soja de primera) y **Tandil** (El Mirador, en Gardey: 150
  hectáreas de trigo, cerca de la cosecha). Cada uno tiene su campaña, clima, suelo, análisis y plan de fertilización,
  rotación de cuatro campañas, trazabilidad, logística y finanzas.
  - «Muéstrame mis lotes» o «¿qué lotes tengo?»: aparecen los tres dibujados y Jota los nombra y pregunta «¿Cuál?».
  - Nombrar un lote («el de Rosario», «Tandil», «la Rinconada») lo elige: la escena muestra ese lote y Jota contesta
    con sus datos. Si dices solo el nombre, te lo presenta y pregunta qué quieres saber.
  - «Dime todo sobre el lote de Rosario»: un resumen completo de ese lote (estado del cultivo, lluvia, suelo y
    fertilización, rotación, trazabilidad, rentabilidad y logística), sin el límite de dos frases.
  - Comparaciones («¿cuál de mis lotes es más rentable?») las contesta con los tres.
  - Fertilización: cuánto nitrógeno necesita el cultivo para el rinde esperado, cuánto aporta el suelo y el plan, y si
    falta, cuántos kilos de urea más; si el fósforo está bajo y qué parte repone el plan. La soja fija su nitrógeno.
  - Al nombrar otro lote, la primera respuesta tarda unos segundos más (el modelo lee los datos del lote nuevo).
  - Los lotes están en `vertical/agrotech/` (`lote.rosario.ejemplo.json`, `lote.tandil.ejemplo.json`) y se listan en
    `data.more` de `vertical.json`.
- **Qué sabe Jota:** en Agrotech conoce tu lote y contesta con sus números, no con generalidades. Los números no
  los inventa el modelo: los calcula jotahcron a partir del archivo del lote y se los da a Jota como frases listas
  para decir. El modo tiene tres temas (tracks): **A, Logística** (camiones, días de cosecha, flete al acopio y al
  puerto, silobolsas, el camino de tierra si llueve), **B, Finanzas** (margen, rinde de indiferencia, qué pasa si
  baja el precio o el rinde, vender o guardar, seguro, crédito, compra conjunta) y **C, General** (el cultivo, la
  lluvia, el suelo, la trazabilidad, la zona urbana, el bosque nativo, las fechas estimadas). Jota los ve todos.
  Pregúntale: «¿Dónde está mi lote?», «¿Cuándo sembré?», «¿Cuántos camiones necesito para sacar la cosecha?»,
  «¿Cuál es mi margen?», «¿Cómo viene el cultivo?».

  Si creas personajes, puedes darle a cada uno un track con `"persona": "<id>"` en ese track de
  `vertical/agrotech/vertical.json`: entonces ese personaje ve solo su track, al entrar lo dice («Hola, soy Ana.
  Logística: fletes, acopio y puerto.») y Jota te dice quién ve cada cosa. Con `"handoff": true` en la sección
  `vertical` de `config.json`, una pregunta clara del track de otro personaje la contesta directamente ese
  personaje. Lo que no está en los datos (por ejemplo, el fósforo del suelo) lo dice: «no tengo ese dato». Un valor
  de ejemplo se dice como tal («El pronóstico de ejemplo es de 38 milímetros»); si el modelo se saltea esas
  palabras, jotahcron agrega «Es un dato de ejemplo.» al final de la frase. Lo estimado también: «La floración está
  estimada para el 12 de diciembre», y si dice una fecha estimada sin aclararlo, jotahcron agrega «Es una fecha
  estimada.». Lo que no es del campo («¿Cuál es la capital de Italia?») lo contesta como siempre, en dos frases como
  mucho. La primera pregunta después de cambiar de modo puede tardar un par de segundos más; jotahcron lo prepara en
  segundo plano apenas cambias, así que casi nunca se nota.
- **Tus datos:** el lote que trae el modo (el de LoTestigo) está en `vertical/agrotech/lote.ejemplo.json`. Lo
  arma `tools/agro_lot_from_lotestigo.py` leyendo la carpeta de LoTestigo, sin internet y sin cambiar nada allí:
  `.venv\Scripts\python.exe tools\agro_lot_from_lotestigo.py --nasa ..\NASA` (la carpeta del proyecto; con `--ver`
  solo muestra lo que encontró). Vuelve a correrlo cuando LoTestigo procese el lote otra vez (nuevas lluvias, una
  cosecha detectada…). En el archivo, `"de_ejemplo"` lista las partes que todavía son de ejemplo; cuando cargues
  un dato tuyo (el rinde, tus fletes, tus costos), cámbialo y quita esa parte de la lista: desde ahí se dice como
  dato tuyo, sin «de ejemplo». Para usar otro lote, copia ese archivo a `kb/agrotech/lote.json`, cambia
  los valores (hectáreas, rinde esperado, fechas de la campaña, lluvias, fletes, precio, costos, seguro, crédito…),
  quita `"fuente"` (o pon la tuya) y deja en `"de_ejemplo"` solo lo que no completaste.
  Las cuentas (toneladas, camiones, margen, riesgos) se hacen solas. jotahcron solo lee
  ese archivo, nunca lo cambia, y lo vuelve a leer apenas lo guardas (en la pregunta siguiente). Solo lo usa si
  está completo y bien: si falta algo, o un valor no tiene sentido (un rinde de 95 toneladas, una probabilidad de
  140 por ciento, una fecha mal escrita), sigue con el lote que trae el modo y te dice qué está mal y dónde, en el panel, en la
  línea «Modo» de la tecla `D` y en la lista de la tecla `M`. Por ejemplo: «No uso tu archivo
  kb/agrotech/lote.json: «lote.hectareas» tiene que ser un número», o, si el archivo quedó mal escrito, la línea y
  el error probable: «…en la línea 186, cerca de «"camino_cortado_dias": 2,»: sobra una coma antes de «}»», «un
  número tiene coma decimal (va con punto: 86.7)», «no está guardado como UTF-8». Las fechas cuentan desde hoy:
  cada día cambian los días que faltan. No es un documento: los personajes no lo buscan como a los demás archivos
  de `kb/`, que siguen funcionando igual en todos los modos. Algunos detalles del archivo:
  - Si copiaste el ejemplo y dejaste `"ejemplo": true`, se usan tus números, pero los personajes dicen que son de
    ejemplo y el panel te avisa: cámbialo a `"ejemplo": false`.
  - Los montos pueden estar en pesos: pon `"moneda": "pesos"` y `"simbolo_moneda": "$"`. Los personajes dicen
    «pesos» y las escenas muestran «$». Las claves siguen llamándose `_us`.
  - Las escenas muestran los números como los escribiste: si tu lote tiene 152,35 hectáreas o el precio es 185,5,
    eso es lo que ves y lo que dice el personaje. Un nombre muy largo (del lote, del lugar, del puerto, de una
    tarea) se acorta en la escena con puntos suspensivos; el personaje lo dice completo.
  - `zona_baja` es el texto de la zona a revisar («la esquina norte», «el bajo del sur», «el sector noreste»): si
    nombra un lado (norte, sur, este, oeste o sus combinaciones), la zona de vigor bajo se dibuja de ese lado del
    lote; si no nombra ninguno, al norte.
  - El contorno puede tener cualquier forma, también en L. Antes de la siembra y después de la cosecha el lote se
    ve sin cultivo. Si el camino al acopio es todo asfaltado (`"km_de_tierra": 0`), la escena de caminos lo muestra
    asfaltado y dice que la lluvia no lo corta.
- **Quién es quién:** en Agrotech, cuando entra un personaje (o al prender el modo) aparece unos segundos su papel
  arriba: «Jota · Agrotech», o el track del personaje que tenga uno («Ana · Logística»). En la pirámide no se
  muestra: caería sobre la escena de la copia de arriba y solo se leería desde una cara.
- **Las escenas:** mientras hablan del campo, el holograma muestra una escena 3D animada de lo que se nombra: tu
  lote, el satélite, sanidad y monitoreo, clima y riesgo, la campaña, trazabilidad, la cosecha, el flete, el acopio,
  el puerto, los caminos, el margen, los precios, los seguros, el crédito y las compras conjuntas. Lo que tú dices
  muestra su escena enseguida, antes de que conteste, y se queda durante toda la respuesta: si preguntas «¿cuántos
  camiones necesito?», el flete sigue ahí aunque la respuesta nombre la cosecha o el puerto. Si tu frase no nombra
  ninguna escena, la muestra lo que dice el personaje, justo cuando nombra la palabra. Una escena a la vez: otra la
  reemplaza recién después de 3 segundos; cuando termina de hablar queda 4 segundos más y se va; ninguna dura más
  de 45 segundos. Si lo paras (un «no», `Esc`) la escena se va al momento. Lo que escribes en el panel también
  muestra escenas. Cuando llamas a un personaje («pásame con Ana»), su saludo no trae escena ni dibujo, aunque
  nombre su track entero: primero se ve al personaje, y la escena llega con tu pregunta.
- **Qué palabras las muestran:** están en `vertical/agrotech/vertical.json` (cómo elegirlas, en
  `vertical/README.md`). Tu lote es la escena general: aparece cuando no se nombra otra cosa («¿cómo está mi
  lote?»), y cede ante cualquier otra («¿cuál es el margen de mi lote?» muestra el margen). Las palabras de todos
  los días no muestran nada: «¿estás seguro?» no trae la escena de seguros; «¿cuánto sale el seguro?», sí. «La
  cosecha» con Jota es la campaña (cuándo y cuánto falta); con un personaje del track A, la cosecha con sus
  máquinas.
- **Los decimales se dicen con coma y los miles sin punto:** en Agrotech, «86.7» se dice y se escribe «86,7»
  («ochenta y seis coma siete»), aunque el modelo lo haya escrito con punto, también cuando la frase se corta justo
  en medio del número. Los miles van sin punto en lo que dicen y en los subtítulos («12355 dólares»), porque una de
  las voces lee «12.355» como un decimal; en las escenas se ven con punto («12.355 US$»).
- **Cómo se ven las escenas:** una isla pequeña, como una maqueta, que flota sobre negro puro (sin cielo ni suelo
  alrededor, así se ve bien en el Pepper ghost): tu lote con su forma real, el cultivo en la etapa de la campaña,
  la cortina de árboles, el patio con silos y galpón, y encima los datos dibujados con luz (contornos, barras,
  anillos, recorridos) y como mucho cuatro cifras grandes que cuentan hasta su valor («86,7 ha», «824 t»). La
  isla gira despacio de un lado a otro para que se note la profundidad y todo se mueve (el cultivo se mece, los
  camiones andan, la lluvia cae). Mientras hay escena, el personaje se corre a un costado, más chico, y sigue
  hablando y moviéndose; cuando la escena se va, vuelve a su lugar. La escena queda arriba de los subtítulos, sin
  taparse con ellos. En la pirámide y el abanico la escena va arriba y el personaje abajo; en un teléfono
  vertical, igual. Con tres personajes a la vez no se muestran escenas. Cada
  escena dice abajo a la izquierda de dónde sale lo que dibuja: «datos abiertos de la NASA» en las que muestran el
  lote real (tu lote, el satélite, el clima, la campaña, la trazabilidad) y «datos de ejemplo» en las que dibujan
  valores de ejemplo (sanidad por zonas, y todas las de logística y finanzas). Dentro de una escena real, la cifra
  que es de ejemplo lo dice en su cartel («38 mm · próximos 7 días · ejemplo», «824 t · maíz · 9,5 t/ha ·
  ejemplo») y la fecha estimada también («16 días · hasta floración · estimada»). La lluvia dice hasta qué día
  llega («30 días al 14 nov») y la humedad del suelo, quién la midió («SMAP»).
- **Escenas y dibujos:** en una respuesta con escena no hay dibujo (y un dibujo que estaba se va); en una sin escena
  los dibujos funcionan como siempre: «muéstrame una vaca» dibuja una vaca también en Agrotech.
- **En el panel:** Opciones avanzadas → Modo: «Normal» o «Agrotech» (la misma elección que `M`), el interruptor
  «Escenas 3D» (apagado, el modo sigue pero no muestra escenas) y una línea que dice qué datos usa: «Lote de
  prueba de LoTestigo. El lote, la siembra, el verdor, la lluvia, el suelo y la trazabilidad son reales (datos
  abiertos de la NASA); el rinde, las tareas, las zonas de vigor, el pronóstico, la logística y las finanzas son
  valores de ejemplo.», o «Tus datos (kb/agrotech/lote.json)» si pusiste tu propio archivo, y si algo anda mal,
  qué. Con `D`, la línea «Modo» dice el modo,
  los datos y la escena que se ve. Los tiempos se cambian en `config.json`, sección `vertical`: `scene_min_s` (3),
  `scene_linger_s` (4) y `scene_max_s` (45).

## Mirar desde otros dispositivos

Con `Q` el holograma muestra un código QR. Cualquier teléfono (iPhone o Android) conectado al mismo WiFi que la PC lo
escanea con la cámara y ve y oye lo mismo que la PC: el holograma, los subtítulos, los dibujos, las escenas y la voz.
Pueden mirar varios a la vez, y el cuadro del QR dice cuántos. Los que miran no tienen micrófono, ni teclas, ni panel:
no pueden hablarle ni cambiar nada. La PC sigue escuchando y hablando como siempre (a diferencia de `T`, que pasa la
conversación al teléfono).

- En el teléfono hay que tocar la pantalla una vez para que suene: los navegadores no dejan sonar una página sola.
- No se manda video: cada teléfono dibuja el holograma por su cuenta y la PC le manda solo la voz y lo que pasa, así que
  va liviano.
- La primera vez Windows pide permiso para una regla del firewall («jotahcron - espectadores»): deja entrar solo desde
  tu red local y solo al puerto 8768.
- El QR lleva una clave nueva cada vez que arrancas jotahcron: sin ella no se entra. Para cortar a todos, cierra jotahcron.
- Si la PC no está conectada a ningún WiFi, el cuadro lo dice. Sin WiFi en común, usa `T`.

## Modo de escucha

Panel → Ajustes → Audio → «Solo responde si la nombras». Con esa opción, la compañía está dormida (el holograma
se oscurece) y descarta lo que oye sin un nombre de personaje: no lo guarda, no lo muestra en el panel y no lo
contesta. Una frase con el nombre («Jota, ¿me escuchas?») la despierta y recibe respuesta; si nombras a otro personaje,
además cambia a él. Después sigue atenta «Segundos de atención» (45 por defecto) tras cada respuesta y
vuelve a dormirse. Lo que escribes en el panel siempre recibe respuesta.

## Memoria

Viene **apagada**: los personajes no guardan nada sobre ti. Cada uno recuerda solo la conversación desde que
abriste jotahcron (sus últimos 6 mensajes, en la memoria del equipo, nunca en disco), y al cerrarlo se olvida todo. No
aprende tu nombre ni tus gustos, no hay «olvida esto» y no trabaja en segundo plano, así que contesta antes. El
módulo de memoria ni siquiera se carga. En el panel, «Historial» lo dice.

**Tus documentos (`kb/`).** En lugar de recuerdos, puedes poner documentos tuyos en la carpeta `kb/` (`.txt`, `.md`,
`.pdf`, `.docx`, `.doc`, `.xlsx`, `.xls` o `.csv`, también en subcarpetas) y los personajes los consultan para
responderte. Solo los leen: nunca escriben ni cambian nada ahí, nada sale de este equipo y nada de esa carpeta se
sube a git. jotahcron nota los archivos nuevos, cambiados o borrados en la siguiente pregunta, sin reiniciar; con la
carpeta vacía no busca nada y responde igual de rápido. Los detalles (formatos, tiempos, privacidad y ajustes) están
en [`kb/README.md`](kb/README.md).

**Encenderla otra vez.** Pon `"memory": {"enabled": true}` en `config.json` y reinicia jotahcron. Entonces vuelve a
funcionar como antes:

- Dile tu nombre («me llamo Ana», «soy Ana»): desde entonces guarda la conversación y los recuerdos a tu nombre.
  Cada vez que arranca empieza con el perfil «Invitado» hasta que le dices quién eres.
- Tras 12 segundos de silencio, el modelo relee lo hablado y anota datos duraderos sobre ti (nombre, gustos,
  familia, trabajo, salud, planes, ideas, rutinas). Se guardan en `kb/people/<persona>/memories.md`, un archivo de
  texto que puedes abrir y corregir a mano. Las conversaciones quedan en `kb/people/<persona>/turns/`. Los detalles
  están en [`kb/README.md`](kb/README.md).
- El personaje con el que hablabas sigue activo la próxima vez que abras jotahcron.

Para olvidar basta con pedirlo. La frase con la que lo pides nunca se guarda.

| Lo que dices | Lo que se borra |
|---|---|
| «olvida eso», «bórralo», «no guardes eso», «olvida lo que te acabo de decir» | lo último que dijiste, su respuesta y lo que aprendió de ello |
| «olvida que tengo una gata», «olvida lo de mi viaje», «borra lo que sabes sobre mi trabajo» | los recuerdos y todas las frases de las conversaciones (tuyas y suyas) que tratan de ese tema |
| «olvida todo», «olvídame», «borra todo lo que sabes de mí» | pregunta primero; si dices que sí antes de 2 minutos, borra todos tus recuerdos y conversaciones |

También entiende «elimina…», «no recuerdes…», «deja de recordar…» y en inglés «forget…», «delete…». Borrar
significa quitar las líneas de `memories.md`, de `turns/*.jsonl` y sus vectores en `kb/.cache/`; no hay papelera.
En `forget.log` solo queda la fecha, el tipo de olvido y cuántas cosas se borraron.

**Limpiar por rango, desde el panel.** En «Historial» se ve todo lo que recuerda cada personaje (los recuerdos,
con quién los aprendió y la conversación con cada uno) y se puede limpiar la última hora, el último día, la última
semana, el último mes o todo, de un personaje o de todos:

- **Un personaje:** se borran sus conversaciones de ese rango y los recuerdos que solo salieron de ellas. Los otros
  personajes no pierden nada.
- **Todos:** se borra todo lo dicho en ese rango, con cualquier personaje, y lo que se aprendió en él.
- **Todos y todo («olvidar todo y empezar de cero»):** se borra la persona entera, su carpeta y sus vectores; si
  era la persona activa, jotahcron vuelve al invitado.

Antes de borrar se puede ver cuánto se irá exactamente, sin tocar nada. Es irreversible y se borra igual que con
«olvida eso»: de los archivos, de los vectores y de lo que jotahcron y el modelo tenían en memoria. Los detalles
están en [`kb/README.md`](kb/README.md#limpiar-el-historial-desde-el-panel).

## El panel

Se abre con la tecla `S` en el holograma, como una columna de unos 420 píxeles a la derecha, y el holograma sigue
detrás; en una ventana de menos de 640 píxeles lo ocupa todo salvo una franja a la izquierda. Lo cierran `S`, `Esc`,
la `×` o un clic fuera de él. Mientras está abierto, las señales del micrófono y de la cámara se apartan a su
izquierda, sobre el holograma. También funciona como página aparte, en `http://127.0.0.1:8765/panel`. Los cambios
se aplican al momento.

Arriba se ve el personaje activo (retrato y nombre), qué está haciendo («En reposo», «Escuchando», «Pensando»,
«Hablando», o que se perdió la conexión) e «Interrumpir», que se resalta mientras hay algo que cortar. Debajo hay
cuatro pestañas, que también se recorren con las flechas, `Inicio` y `Fin`; al volver se abre la última que usaste:

- **Personajes**: una tarjeta por personaje (ver «Personajes»). Siempre se ve su retrato, su nombre y «Activar»;
  la flecha abre o cierra el resto de sus ajustes. En el panel lateral empieza abierta la del personaje activo; en
  una pantalla ancha, todas.
- **Conversación**: la conversación en vivo con quien esté activo, con el tiempo que tardó en empezar a hablar, y la
  caja para escribirle. Al abrir el panel muestra lo hablado desde que se abrió jotahcron.
- **Historial**: con la memoria apagada (lo normal) solo dice que lo está; encendida, todo lo que recuerda cada
  personaje (ver abajo).
- **Opciones avanzadas**: los indicadores LLM, STT y TTS (en verde si están listos; al pulsarlos explican qué falla),
  «Decir» (que diga un texto tal cual, sin pensar), las personas y la memoria (con la memoria encendida: con quién
  habla, crear y borrar personas, «Olvidar un tema» y «Consolidar ahora»), y los ajustes de modelo, voz, audio (con
  el modo de escucha y la fuerza del «no»), cámara, modo (ver «Modos: Agrotech») y pantalla, que se guardan solos en `config.json`. Lo que otras
  partes de esta guía llaman «Ajustes» está aquí. En «Cámara» se ve qué modelo mira y si el holograma tiene la cámara
  abierta.

Lo que escribes en una casilla del panel nunca activa una tecla del holograma, y con un diálogo abierto tampoco
(`Esc` cierra primero el diálogo). Fuera de eso, `E`, `M`, `C`, `S`, `K`, `D` y `?` siguen funcionando.

**Historial** (con la memoria encendida). Si hay más de una persona, arriba se elige de quién (empieza por la que
está hablando). Los botones de cada personaje y «Todos» eligen de quién se ve:

- «Lo que sabe de ti»: los recuerdos por categoría. Son los mismos para todos; cada uno dice con quién se aprendió
  («con Jota»). Se pueden editar (`Enter` guarda, `Esc` cancela), borrar (dos clics) o añadir.
- «Conversaciones»: su hilo por días, lo más reciente arriba, con «Cargar más» para lo anterior. «Todos» junta los
  hilos.

**Limpiar historial.** El botón abre un diálogo para elegir quién olvida y desde cuándo, y antes de borrar dice
exactamente cuánto se va (por ejemplo «Se borrarán 12 mensajes y 3 recuerdos de Jota.»):

- «Solo Jota» (el personaje elegido): olvida sus conversaciones de ese periodo y los recuerdos que se aprendieron
  solo en ellas. Los otros personajes, sus hilos y lo que se aprendió con ellos siguen igual.
- «Todos los personajes»: se borran todas las conversaciones del periodo y los recuerdos creados en él o aprendidos
  solo en ellas.
- El periodo: «Última hora», «Último día», «Última semana», «Último mes» o «Todo».

«Todos los personajes» con «Todo» es **olvidar todo y empezar de cero**: se borra la carpeta entera de esa persona,
y si era la que estaba hablando la conversación sigue con el invitado. No se puede deshacer, así que el aviso sale en
rojo y hay que escribir su nombre (u OLVIDAR, para el invitado) antes de confirmar. Lo borrado desaparece como con
«olvida esto»: no hay papelera. Al terminar, el panel se actualiza y lo confirma con un aviso.

## Modos de pantalla y calibración

En el panel, «Tipo de proyección»: imagen única (pantalla, pared, gasa, film), Pepper (imagen reflejada en un
cristal a 45°), pirámide (cuatro vistas) o ventilador LED (recorte circular). El fondo es negro puro, que en
estos montajes es «transparente». Qué comprar y cómo conectarlo está en [`docs/HARDWARE.md`](docs/HARDWARE.md).

«Aspecto» elige cómo se ven los personajes:

- **Real** (el predeterminado): personas reales sobre negro total. Los colores y el detalle de la
  foto, sin líneas de escaneo, parpadeo, interferencias, haz, aro ni partículas. Todo lo que no es el personaje es
  negro exacto, en cualquier tipo de proyección. Jota es solo sus puntos de luz.
  - **Brillo** (hasta 3×): sube la luz sin quemar: las caras y la ropa blanca se suavizan arriba en vez de volverse
    una mancha blanca.
  - **Sombras**: aclara la ropa y el pelo oscuros, solo dentro del personaje, para que se vean como tela y pelo.
  - **Borde de luz**: un borde blanco fino que separa al personaje del negro.
- **Holograma**: el aspecto de holograma de antes, con su color, líneas de escaneo, parpadeo, interferencias, haz y
  partículas (esos controles solo aparecen con este aspecto).

Consejo para Pepper y hologramas: lo negro es transparente, así que lo oscuro del personaje también desaparece. En
una habitación con luz sube «Brillo» (1.3–1.8) y «Sombras» (0.6–0.8). Las fotos actuales de los personajes ya traen
efectos de holograma pintados (destellos, rayas, el aro): con una foto limpia de la persona se verá del todo real.

Para ajustar la imagen a la superficie pulsa `K` en el holograma (o «Calibrar proyección» en el panel): aparece
una cuadrícula verde con cuatro esquinas. Arrastra las esquinas, o usa `1`-`4` para elegir una y las flechas
para moverla (`Shift` mueve más). `M` y `V` reflejan, `T` rota 90°, `+` y `-` cambian la escala, `R` restablece,
`Enter`, `Esc` o `K` terminan. Se guarda solo. Mientras calibras esas teclas son de la calibración (`M` no abre los
modos), y si la empiezas desde el panel, el panel se cierra para dejar ver la cuadrícula.

## Cambiar modelo, voz o avatar

**Modelo** (panel → Modelo). Con «Automático», el perfil elige: «Calidad» usa el modelo local más grande de
hasta 6 GB y «Rápido» el más pequeño. Medido en este equipo, con una frase de 7 segundos dicha por voz:

| Modelo | Empieza a hablar (mediana) | Cómo responde |
|---|---|---|
| `gemma4:e2b-it-q4_K_M` (Calidad, por defecto) | 2,4 s | 2-3 frases, usa bien los recuerdos, dice «no lo sé» |
| `gemma3:1b` (Rápido) | 2,2 s | 4-6 frases, inventa datos (le puso otro nombre a la gata) |
| `gemma3:4b` (elegido a mano) | 3,3 s, y 6 s o más en el turno en que te presentas | buen español, 4-6 frases |

Si instalas otro modelo de menos de 6 GB, «Automático» puede pasar a usarlo; para fijar uno, elígelo en la lista.

**Voz** (panel → Personajes, en la tarjeta de cada uno). «Automática (femenina)» usa Claude (México) y
«Automática (masculina)» usa Sharvard masculina (España); `setup.ps1` instala las dos. También vienen Sharvard
femenina y las Supertonic (más naturales, más lentas). Para ver o instalar otras:
`.venv\Scripts\python.exe scripts\setup_speech.py --list` y `... setup_speech.py --voice es_AR-daniela-high`.

**Supertonic 2 (opcional).** Diez voces con acento latino, cinco de mujer y cinco de hombre: más naturales pero algo
más lentas en responder. Se instalan juntas, en una descarga de 85 MB, con
`.venv\Scripts\python.exe scripts\setup_speech.py --voice supertonic-2-es-f3`, y se eligen en la tarjeta del
personaje, donde salen después de las de siempre. Las que mejor resultaron: F3 (femenina), M4 y M2 (masculinas; M2
ya es grave de por sí, así que con ella conviene poner el «Tono» en «Natural»).

Cómo se compararon (22 de noviembre de 2026): las mismas 12 frases, dichas por 31
voces (51 combinaciones con sus ajustes), y medidas sin oírlas: naturalidad con un predictor automático (UTMOS, de 1
a 5), palabras que el reconocimiento de voz no entiende al oírlas, tono, ritmo y si dicen «c» y «z» como «s» (acento
latino). Kokoro, otro modelo, sonaba natural pero tarda 5 veces más que estas en este equipo, demasiado para la
primera frase.

| Voz | Naturalidad | Palabras mal entendidas | Tono medio | Sílabas por segundo | Acento |
|---|---|---|---|---|---|
| Claude (México) | 3,61 | 0,7 % | 188 Hz | 5,6 | latino |
| Supertonic 2 F3 al 95 % | 3,98 | 0,7 % | 172 Hz | 4,4 | latino |
| Sharvard (España) | 3,21 | 1,4 % | 119 Hz | 6,0 | de España |
| Supertonic 2 M4 al 92 % | 4,07 | 3,5 % | 121 Hz | 4,3 | latino |
| Sharvard, 3 semitonos más grave | 2,71 | no medido | unos 100 Hz | 6,0 | de España |
| Supertonic 2 M2 al 90 % | 3,81 | 0,0 % | 89 Hz | 4,5 | latino |

Con Supertonic 2 y el equipo en reposo, la primera frase empieza a sonar 0,1-0,2 s más tarde que con Claude y
Sharvard; mientras el modelo de lenguaje sigue escribiendo, 0,2-0,35 s más tarde (mediana de 6 frases cortas, 2-3
veces cada una). Al oído suenan casi igual, así que siguen viniendo Claude y Sharvard.

**Avatar** (panel → Personajes, o Pantalla → Avatar para los que estén en «Automático»). Jota es la esfera de luz; para
otro personaje, por defecto es el retrato de `characters/<id>/` (ver «Retratos»). También puedes copiar un archivo `.vrm` a `web/avatars/` y elegirlo, o
arrastrar un `.vrm` o una foto sobre el holograma para probarlos. Puedes crear el tuyo gratis con VRoid
Studio: ver [`web/avatars/README.md`](web/avatars/README.md). jotahcron no trae ningún `.vrm`. «Procedural» es un busto de líneas de luz que no necesita archivo, en versión
femenina y masculina.

## Atajos de teclado (ventana del holograma)

La ventana del holograma no tiene botones ni barras: se ve el holograma con sus subtítulos y nada más. Todo se hace
con estas teclas, y `?` las muestra en pantalla.

| Tecla | Acción |
|---|---|
| `E` | encender o apagar el micrófono («Escuchar»; hasta el 26/11/2026 era `M`) |
| `M` | elegir el modo: Normal o Agrotech (ver «Modos: Agrotech») |
| `C` | encender o apagar la cámara (el mismo ajuste que «Ver por la cámara» en el panel) |
| `S` | abrir o cerrar el panel, a la derecha y encima del holograma |
| `Espacio` (mantener) | hablar sin esperar a que te detecte; si está hablando, la para |
| `Esc` | cerrar el panel; si no está abierto, interrumpir lo que está diciendo |
| «no» (dicho cerca) | mientras responde, pararla; nada más de lo que se oye la interrumpe |
| `T` | conectar el teléfono: prende el WiFi propio de la PC y muestra los códigos QR ([docs/TELEFONO.md](docs/TELEFONO.md)) |
| `1` | mostrar los QR del Instagram @1mj0t4h y del repositorio de GitHub; Jota lo anuncia. Se cierra con `1` o `Esc` |
| `Q` | mostrar un QR para que otros vean y oigan a Jota desde su teléfono, sin poder hablar (ver «Mirar desde otros dispositivos») |
| `K` | calibrar la proyección |
| `V` | calibrar mi voz: lee unas frases y aprende tu volumen y tu voz (`Esc` cancela; ver «Calibrar mi voz») |
| `D` | datos técnicos (estado, FPS, nivel del micrófono, tiempos) |
| `?` o `H` | mostrar las teclas (cualquier tecla o un clic las oculta) |

- Al pulsar `E` o `C` aparece un momento «Micrófono apagado», «Cámara encendida», etc.; al elegir un modo con `M`,
  «Modo Agrotech» o «Modo Normal».
- Arriba a la derecha, pequeñas y tenues, solo mientras hacen falta: un micrófono tachado si el micrófono está
  apagado, una cámara con un punto verde mientras la cámara está abierta (nunca se enciende sin esa señal) y una
  nube con un punto ámbar si se está usando el reconocimiento de voz del navegador, que necesita internet.
- El cursor del ratón se oculta a los 2 segundos sin moverlo.
- Con el panel abierto, `E`, `M`, `C`, `S`, `Esc`, `K`, `D` y `?` siguen funcionando, salvo mientras escribes en una
  casilla.
- Si abres el holograma a mano en una pestaña normal, la primera tecla o el primer clic lo pone a pantalla
  completa. Ahí `Esc` sigue siendo del holograma; para salir de la pantalla completa, mantén pulsado `Esc`.
- En el teléfono, si el micrófono no se abre, la pantalla dice por qué y qué hacer (el certificado del QR 2 o el
  permiso de Safari) hasta que recargas la página.

## Solución de problemas

- **«No puedo pensar» o el indicador LLM en rojo.** Ollama no responde o falta el modelo. Abre Ollama y
  comprueba `ollama list`.
- **STT o TTS en rojo.** Faltan los modelos de voz: repite `setup.ps1`. Mientras tanto usa la voz y el
  reconocimiento del navegador (este último necesita internet).
- **No te oye.** Mira con `D` la línea «Micrófono» y la barra de nivel. Si Chrome pide permiso, acéptalo. Revisa
  que no esté apagado (`E`; arriba a la derecha se vería un micrófono tachado) y cuál es el micrófono
  predeterminado de Windows. Si el ambiente es ruidoso, sube «Umbral de voz» en el panel.
- **Se para sola mientras habla.** Algo sonó como un «no» fuerte cerca del micrófono: sube «Fuerza del «no»» en el
  panel, baja el volumen o usa auriculares.
- **No se para cuando le dices «no».** Dilo más cerca, más claro y corto, o baja «Fuerza del «no»». `Esc` y
  `Espacio` la paran siempre.
- **Contesta a su propia voz.** Baja el volumen, usa auriculares o activa «Micrófono cerrado mientras habla» en el
  panel.
- **Tarda en contestar.** El panel muestra «Primera voz en…» por turno. Con `gemma3:1b` («Rápido») lo normal es
  menos de 1 s desde que llega tu frase; tarda más la primera vez tras arrancar, la primera respuesta tras cambiar
  de personaje, o si otro programa ocupa la CPU. La calidad de imagen
  también cuenta, porque la gráfica integrada comparte energía con el procesador: con «Calidad: Alta» (60
  imágenes por segundo) se midieron 3,8 s; con «Media» (30), 2,3 s.
- **Te corta a mitad de frase.** Sube «Silencio para terminar» en el panel (650 ms por defecto): lo que digas
  cuando ya empezó a contestar no lo oye.
- **El puerto 8765 está ocupado.** `start.cmd -Port 8780`.
- **El holograma sale en la pantalla equivocada.** `start.cmd -Display 0` (o 1), o muévelo con `Win+Shift+→`.
- **Sale el busto de líneas de luz en vez del retrato.** Mira el aviso que aparece en el holograma. «Falta el
  análisis facial»: ejecuta `.venv\Scripts\python.exe scripts\setup_vision.py` (con `--check` dice qué falta).
  «No encontré una cara en el retrato…»: cambia la foto por un busto de frente (ver «Retratos»).
- **Volver a los ajustes de fábrica.** Borra `config.json` con jotahcron cerrado.
- **Pruebas.** `.venv\Scripts\python.exe -m pytest -q` (4 minutos, usa los modelos reales);
  con `-m "not slow and not ollama"` tarda unos 45 segundos.

## Limitaciones conocidas

- En el modo de escucha normal contesta a cualquier voz: en una prueba con gente hablando en la habitación
  contestó a esas frases (y, con la memoria encendida, guardó un recuerdo a partir de ellas). Usa «Solo responde si
  la nombras» o apaga el micrófono (`E`). Ese modo se probó con texto del reconocimiento del navegador, no con el
  micrófono real.
- El «no» que la para solo se probó con audio simulado y con texto, no con un micrófono real: cuánto hay que
  acercarse depende del micrófono y del ajuste «Fuerza del «no»».
- Si haces una pausa de más de 0,65 s a mitad de frase, contesta a la primera parte y no oye el resto.
- Las voces tienen acentos distintos (Claude de México, Sharvard de España), y la de Jota es provisional: una voz
  masculina más aguda, no una neutra.
- Las voces Supertonic 2 (opcionales) a veces se comen una palabra corta: en las frases de prueba, entre el 1 y el
  7 % de las palabras según la voz y la tirada, frente a un 2 % de Claude y Sharvard. En frases muy cortas («Sí,
  claro.», «Hola, Ana.») tendían a empezar tarde y a sonar apagadas; esas frases se dicen un poco más rápido y, si
  aun así empiezan tarde, se repiten, pero de vez en cuando todavía falla alguna.
- Desde que te callas hasta que empieza a hablar se suman 0,65 s de espera, el reconocimiento de voz, el modelo
  (0,3-0,4 s hasta el primer trozo en la prueba por texto) y la voz: por voz, de punta a punta, todavía no se midió
  con estos ajustes.
- Las respuestas de una o dos palabras se reconocen peor («No.» puede salir como «Nov.», que también la para).
  Con la memoria encendida, al confirmar un olvido total es mejor decir «sí, bórralo».
- Si le contestas repitiendo sus palabras justo cuando termina de hablar, puede tomarlo por su propio eco y no
  responder.
- Lo que digas en los primeros segundos tras abrir el holograma puede perderse.
- No probado: micrófono y altavoces a volumen alto (eco real), una segunda pantalla real (pantalla completa y
  escalado de Windows) y la conexión de un proyector. La pantalla completa en sí (el modo quiosco de `start.cmd`,
  también en la pantalla del portátil, y la de una pestaña normal con `Esc` mantenido para salir) solo se probó
  con Chrome sin ventana, que nunca la concede: se comprobó que se pide, no cómo se ve.
- Con la memoria encendida, a veces se equivoca: puede anotar algo impreciso. Revisa los recuerdos en el panel.
- Olvidar reemplaza archivos normales; no sobrescribe el disco ni llega a tus copias de seguridad de `kb/`.
- Animar una foto tiene límites. La cabeza solo gira un poco (unos 6° a los lados, 4° arriba y abajo y 3° de
  inclinación), porque más giro deformaría la foto. El interior de la boca es sintético (dientes, lengua y
  sombra dibujados, no los de la persona), y de cerca la boca abierta se nota menos real que el resto. Una cara de
  perfil o tapada no sirve: si no se encuentra la cara, el personaje pasa a su avatar `.vrm` o a su busto. Los párpados
  cerrados se ven algo borrosos de cerca, al mirar muy de lado queda un brillo blanco junto al iris, los mechones
  sueltos de pelo se suavizan, las rayas de luz que traía la foto pueden quedar sobre la ropa o la barba, y las
  expresiones son discretas. Una foto con la boca abierta en reposo no se probó.
- Con «Pirámide» los bustos de foto, que son anchos, quedan recortados en diagonal por los triángulos.
- La cámara solo se probó con la cámara simulada de Chrome, no con una webcam real. Lo que «necesita ojos» se
  reconoce por frases conocidas: «¿qué ves en la tele?» también hace mirar y una forma de preguntar que no esté en
  la lista no. Con la personalidad encendida y sin haberle dicho tu nombre, en el primer turno se presenta en vez
  de describir lo que ve (5 de 5 veces en una prueba); después ya describe.
- El murmullo «Mmm…» y lo lento y suave de las reacciones se ajustaron midiendo el sonido, no escuchándolo: si no
  te gusta cómo suena, cambia `reaction_speed` y `reaction_gain`, o deja solo «Okey…» (ver «Respuestas rápidas»).
  Con algunas voces el murmullo sale limpio más o menos dos de cada tres veces, así que al arrancar jotahcron lo
  intenta hasta seis veces y se queda con el más limpio. Si un día no le saliera, ese día dice «Okey…».
- Agrotech, las escenas:
  - En el abanico, mientras hay una escena, los subtítulos quedan encima del personaje chico (en un círculo no hay
    lugar para la escena, el personaje y dos líneas de texto). En la pirámide los subtítulos cruzan la copia de
    abajo, igual que en el modo Normal.
  - Cuando empieza una escena la imagen se salta un cuadro (50 a 70 milésimas de segundo; la primera después de
    abrir el holograma, hasta 135). Cuando se va, no.
  - Solo el maíz y la soja tienen su propia planta; trigo, girasol y sorgo se ven con una planta genérica.
  - Las escenas se probaron con Chrome sin ventana a 1280×720, 1920×1080 y con tamaño de teléfono (390×844). No se
    probaron en un iPhone de verdad ni proyectadas: en un iPhone, si se traba con un personaje de foto y escenas a la
    vez, baja la calidad a «baja».
  - Con tres personajes a la vez no hay escenas, y su conversación no usa los datos del lote.
- Agrotech, lo que dicen:
  - El modelo es pequeño: los números los copia bien (no hace cuentas), pero con muchos datos a la vez puede
    mezclar temas. Para un dato exacto, pregunta por el tema concreto («¿cuántos camiones necesito?»).
  - El lote es real, pero no está al día: jotahcron no consulta a la NASA (funciona sin internet), usa lo que
    LoTestigo dejó procesado a mediados de noviembre. La lluvia llega al 14 de noviembre y el verdor al 31 de
    octubre, y así lo dicen. Para actualizarlo hay que volver a procesar el lote en LoTestigo y correr
    `tools/agro_lot_from_lotestigo.py`.
  - Siguen siendo de ejemplo, y se dicen como tales: el rinde (y por eso las toneladas y los camiones), las zonas
    de vigor (la app de LoTestigo las pide en vivo a MODIS y no las guarda), el pronóstico, las tareas, y toda la
    logística y las finanzas. La rotación no está registrada en ningún lado.
  - Que un dato de ejemplo o una fecha estimada se digan como tales no depende del modelo (jotahcron lo agrega si
    falta), pero ese agregado mira cifras y palabras conocidas: una respuesta que cuente el dato con otras palabras
    y otro número se le puede escapar. En pantalla siempre figura: cada escena dice de dónde salen sus datos.
  - Por voz, «modo agrotech» no siempre se reconoce (ver «Modos: Agrotech»); la tecla `M` siempre funciona.
  - El micrófono del teléfono también puede cambiar el modo por voz (para jotahcron es tu voz); el selector y el
    panel, no.
- Solo se usa desde este equipo (`127.0.0.1`), con una conversación a la vez.

## Estructura del proyecto

```
start.cmd, start.ps1     arranque (Ollama, servidor, holograma a pantalla completa)
setup.ps1                instalación
config.default.json      ajustes de fábrica; tus cambios van a config.json
server/jotahcron/        servidor (Python, FastAPI)
  app.py, session.py     API, WebSocket y el turno de conversación
  personas.py            personajes: cambio por voz, modo de escucha (y sentimientos, si se encienden)
  prompts.py, text.py    instrucciones al modelo, frases, emociones
  llm.py                 cliente de Ollama
  speech/                reconocimiento (Parakeet) y voz (Piper, Supertonic)
  memory/                recuerdos, búsqueda, consolidación y olvido (apagada por defecto: ni se carga)
server/tests/            pruebas
web/index.html           página del holograma (micrófono, altavoz, cámara, avatar; solo teclas)
web/panel.html           panel de control (también dentro del holograma, tecla S)
web/js/holo/             renderizador del holograma (three.js y three-vrm en web/vendor/; photo-*.js y
                         avatar-photo.js animan los retratos)
web/vendor/mediapipe/    análisis facial (lo descarga scripts/setup_vision.py; no va en git)
web/avatars/             avatares .vrm que añadas
characters/<id>/         el retrato de cada personaje que crees (no va en git)
scripts/setup_speech.py  descarga de modelos de voz a models/
scripts/setup_vision.py  descarga del análisis facial a web/vendor/mediapipe/
tools/mock_server.py     servidor simulado para desarrollar la web
kb/                      tus documentos, que los personajes solo leen (ver kb/README.md)
docs/                    HARDWARE.md (pantallas y proyectores) y TELEFONO.md (modo teléfono)
```
