# Hardware para el holograma

Precios revisados al 21/11/2026; pueden haber cambiado. "No verificado" significa que no se pudo abrir una página que lo confirme.

## Recomendación corta

1. Compra primero un **Pepper's ghost de escritorio**: un monitor portátil de 15.6" 1080p IPS con mini-HDMI acostado sobre la mesa y un vidrio beam-splitter 70/30 (o acrílico) a 45°. En el software, modo `pepper`.
2. Por qué: no hace ruido (el micrófono no escucha ningún ventilador), no ilumina el fondo, así que el negro casi no se ve, usa justo el HDMI 1.4 de tu laptop y no necesita proyector.
3. Costo aproximado: ~1,200 MXN el monitor (Mercado Libre, junio 2025) + 30-50 USD el vidrio (no verificado) + un marco negro casero. Total: **unos 100-140 USD**.
4. Si después quieres el efecto del reel (el holograma en la pared): **XGIMI MoGo 4**, 399 USD (Amazon EE. UU., octubre 2026), modo `single`.

## Cómo conectarlo a tu laptop

Según el manual de especificaciones de Dell para el Inspiron 15 3525:

- **1 HDMI 1.4**, con un máximo de 1920x1080 a 60 Hz. Es la única salida de video confirmada, así que puedes conectar **una sola pantalla externa**.
- **1 USB-C (USB 3.2 Gen 1)**. Dell lo presenta como puerto de datos (5 Gbps) y no menciona DisplayPort ni carga. La laptop se carga por el conector redondo de 65 W.
- Además tiene 1 USB-A 3.2 Gen 1, 1 USB 2.0, lector SD y jack de audio.

Sobre la idea de "conectarlo por USB":

- **Video directo por USB-C: no cuentes con eso.** Dueños del 3525 en Dell Community dicen que la única pantalla externa posible va por el HDMI, que los adaptadores USB-C a HDMI "no son reconocidos" y que un dock WD19S no fue detectado. Un sitio de terceros dice que el puerto sí tiene DP, pero eso contradice a Dell. Si ya tienes un cable USB-C a HDMI, pruébalo una vez. No compres nada que dependa de eso.
- **Lo que sí funciona por USB es un adaptador DisplayLink**, por ejemplo el Plugable USBC-6950-HDMI (89.95 USD, descontinuado, solo se conecta por USB-C). Funciona en tu puerto de datos porque DisplayLink no necesita DP Alt Mode. A cambio, comprime el video y consume CPU, y el fabricante no lo recomienda para juegos ni 3D. Úsalo solo si el HDMI ya está ocupado, nunca como la ruta principal del holograma. No encontré mediciones de su latencia.
- Los aparatos que "se conectan por USB", como Razer AVA o Looking Glass Musubi, **no funcionan como pantalla** para tu software (ver "Qué evitar").
- Los puertos USB de proyectores y ventiladores LED suelen servir para archivos o energía, no para mostrar el video del PC. Elige pensando en HDMI.
- La transmisión inalámbrica (Miracast) agrega latencia; no pude verificar cuánta. Con un cable HDMI te ahorras el problema.

Configuración en Windows (igual para cualquier equipo de esta guía):

1. Conecta un cable HDMI normal de la laptop al equipo. En el HY300 y en los monitores portátiles revisa si la entrada es HDMI, mini-HDMI o micro-HDMI.
2. Presiona `Win + P` y elige **Extender**. La pantalla de la laptop sigue siendo la principal.
3. En Configuración > Pantalla, pon la pantalla 2 en 1920x1080, 60 Hz y escala 100%. Si el equipo es 720p nativo, prueba con 1280x720.
4. Mueve la ventana de Chrome a la pantalla 2 (`Win + Shift + →`) y ponla en pantalla completa (`F11`).
5. Más de 1080p60 no sirve porque el HDMI 1.4 no lo entrega. Todo lo que pide señal 4K queda descartado.

## Comparación

