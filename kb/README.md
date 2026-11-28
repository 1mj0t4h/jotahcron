# Tus documentos (`kb/`)

Esta carpeta es la base de documentos de jotahcron: lo que pongas aquí a mano, los personajes lo pueden consultar
para responderte. Solo lo leen: nunca escriben, cambian ni añaden nada en esta carpeta, y no guardan recuerdos de
las conversaciones.

Si la carpeta está vacía (este archivo no cuenta), jotahcron no busca nada y responde igual de rápido que siempre.

## Qué puedes poner

Copia o guarda aquí los archivos que quieras, también dentro de subcarpetas:

| Formato | Notas |
|---|---|
| `.txt`, `.md` | texto normal; vale cualquier codificación que guarde el Bloc de notas |
| `.pdf` | solo si su texto se puede seleccionar y copiar; un PDF escaneado es una imagen y no se puede leer |
| `.docx` | Word |
| `.doc` | Word 97-2003, lo mejor posible; si alguno no se puede leer, la consola te lo dice: ábrelo en Word y guárdalo como `.docx` |
| `.xlsx`, `.xlsm`, `.xls` | Excel: todas las hojas, una línea por fila |
| `.csv` | separado por `;` o por `,` |

En las hojas de cálculo conviene que la primera fila tenga los nombres de las columnas: así cada dato va con el
suyo («Precios: Producto: Café | Precio: 2.5») aunque la fila esté lejos del encabezado.

Se ignoran este `README.md`, los archivos y carpetas ocultos o que empiezan por `.` (como `.cache/`), los archivos
temporales de Office (`~$carta.docx`, mientras Word lo tiene abierto), la carpeta `people/` que usaba la memoria
de versiones anteriores, si quedara alguna, la carpeta `imagenes/` (ver abajo) y cualquier otro formato (imágenes,
audio...).

## Imágenes propias (`kb/imagenes/`)

La carpeta `imagenes/` no es de documentos: es para tus propios dibujos (README, sección «Dibujos»). Cuando el
personaje nombra algo como cosa («la soja», «el lote norte») o le pides «muéstrame la soja», se convierte unos
segundos en tu imagen.

- Formatos: `.png`, `.jpg`/`.jpeg`, `.webp` y `.svg`, de hasta 8 MB, directamente en `kb/imagenes/` (no en
  subcarpetas).
- El nombre del archivo es la palabra o las palabras: `soja.png`, `lote norte.jpg` (o `lote_norte.jpg`,
  `lote-norte.jpg`). Da igual que lleve mayúsculas o tildes. Tu imagen gana sobre el emoji de la misma palabra y
  sirve para lo que no tiene emoji.
- Se ve mejor la cosa sola, con fondo transparente o negro: el resto de la pantalla es negro.
- jotahcron solo las lee y las muestra (también en el teléfono); nunca las cambia ni las busca como documentos. Las
  nuevas aparecen en unos 30 segundos, sin reiniciar.

## Los datos de tu lote (`kb/agrotech/lote.json`)

En el modo Agrotech (README, sección «Modos: Agrotech») los personajes contestan con los números de un lote: el
que trae el modo es el Lote de prueba de LoTestigo. Para usar otro, copia `vertical/agrotech/lote.ejemplo.json` a
`kb/agrotech/lote.json`, cambia los valores, quita `"fuente"` y deja en `"de_ejemplo"` solo las partes que no
completaste con tus datos (las que queden ahí se dicen «de ejemplo»). jotahcron solo lo lee (nunca lo cambia), lo
vuelve a leer apenas lo guardas y lo usa solo si está completo y bien; si no, sigue con el lote del modo y el panel
dice qué falta o qué está mal. No es un documento: la
búsqueda no lo lee (los `.json` no son documentos). Otros archivos que pongas en `kb/agrotech/` (notas, contratos,
planillas) sí son documentos, como en cualquier otra carpeta, y se usan en todos los modos.

## Cómo los usa

jotahcron parte cada documento en fragmentos de unos 700 caracteres (unos párrafos, o unas filas de una hoja). Con
cada pregunta busca los fragmentos más relacionados, normalmente uno y como mucho tres, y se los da al personaje
para que responda con ellos. Si nada tiene que ver con lo que dices, no añade nada.

El personaje ve de qué documento sale cada fragmento: un buen nombre de archivo («contrato-alquiler.pdf»,
«precios.xlsx») le ayuda.

## Cuándo nota los cambios

No hace falta reiniciar. En la siguiente pregunta jotahcron ve los archivos nuevos, cambiados o borrados (un archivo
editado, en un par de segundos) y solo vuelve a leer esos:

- Un documento corto (unos párrafos) está listo en menos de un segundo, normalmente a tiempo para esa misma
  respuesta.
- Uno largo tarda más: en este equipo, como medio segundo por fragmento (un PDF de 30 páginas, alrededor de un
  minuto). Se lee en segundo plano y hace pausas mientras el personaje responde, para no hacerlo más lento.
  Mientras tanto los personajes responden sin él. Cuando termina, la consola dice «… ya está disponible para los
  personajes».
- Lo que borras deja de usarse en la siguiente pregunta, y lo que cambias se deja de citar en cuanto jotahcron lo
  nota, antes incluso de leer la versión nueva.

Si un archivo no se puede leer (protegido con contraseña, dañado, escaneado, de Word 95 o anterior), jotahcron lo
salta, lo dice una vez en la consola y lo vuelve a intentar cuando el archivo cambie. Los archivos de más de 64 MB
se saltan, y de un documento muy largo solo se usan los primeros 500.000 caracteres (un libro de unas 250 páginas).

Hace falta Ollama con el modelo de embeddings (`embeddinggemma`). Si Ollama no responde, los personajes contestan
sin los documentos y vuelven a usarlos en cuanto Ollama vuelve.

## Privacidad

- Todo lo que hay en `kb/`, salvo este archivo, está fuera de git (`.gitignore`): tus documentos nunca se suben al
  repositorio.
- Nada sale de este equipo: los fragmentos los procesa Ollama aquí mismo.
- `.cache/knowledge.json` guarda los fragmentos y sus vectores para no tener que volver a leerlo todo al
  reiniciar. Lleva el texto de tus documentos, así que trátalo como a ellos. Se puede borrar cuando quieras: se
  rehace solo (y tarda lo que tarde leerlo todo de nuevo).

## Ajustes

En `config.json`, sección `knowledge` (todos son opcionales):

| Clave | Por defecto | Para qué |
|---|---|---|
| `dir` | `kb` | otra carpeta de documentos |
| `top_k` | 3 | cuántos fragmentos como mucho por pregunta (0 desactiva los documentos) |
| `min_score` | 0.30 | parecido mínimo con la pregunta; súbelo si los personajes sacan documentos que no vienen al caso |
| `window` | 0.10 | además, lo cerca que debe estar cada fragmento del mejor |
| `wait_s` | 0.8 | cuánto puede esperar una respuesta a que se lea un documento recién puesto |
| `index_pause_s` | 6 | cuánto se pausa la lectura en segundo plano tras cada pregunta |
