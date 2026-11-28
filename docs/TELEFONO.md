# Teléfono

Con la tecla `T`, el holograma se ve y se escucha en el teléfono, y le hablas por el teléfono. La PC sigue haciendo
todo: los modelos, la memoria y las voces. El teléfono solo abre la misma página en Safari. Funciona **sin internet y
sin cable**, y la PC y el teléfono no necesitan haber estado nunca en el mismo WiFi: el teléfono se conecta al WiFi
que crea la propia PC.

## Cada vez

1. Con jotahcron abierto en la PC, aprieta `T`. La PC prende su propio WiFi (`jotahcron-xxxx`, con contraseña) y
   muestra tres códigos QR.
2. Con la cámara del iPhone:
   - **QR 1**: «Conectarse a la red». Desde la segunda vez el iPhone se conecta solo.
   - **QR 3**: abre jotahcron en Safari. Toca la pantalla para activar el sonido y permite el micrófono.
3. Habla. Mientras el teléfono está conectado, la PC sigue mostrando a los personajes (con los labios moviéndose),
   pero se calla y deja de escuchar, para que no respondan dos veces. Cuando el teléfono se va, la PC vuelve a
   escuchar.

Si la dejas en la pantalla de inicio (Compartir → «Agregar a inicio»), se abre como una app y a pantalla completa:
desde entonces basta con apretar `T` en la PC y abrir jotahcron en el iPhone.

## La primera vez (unos 5 minutos)

- **El permiso de Windows.** Al primer `T`, Windows pregunta si permites cambios: es la regla del firewall que deja
  entrar al teléfono. Solo abre los puertos 8766 y 8767, solo en la dirección del WiFi de la PC (192.168.137.1) y solo
  para los aparatos conectados a ese WiFi. Se llama «jotahcron - telefono».
- **El certificado (QR 2).** iOS solo deja usar el micrófono en páginas seguras (HTTPS), y para eso el iPhone tiene
  que confiar en la PC. Escanea el QR 2 y permite la descarga. Luego, en Configuración: «Perfil descargado» →
  Instalar. Después: General → Información → Confianza de certificados → activa «jotahcron (solo esta PC)».

## Seguridad

- **Los personajes no tocan el teléfono.** No tienen ninguna herramienta: solo generan texto y voz en la PC. Lo que
  dicen se muestra como texto, nunca como código.
- **La página vive aislada dentro de Safari.** No ve tus fotos, contactos, mensajes, archivos ni tu ubicación. Lo
  único que pide es el micrófono, y iOS te pregunta antes. La cámara del teléfono nunca se usa, aunque la cámara esté
  encendida en la PC.
- **No se guarda lo que dices.** Los personajes solo recuerdan la conversación desde que abriste jotahcron, en la
  memoria de la PC y nunca en disco, igual que cuando le hablas a la PC; al cerrarlo se olvida todo.
- **Si el micrófono del teléfono no abre**, la pantalla del teléfono dice por qué: casi siempre falta confiar en el
  certificado (QR 2) o permitir el micrófono.
- **Solo tu teléfono entra.** El WiFi de la PC tiene contraseña. Las conexiones del teléfono escuchan solo en la
  dirección de ese WiFi, y sin la clave que lleva el QR 3 no se abre nada. Con la clave, el teléfono solo llega a la
  página del holograma: ni el panel, ni el historial, ni la memoria, ni cambios de configuración.
- **El certificado sirve solo para tu PC.** Vale únicamente para la dirección 192.168.137.1. La llave que lo firmó se
  borra en cuanto se crea, así que nadie, ni siquiera un programa malicioso en la PC, puede usarlo para hacerse pasar
  por otro sitio. Para quitarlo: Configuración → General → VPN y gestión de dispositivos → jotahcron → Eliminar perfil.
- **No hace falta cable ni «Confiar en esta computadora»**, que le daría a la PC acceso a tus fotos y respaldos.
- Todo lo del teléfono vive en `.phone/` (fuera de git): el certificado, la llave del servidor, el nombre y la
  contraseña del WiFi y la clave. Si borras esa carpeta, todo se crea de nuevo y hay que reinstalar el certificado en
  el iPhone.

## Sin ninguna conexión