| Opción | Precio aprox. | Efecto holograma | Esfuerzo | ¿Segunda pantalla en vivo? |
|---|---|---|---|---|
| Pepper's ghost DIY (monitor portátil + vidrio a 45°) | 100-140 USD | Muy bueno a tamaño de escritorio; solo de frente y con poca luz | Medio (armar el marco) | Sí, por HDMI |
| XGIMI MoGo 4 (DLP 1080p) en la pared | 399 USD (precio de lista 499) | Bueno sobre pared oscura; queda un rectángulo gris tenue | Bajo a medio | Sí, por HDMI; 22 ms en Game Mode |
| Proyector + film holográfico en acrílico | proyector + film (precio del film no verificado) | Flota delante de los objetos; el gris baja, pero no desaparece | Medio a alto | Sí, a través del proyector |
| Wanbo T2 Max New (LCD 1080p) | 219-278 USD (descontinuado) | Moderado; el negro del LCD es peor | Bajo | Sí, por HDMI |
| HY300 Pro y clones (LCD, 720p en la mayoría) | ~691 MXN (Mercado Libre, abril 2026) | Débil: rectángulo gris e imagen suave | Bajo | Sí, por HDMI (confírmalo en la publicación) |
| Holo-gauze (tela holográfica) | 85 USD por pedido de 6 m² o más (Alibaba) | Excelente en escenario; oscuro con un mini proyector | Medio a alto | Sí, a través del proyector (pide 1,500+ lm) |
| Pirámide de 4 caras sobre un monitor | no verificado | Pequeño y tenue; requiere sala oscura | Bajo | Sí, con un monitor HDMI |
| Valerion VisionMaster Pro 2 | 2,099-2,999 USD | El mejor negro en pared (con EBL) | Medio | Sí, por HDMI (recibe 1080p60) |
| Ventilador LED de 65 cm con HDMI | ~1,200 EUR | Flota en el aire, sin marco | Medio a alto | Según el vendedor; 1080p sin confirmar |
| Looking Glass HLD 16" | 2,000 USD + importación | Muy buen "holograma en caja" | Alto (pide fondo blanco) | Sí, pero no con tu fondo negro actual |

## Económico: Pepper's ghost de escritorio (~100-140 USD)

Lista de compras:

- Un monitor portátil de 15.6" 1080p IPS con entrada mini-HDMI. En Mercado Libre había uno a 1,198 MXN (Xataka, junio 2025; el precio puede haber cambiado). Fíjate si trae el cable mini-HDMI a HDMI. Aliméntalo con su propio cargador USB-C y no dependas del puerto de la laptop.
- El panel que va a 45°. De mejor a más barato:
  - Vidrio de teleprompter beam-splitter 70/30: refleja ~30% y deja pasar ~70%. El tipo Neewer aparece entre 30 y 52 USD en resultados de búsqueda (no verificado; búscalo en Amazon o Mercado Libre).
  - Acrílico espejo "see-through" (Plaskolite See-Thru Mirror): deja pasar solo 5-20%, así que refleja más y a través se ve más oscuro. No verifiqué su precio en tamaños chicos.
  - Acrílico o policarbonato transparente común: lo más barato, pero refleja poco. Sirve para probar. El vidrio se mantiene más plano.
- Tela o cartulina negra mate para el fondo y los costados, y un marco de MDF o cartón.

Medidas: con el monitor acostado y su lado corto (~19 cm) hacia ti, el vidrio debe medir ~35 cm de ancho y ~28 cm de largo en la parte inclinada. Para un avatar de cuerpo entero, gira el monitor para que el lado largo (~35 cm) quede hacia ti; entonces el vidrio queda de ~20 x 49 cm. Según las guías (Hackaday), el avatar no puede ser más alto que el vidrio, y el lado de la pantalla debe coincidir con la base del vidrio.

Ubicación:

- Monitor acostado con la pantalla hacia arriba y el vidrio encima a 45°, con el borde superior inclinado hacia ti. Prueba el ángulo con la mano antes de fijarlo.
- Pon el brillo del monitor al máximo y trabaja en una sala con poca luz, sin lámparas detrás de ti que se reflejen en el vidrio.
- Coloca tela negra detrás y a los lados del vidrio. Solo se ve bien de frente.
- El monitor es LCD y su negro brilla un poco, así que puede reflejarse un rectángulo muy tenue. La pantalla de la laptop sirve para una prueba rápida, pero no se puede acostar.

Software y calibración:

1. Activa Extender, pasa Chrome a la pantalla 2 y presiona F11.
2. Elige el modo `pepper`, que ya refleja la imagen.
3. Si el avatar se ve de cabeza o volteado, cambia mirror H o mirror V, o rota 180°. Con el monitor girado, usa rotación 90°.
4. Usa `scale` y `offset` para que el avatar quede dentro del vidrio. El corner-pin casi no hace falta aquí.
5. Para el tinte, prueba `cyan` si quieres un look sci-fi o `natural` para los colores originales.

