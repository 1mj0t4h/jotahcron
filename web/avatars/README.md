# Avatares

Aquí van los avatares 3D del holograma, en formato **VRM** (`.vrm`). jotahcron no trae ninguno: Jota es la esfera de
luz. Si un personaje no tiene `.vrm` o falla la carga, el holograma usa un avatar procedural dibujado con líneas de
luz: `procedural-f` (mujer) o `procedural-m` (hombre); `procedural` es lo mismo que `procedural-f`.

## Un avatar por personaje

Un archivo que se llama como el id de un personaje, `<id>.vrm`, se usa solo para ese personaje cuando su
`avatar` es `"auto"` (lo normal). Si el archivo no está, el personaje usa el busto procedural de su género. Para
cambiar el avatar de un personaje basta con reemplazar su archivo, o elegir otro en la sección «Personajes» del
panel. `avatars.json` dice el nombre y el género de cada archivo de esta carpeta, para que el panel los ofrezca al
personaje adecuado.

## Crear tu propio avatar con VRoid Studio (gratis)

1. Descarga **VRoid Studio** (gratis, Windows y macOS) desde <https://vroid.com/en/studio> o desde Steam.
2. Crea un modelo nuevo o abre uno de muestra y ajústalo: cara, peinado, ropa y colores.
   Para el estilo de jotahcron funcionan bien el pelo recogido con flequillo y la ropa oscura:
   en el holograma la ropa negra se ve como contornos de luz y la cara queda como lo más brillante.
3. Exporta con **Archivo → Exportar como VRM**. VRM 0.x y VRM 1.0 funcionan los dos.
   - Rellena título y autor y elige la licencia que quieras.
   - Si tu equipo es modesto, en la ventana de exportación reduce el número de materiales y el tamaño de
     las texturas (2048 px o menos); el archivo carga antes y la gráfica integrada lo agradece.
4. Copia el archivo `.vrm` a esta carpeta (`web/avatars/`). Si lo llamas como un personaje (`<id>.vrm`), ese
   personaje lo usa automáticamente.
5. Si le pusiste otro nombre, elígelo para el personaje en el panel (sección «Personajes»), y si quieres que el
   panel sepa su género añade una línea a `avatars.json`:
   `{"file": "mi-avatar.vrm", "label": "Mi avatar", "gender": "m"}`.

## Probar un avatar sin copiarlo

Arrastra un archivo `.vrm` sobre la ventana del holograma y se carga al momento. Ese cambio no se guarda:
al recargar la página vuelve el avatar configurado.

## Qué hace el holograma con tu avatar

- Lo pone en una postura natural con los brazos abajo (no hace falta incluir animaciones).
- Respira, parpadea, mueve un poco la cabeza y los ojos, y cambia de postura según esté escuchando,
  pensando o hablando.
- Mueve la boca con la voz usando las expresiones `aa`, `ih`, `ou`, `ee` y `oh` del VRM, y usa
  `happy`, `sad`, `angry`, `surprised` y `relaxed` para las emociones. VRoid Studio las crea solas.
- El pelo y la ropa con huesos de muelle (spring bones) se mueven solos.

Usa solo modelos cuya licencia permita usarlos así, y no subas a ningún sitio modelos de otras personas
sin su permiso.