Windows cuelga su WiFi propio de alguna conexión de la PC. Si la PC no tiene ninguna (ni WiFi ni cable), puede
negarse, y la pantalla de los QR lo dice: «Windows no deja prender el WiFi de la PC sin ninguna conexión». El arreglo
se hace una sola vez, con un adaptador de red virtual que trae Windows:

1. `Win + R` → `hdwwiz` → Siguiente → «Instalar el hardware seleccionado manualmente de una lista (avanzado)» →
   Adaptadores de red → Microsoft → «Adaptador de bucle invertido Microsoft KM-TEST» → Siguiente → Finalizar.
2. Vuelve a apretar `T`.

## Si Windows no crea el WiFi

Si la pantalla de los QR dice «falta su adaptador Wi-Fi Direct», el problema es de Windows o del driver de la
tarjeta WiFi, no de jotahcron: Windows responde `WiFiDeviceOff` aunque el WiFi esté prendido. Prueba en este orden:

1. Reinicia la PC y vuelve a apretar `T`.
2. Prueba la zona móvil de Windows a mano: Configuración → Red e Internet → Zona con cobertura inalámbrica móvil →
   Activar. Si Windows tampoco puede, el problema está en el driver.
3. Administrador de dispositivos → Ver → Mostrar dispositivos ocultos → Adaptadores de red: los «Microsoft Wi-Fi
   Direct Virtual Adapter» tienen que aparecer activos, no en gris. Si alguno está deshabilitado, habilítalo.
4. Vuelve al driver anterior de la tarjeta WiFi: Administrador de dispositivos → Adaptadores de red → clic derecho
   en la tarjeta WiFi → Actualizar controlador → Buscar controladores en mi equipo → Elegir en una lista de
   controladores disponibles → elige la versión anterior → Siguiente. Con Windows en inglés: Update driver →
   **Browse my computer for drivers** → **Let me pick from a list of available drivers on my computer**. No uses
   «Search automatically for drivers», que deja el driver nuevo. El WiFi se corta unos segundos.

En la PC donde se armó esto (Realtek 8821CE), Windows Update instaló el driver 2024.10.145.0 el 2026-11-22. Desde
entonces no hay adaptador Wi-Fi Direct y Windows responde `WiFiDeviceOff` con cualquier red, en 2.4 GHz y en 5 GHz.
El driver anterior, 2024.10.144.2, sigue guardado en Windows. Si Windows Update vuelve a instalar el nuevo, el
solucionador «Mostrar u ocultar actualizaciones» de Microsoft (wushowhide) permite ocultarlo.

## Notas

- jotahcron le pone su nombre y su contraseña a la «Zona con cobertura inalámbrica móvil» de Windows, y la apaga al
  cerrarse. Si la PC tiene internet, Windows lo comparte por ese WiFi como cualquier zona móvil. jotahcron no lo
  necesita.
- Las conexiones del teléfono existen solo después de apretar `T`, hasta que jotahcron se cierra. Si el iPhone dice que
  no puede abrir la página, aprieta `T` en la PC.
- Puertos: 8766 para el holograma (HTTPS) y 8767 solo para descargar el certificado (HTTP).
- API: `GET`, `POST` y `DELETE /api/phone`, solo desde la PC (docs/CONTRACT.md, sección 7).
- **Calibrar mi voz con el teléfono.** Con el teléfono conectado, `V` en la PC (o el botón del panel) hace la
  calibración en el teléfono, porque es el que escucha: las frases aparecen en su pantalla y se cancela con el botón
  «Cancelar». El teléfono guarda su propio volumen y su propia huella de voz, aparte de los de la PC (son micrófonos
  distintos). Si solo calibraste en la PC, en el teléfono «Solo mi voz» oye a todos. Todo viaja por la conexión del
  holograma; el teléfono sigue sin poder usar la API.

## Lo que falta probar con un iPhone real

- Que Windows prenda su WiFi en esta PC. El 2026-11-25 respondió `WiFiDeviceOff`: los adaptadores Wi-Fi Direct de
  la Realtek 8821CE (driver 2024.10.145.0) figuraban como no presentes. Ver «Si Windows no crea el WiFi».
- Que lo haga también sin ninguna conexión («Sin ninguna conexión»).
- Lo fluida que es la animación de los retratos en Safari, y el volumen y el eco con el micrófono abierto.
- Si Safari respeta apagar la ganancia automática del micrófono después de calibrar (puede ignorarlo; la
  calibración sigue valiendo porque se midió igual).