**Prueba barata del efecto del reel: HY300 Pro (~691 MXN).** Se vende mucho en Mercado Libre (MX, CO, AR, CL, PE) y en AliExpress, y cada vendedor publica especificaciones distintas. La versión Magcubic es 720p nativa, con 260 lm ANSI y relación de proyección de 0.9:1 (~1.8 m de distancia para una imagen de 2 m de ancho). El "4K" o los "12,000 lúmenes" de las publicaciones son marketing. Un reseñista midió ~54 dBA de cerca, lo que es mucho ruido con el micrófono escuchando. Úsalo solo para validar el flujo (modo `single` y corner-pin, con el auto keystone apagado) y cuenta con que se verá el rectángulo gris.

## Mejor relación efecto/precio: XGIMI MoGo 4 en la pared, con film opcional

No pude averiguar qué equipo usa el creador del reel. Ese efecto es mapeo de proyección común: un proyector, corner-pin y un render sobre fondo negro, que es justo lo que ya hace tu software.

Lista de compras:

- **XGIMI MoGo 4** (el normal, no la versión Laser): DLP, 1080p nativo, relación 1.2:1 y 1 HDMI. Cuesta 399 USD en Amazon EE. UU. (27/10/2026; precio de lista 499). No encontré el precio en Latinoamérica: Walmart México a 11,179 MXN solo apareció en un resultado de búsqueda, sin verificar.
- Un cable HDMI de 2-3 m.
- Pared mate oscura o tela negra mate detrás de la zona donde va el avatar.
- Opcional, para que flote: una lámina de acrílico con film holográfico de retroproyección. El film IntegraFX (88% de transmisión, ganancia 5.0, 59 USD por pie lineal) está descontinuado. Los precios de otros vendedores no están verificados y la calidad varía mucho; pide una muestra chica primero.

El rectángulo gris: ningún proyector da negro puro, así que el "negro" se ve gris oscuro en la pared, y más en una sala oscura. Para reducirlo, usa una pared negra mate, achica la imagen con `scale` y `offset` para iluminar solo al avatar, baja el brillo y prefiere DLP antes que LCD. El film lo reduce, pero no lo elimina.

Ubicación:

- Distancia con 1.2:1: 1.2 m para una imagen de 1 m de ancho y 2.4 m para una de 2 m.
- Ruido: usa el modo **Standard**, que mide 31-32 dBA y da ~260 lm. El modo Performance llega a ~400 lm, pero mide 48-52 dBA, demasiado cerca de un micrófono. Pon el proyector lejos del micrófono.
- Para alinearlo con tu monitor como en el reel, proyecta sobre la pared justo detrás del monitor.
- Con film: pon el proyector detrás del acrílico o en ángulo desde arriba o abajo, en una sala oscura. IntegraFX dice que ~100 lm pueden bastar a corta distancia.

Software y calibración:

1. En el proyector, activa **Game Mode**: se midieron 22.1 ms, contra 44.8 ms con solo PC Mode. Game Mode apaga el auto keystone, así que deja el keystone del proyector en cero; la corrección la hace tu software.
2. Elige el modo `single`.
3. Abre la calibración con la cuadrícula de prueba y mueve las 4 esquinas hasta que la cuadrícula se vea recta.
4. Si proyectas por detrás del film, activa mirror H. Si el proyector está colgado de cabeza, rota 180°.
5. Ajusta `scale` y `offset` para iluminar solo la zona del avatar, baja `brightness` si se nota el gris y elige el tinte que te guste.

Alternativa más barata, si la encuentras: **Wanbo T2 Max New**. Es LCD 1080p nativo, con 450 lm, relación 1.2:1, keystone solo vertical (el horizontal lo corriges en el software) y ~30 dBA medidos en reposo. Su precio iba de 219 a 278 USD. Se descontinuó en septiembre de 2026, así que el stock es incierto, y su contraste no está publicado.

## Aspiracional

**Valerion VisionMaster Pro 2**, de 2,999 USD de lista; algunas ofertas de 2,099-2,399 USD solo aparecieron en resultados de búsqueda. Funciona hoy con el modo `single`, sin cambiar nada del software.

