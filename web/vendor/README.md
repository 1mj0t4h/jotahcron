# web/vendor

`holo-deps.js` es un único módulo ES (minificado) con todo lo que necesita el renderizador del holograma.
No tiene importaciones externas ni especificadores "desnudos", así que la página no necesita import map ni CDN.

| Paquete | Versión exacta | Licencia | Qué se usa |
|---|---|---|---|
| [three](https://github.com/mrdoob/three.js) | 0.187.0 | MIT | núcleo completo (`export * from 'three'`) y `GLTFLoader` de `three/examples/jsm` |
| [@pixiv/three-vrm](https://github.com/pixiv/three-vrm) | 3.5.5 | MIT | `VRMLoaderPlugin`, `VRMUtils`, `VRMHumanBoneName`, `VRMExpressionPresetName`, `MToonMaterial` (arrastra los subpaquetes `three-vrm-core`, `-materials-mtoon`, `-materials-v0compat`, `-materials-hdr-emissive-multiplier`, `-node-constraint`, `-springbone`, todos 3.5.5, MIT) |
| [esbuild](https://esbuild.github.io/) | 0.28.2 | MIT | solo para generar el archivo; no se distribuye |

Los avisos de copyright y licencia de cada paquete quedan al final de `holo-deps.js` (`--legal-comments=eof`).

SHA-256 del archivo generado: `61B1571E71B0F2888E5C675255DE2A86448DDA6378C5A8E1A66EB28B306C3F5F`.

## Cómo regenerarlo

Hace falta Node 22 y conexión a internet una sola vez. Trabaja en una carpeta fuera del proyecto
(PowerShell; cambia `$dest` por la ruta de tu copia de `web\vendor\holo-deps.js`):

```powershell
$dest = "C:\ruta\a\jotahcron\web\vendor\holo-deps.js"
mkdir holo-deps-build; cd holo-deps-build
'{"name":"holo-deps-build","private":true,"type":"module"}' | Out-File -Encoding ascii package.json
npm install --save-exact --no-audit --no-fund three@0.187.0 @pixiv/three-vrm@3.5.5 esbuild@0.28.2
@'
export * from 'three';
export { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
export { VRMLoaderPlugin, VRMUtils, VRMHumanBoneName, VRMExpressionPresetName, MToonMaterial } from '@pixiv/three-vrm';
'@ | Out-File -Encoding ascii holo-deps.entry.js
npx esbuild holo-deps.entry.js --bundle --format=esm --minify --legal-comments=eof --target=es2020 --outfile=$dest
```

Para actualizar versiones, cambia los números en `npm install`, vuelve a generar el archivo y actualiza esta tabla.
Después prueba `web/holo-demo.html` (VRM y avatar procedural): three.js cambia su API con frecuencia.

## Retratos holográficos

El avatar hecho con un retrato (`web/js/holo/avatar-photo.js`, ver `docs/PERSONAS.md` sección 9) usa además:

| Archivo | Paquete | Versión exacta | Licencia | Para qué |
|---|---|---|---|---|
| `delaunator.js` | [delaunator](https://github.com/mapbox/delaunator) (+ [robust-predicates](https://github.com/mourner/robust-predicates) 3.0.3, Unlicense) | 5.1.0 | ISC | triangula los puntos de la cara y del cuerpo |
| `constrainautor.js` | [@kninnug/constrainautor](https://github.com/kninnug/Constrainautor) (+ robust-predicates 3.0.3) | 4.1.0 | ISC | fuerza los bordes de labios y párpados en la triangulación, para que la boca se abra limpia |
| `mediapipe/` | [@mediapipe/tasks-vision](https://www.npmjs.com/package/@mediapipe/tasks-vision) y dos modelos | ver abajo | Apache-2.0 | puntos de la cara (478) y separación de persona y fondo |

Los dos primeros son módulos ES de un solo archivo con su licencia al principio. SHA-256:
`delaunator.js` `1472a5a3a422298c4e19c64f2287632502bd411bd90c712a42e10e1528ae9270`,
`constrainautor.js` `572195c549fa8b44fc400244fab74f1c6f65730c707310f905df25ae15caf083`.
Se generan igual que `holo-deps.js` (Node 22, una carpeta fuera del proyecto):

```powershell
npm install --save-exact --no-audit --no-fund delaunator@5.1.0 @kninnug/constrainautor@4.1.0 robust-predicates@3.0.3 esbuild@0.28.2
"export { default as Delaunator, default } from 'delaunator';" | Out-File -Encoding ascii entry.js
"export { default as Constrainautor, default } from '@kninnug/constrainautor';" | Out-File -Encoding ascii entry-constrain.js
npx esbuild entry.js --bundle --format=esm --minify --target=es2020 --outfile=delaunator.js
npx esbuild entry-constrain.js --bundle --format=esm --minify --target=es2020 --outfile=constrainautor.js
```

y después se antepone a cada uno un comentario `/*! ... */` con el texto de su licencia (el de `LICENSE` de cada
paquete), como el que llevan ahora.

### `mediapipe/` (no se guarda en git)

La carpeta la crea y la comprueba `scripts/setup_vision.py` (solo biblioteca estándar; `setup.ps1` lo llama):

```powershell
.venv\Scripts\python.exe scripts\setup_vision.py           # descarga lo que falte (unos 35 MB la primera vez)
.venv\Scripts\python.exe scripts\setup_vision.py --check   # solo comprueba; sale con 1 si falta algo
```

Una segunda ejecución no descarga nada: cada archivo que ya está con su SHA-256 fijado se salta. En el navegador no
se descarga nada de internet; el renderizador carga estos archivos locales.

| Archivo | Origen | Licencia | SHA-256 |
|---|---|---|---|
| `tasks-vision.js` | `vision_bundle.mjs` de @mediapipe/tasks-vision **1.2.3** (registry.npmjs.org); se guarda como `.js` porque Windows puede servir `.mjs` como texto | Apache-2.0 | `fb0c02c2…db7a9b5` |
| `vision_wasm_internal.js`, `vision_wasm_internal.wasm` | `wasm/` del mismo paquete | Apache-2.0 | `2aa5fd3f…a6309`, `225bc06c…aabf` |
| `face_landmarker.task` | storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/ | Apache-2.0 | `64184e22…bc9ff` |
| `selfie_multiclass_256x256.tflite` | storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/ | Apache-2.0 | `c6748b12…07e0e0` |

Los SHA-256 completos y los tamaños están en `scripts/setup_vision.py`. Para cambiar de versión hay que actualizar
allí la URL, el tamaño y el SHA-256 de cada archivo, y subir `ANALYSIS_VERSION` en `web/js/holo/photo-analysis.js`
si cambian los modelos (así se vuelven a analizar los retratos guardados en la caché del navegador).

## Diccionario de dibujos (`visuals-es.json`, `drawings/`)

Los dibujos (README, sección «Dibujos») son los emoji a color del propio sistema (Segoe UI Emoji en Windows, Apple
Color Emoji en el iPhone, Noto Color Emoji en otros), dibujados en un canvas en el momento: no hay archivos de
imagen. `visuals-es.json` solo dice qué emoji nombra cada palabra en español. Lo genera
`tools/build_visuals_index.py` (solo biblioteca estándar; descarga una vez y luego funciona sin internet):

| Fuente | Versión | Licencia | Qué se usa |
|---|---|---|---|
| [cldr-annotations-full](https://www.npmjs.com/package/cldr-annotations-full) (Unicode CLDR) | 49.0.0 | Unicode-3.0 | nombres y palabras clave de cada emoji en `es`, `es-419`, `es-MX` y `es-US` (`es-AR` no existe en el paquete) |
| [cldr-annotations-derived-full](https://www.npmjs.com/package/cldr-annotations-derived-full) (Unicode CLDR) | 49.0.0 | Unicode-3.0 | los nombres de las secuencias (🐻‍❄️ oso polar) en las mismas variantes |
| [emoji-test.txt](https://unicode.org/Public/emoji/18.0/emoji-test.txt) (Unicode) | Emoji 18.0 | Unicode-3.0 | el grupo y subgrupo de cada emoji, para quedarse solo con cosas |
| tabla hecha a mano en el script | — | la del proyecto | palabras de Latinoamérica y el Río de la Plata que CLDR no trae (palta, frutilla, choclo, durazno, ananá, auto, celular, computadora, colectivo, heladera…) |
| `drawings/heladera.svg` | — | la del proyecto | un dibujo propio para «heladera», que no tiene emoji |

Se quedan 799 dibujos (animales, plantas, comida, lugares, edificios, vehículos, tiempo y cielo, objetos,
herramientas, instrumentos, deporte) y 3269 palabras o expresiones; quedan fuera caras, gestos, personas, corazones,
símbolos, flechas, relojes, teclas, banderas y tonos de piel.

SHA-256 del archivo generado: `E19AC352D99C628153BE5F96F4F7466F0193F80234133ED9BCFA8F670D020C9D`.

```powershell
.venv\Scripts\python.exe tools\build_visuals_index.py   # descarga las fuentes a una carpeta temporal y regenera el índice
```