- Lista de compras: el proyector, un cable HDMI y una pared o cortina negra mate.
- Por qué: tiene el mejor negro en pared de esta lista. Su contraste nativo medido es ~1,733:1 y sube a 9,700-14,900:1 con EBL, así que el rectángulo gris se nota mucho menos.
- Limitaciones: EBL cambia un poco el color y ajusta el brillo despacio entre escenas oscuras y claras (si molesta, apágalo). Mide 34-35 dBA a ~1 m y tiene 35 ms de latencia a 1080p60. Además, su 4K se desperdicia, porque la laptop solo le manda 1080p60.
- Calibración y ubicación: igual que con el MoGo 4. Su zoom óptico y su desplazamiento de imagen facilitan acomodarlo.

Otras opciones aspiracionales, con condiciones:

- **Ventilador LED de 65 cm con HDMI** (HOLOFAN a 1,200.98 EUR, o AIHOLO). Es la única opción que flota de verdad en el aire y recibe video en vivo; usa el modo `fan`. Antes de pagar, pregúntale al vendedor si acepta 1080p60 por HDMI 1.4, cuánta latencia tiene y cuánto ruido hace con la cubierta. La cubierta se vende aparte y las aspas giran expuestas. No hay reseñas independientes y la latencia "cero" es marketing. Se envía desde California, así que suma la importación.
- **Looking Glass HLD 16"** (2,000 USD; envío gratis solo en EE. UU.). Recibe 1080x1920 vertical por HDMI, algo que tu puerto sí entrega. El problema es que el contenido debe ir sobre fondo blanco o liso (funciona como un "multiply", donde el blanco es invisible), así que tu avatar sobre negro no flotaría. Para apps en tiempo real recomiendan una RTX 3060 o un M1, y su documentación solo cubre Unity y Unreal. No lo compres hasta que el software tenga un modo de fondo blanco.
- **LG 55EW5P-M**, OLED transparente: 17,333 USD, 1080p por HDMI, y el negro es transparente. La página dice "Notify Me When Available", así que puede no haber stock. Es solo un sueño.

## Qué evitar

- **Ventiladores LED baratos de 42-45 cm** (~675 MXN en Mercado Libre): las publicaciones revisadas usan Wi-Fi, app o tarjeta SD, no HDMI. Solo reproducen archivos y no muestran tu avatar en vivo (no lo verifiqué a fondo). Lo mismo parece aplicar a los ventiladores de PC Coolify HOLO, que se cargan por app (no verificado).
- **Looking Glass Go, 16" y 27"**: piden señal 4K (el Go por USB-C, el 16" por HDMI 2.0 a 3840x2160, el 27" a 5120x2880), y tu HDMI 1.4 da 1080p. El Go además pide como mínimo una RTX 2060.
- **Looking Glass Musubi**: su FAQ dice que no funciona como pantalla secundaria.
- **Vitrinas con LCD transparente**: ahí el negro tapa la vista y el blanco es lo transparente, justo lo contrario de tu render.
- **Dispositivos de compañero IA** (Razer AVA, Dipal D1, Napster View, Imagix, CODE27, Gatebox3): usan sus propios personajes y ninguno documenta una entrada de video desde el PC. Razer AVA no tiene precio todavía (pide un depósito de 20 USD, su acceso anticipado es para inicios de 2027) y no tiene SDK.
- **Mini proyectores con "4K" o "12,000 lúmenes"**: es marketing. La mayoría de los HY300 son 720p nativos.
- **Proyectores de lámpara muy brillantes**, como el Epson Home Cinema 1080 (3,400 lm, 3LCD, descontinuado en junio de 2026): más luz hace más visible el rectángulo gris.
- **Wanbo Mozart 1**: es LCD, no DLP; su contraste de 3000:1 no está medido y se descontinuó en febrero de 2026.
- **Holo-gauze con un mini proyector**: el vendedor de Alibaba sugiere proyectores de 1,500-1,950 lm y la vende en tamaños de escenario (de 3x5 m para arriba). Con 260-450 lm se ve oscura, y la luz que la atraviesa pega en la pared y duplica la imagen.
- **Holobox (desde 4,500 EUR) y Proto**: son equipos para empresas, sin entrada de PC confirmada.
- **Miracast o DisplayLink como ruta principal**: agregan latencia. Usa el cable HDMI.

## Fuentes

- https://www.dell.com/support/manuals/en-us/inspiron-15-3525-laptop/inspiron15_3525_ss/external-ports?guid=guid-4c4cc1ba-66a4-45f0-8dfc-6013a624ddc0&lang=en-us
- https://www.dell.com/community/Inspiron/How-many-monitors-possible-Inspiron-3525/td-p/8341363/jump-to/first-unread-message
- https://blog.kowatek.com/?p=5588
- https://plugable.com/products/usbc-6950-hdmi
- https://hackaday.io/project/176011-diy-hologram-pyramid-and-peppers-ghost
- https://www.twowaymirrors.com/peppers-ghost-illusion
- https://plaskolite.com/catalog/see-thru-mirror-acrylic/
- https://www.xataka.com.mx/seleccion/este-monitor-portatil-esta-barato-que-mayoria-tiktok-shop-apenas-1-198pesos-mercado-libre
- https://www.macworld.com/article/672385/how-to-make-an-iphone-hologram-projector.html
- https://www.projectorcentral.com/xgimi-mogo-4-1080p-smart-portable-projector-review.htm
- https://www.androidauthority.com/deal-xgimi-mogo-4-portable-projector-3728743/
- https://www.projectorreviews.com/articles-guides/projector-black-levels-and-contrast/
- https://www.integraf.com/shop/holographic-rear-projection-screen-film
- https://blair-neal.gitbook.io/survey-of-alternative-displays/techniques/projection-on-static-material
- https://www.projectorcentral.com/wanbo-t2_max.htm
- https://hwbusters.com/gadgets/wanbo-t2-max-new-projector-review/6/
- https://www.notebookcheck.net/Wanbo-T2-Max-New-launches-as-tiny-projector-with-upgraded-brightness-and-AI-Auto-Focus.736386.0.html
- https://frontum.co.uk/projectors/magcubic-hy300-pro
- https://www.elimparcial.com/dinero/2026/04/02/mercado-libre-lanza-oferta-en-el-mini-proyector-hy300-pro-con-android-11-y-12000-lumenes-permitiendo-crear-un-cine-portatil-de-hasta-300-pulgadas-con-aplicaciones-de-streaming-integradas/
- https://www.alibaba.com/product-introduction/Holographic-Mesh-Projection-Screen-Holo-Gauze_62217785429.html
- https://www.gerriets.com/uk/special-3d-projection-gauze-holo-gauze
- https://www.projectorcentral.com/valerion-visionmaster-pro-2-projector-review.htm
- https://www.projectorcentral.com/wanbo-mozart_1.htm
- https://www.projectorcentral.com/Epson-Home_Cinema_1080.htm
- https://holofanco.com/collections/holofan/products/holofan-hdmi
- https://aiholofan.com/product/hdmi-65cm-holographic-fan/
- https://checkout.lookingglassfactory.com/products/hld-displays-early-access
- https://hlddocs.lookingglassfactory.com/content-pipelines/creating-real-time-apps
- https://hlddocs.lookingglassfactory.com/content-pipelines/creating-with-video-editors/preparing-content
- https://lfdocs.lookingglassfactory.com/getting-started/looking-glass-go/standalone-and-desktop-modes
- https://checkout.lookingglassfactory.com/products/looking-glass-go
- https://looking-glass.helpscoutdocs.com/article/305-what-computer-do-i-need-to-use-a-looking-glass
- https://checkout.lookingglassfactory.com/products/musubi
- https://www.lg.com/us/business/digital-signage/lg-55ew5p-m
- https://www.klmultimedia.com/Transparent-LCD-Display.html
- https://www.elimparcial.com/dinero/2026/06/29/el-proyector-holografico-ventilador-3d-fnbrli-baja-a-675-mxn-en-mercado-libre-ofreciendo-a-los-pequenos-negocios-una-alternativa-de-publicidad-con-46-de-descuento-que-promete-elevar-las-ventas/
- https://www.razer.com/concepts/project-ava
- https://www.kicktraq.com/projects/dipal-d1/dipal-d1-worlds-first-curved-screen-3d-ai-character-pod/
- https://hypebeast.com/2025/10/napster-view-brings-3d-ai-companions-to-mac-99-now-available
- https://www.prnewswire.com/news-releases/imagix-the-worlds-first-holographic-companion-is-available-now-at-best-buy-302602811.html
- https://markets.financialcontent.com/pennwell.elp/article/getnews-2025-6-23-code27-ai-companion-exceeds-crowdfunding-expectations-ignites-industry-buzz
- https://www.moguravr.com/gatebox3-kickstarter-crowdfunding-announcement-2026/
- https://www.holoconnects.com/pricing/
