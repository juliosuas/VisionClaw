# Modo galería: VisionClaw + Meta Ray-Ban para vender arte

Rama: `gallery-mode` (sobre `upstream/main` = Intent-Lab/VisionClaw 3f39807, SDK de Meta DAT 0.9). Solo local, nada subido.

## Qué hace

Miras una obra con los lentes y preguntas en voz alta. El asistente te contesta **al oído** y pone una **tarjeta con el precio en la pantalla del iPhone**.

- «¿Cuánto cuesta esta?» → reconoce la obra comparando la cámara con tus fotos de referencia → precio, disponibilidad, 1–2 puntos de venta.
- «¿Cuánto cuesta la de la izquierda?» → mira solo ese lado del cuadro.
- «Dame el pitch completo» / «¿quién es el artista?» / «¿qué tienes de menos de 20 mil?» → consulta tu inventario.
- «¿Hasta cuánto puedo bajar?» → te dice el precio mínimo **solo si tú lo preguntas** (nunca sale en la tarjeta de pantalla).
- Si no está seguro de cuál obra es, **no inventa**: lee el código de la cartela en el video o te pregunta.
- Todo precio sale del inventario, nunca de la memoria del modelo.

## Cómo está armado

```
Lentes Meta Ray-Ban ──(SDK DAT 0.9, Bluetooth/Wi-Fi)──> App VisionClaw en el iPhone
       ^ audio (HFP)                                          │ LiveKit (voz + video)
       └────────────────────────────────────────────────  Agente (Python, tu Mac/Ludwig)
                                                           ├─ Gemini Live (voz)
                                                           ├─ identify_artwork  (SIFT: cámara vs fotos)
                                                           └─ lookup_artwork    (inventario JSON)
App ──HTTP──> Gateway (Node, mismo equipo; da el código de acceso y el cuarto de LiveKit)
```

Cambios en el repo: `agent/gallery.py` (nuevo), `agent/main.py` (si existe `GALLERY_DIR`: prompt de vendedor y solo las herramientas de galería), `agent/requirements.txt` (+opencv), `agent/Dockerfile`. **La app de iPhone no se modifica**: no hay que recompilar para cambiar precios.

## Lo que necesitas tener (yo no puedo crearlo por ti)

| Qué | Para qué |
|---|---|
| Mac con Xcode + tu iPhone (modo desarrollador) + lentes con **Developer Mode** (Meta AI → Ajustes → Info de la app → toca 5 veces la versión → activa) | compilar y correr la app |
| Proyecto de **LiveKit Cloud** (el plan gratis alcanza) → `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | el cuarto de voz/video entre iPhone y agente |
| **Llave de Gemini** (`GOOGLE_API_KEY`) | la voz y la visión |
| Un equipo encendido todo el domingo donde corran gateway + agente (tu Mac o Ludwig) y el iPhone con **Tailscale** | que la app lo alcance desde la galería |
| **Tu inventario** (CSV) + **una foto por obra** | el contexto |

Las llaves las pegas tú en `gallery/.env.galeria` en tu equipo. No me las mandes por chat. Costo: Gemini Live cobra por minuto de uso con tu llave; LiveKit gratis en el plan base; el reconocimiento de obras corre en tu equipo (sin costo).

## Paso 1 · Inventario (hoy, ~30–60 min)

1. Copia `gallery/inventario/inventario_plantilla.csv` a `gallery/inventario/inventario.csv` (o llena una hoja de Google/Excel con estas columnas y expórtala a CSV UTF-8). Mira `inventario_ejemplo.csv` para ver cómo se llena.
2. Columnas: `id`, `placard_code` (el código impreso en la cartela), `title`, `artist`, `year`, `medium`, `size_cm`, `price_mxn`, `availability` (disponible / apartada / vendida), `story` (puntos de venta separados por `|`), `artist_bio`, `photo` (nombre del archivo), `location`, `min_price_mxn` (privado), `private_notes` (privado), `visual_description` (opcional: «óleo rojo con un caballo»).
   Obligatorias: id, title, artist, price_mxn.
3. Fotos en `gallery/inventario/fotos/`: **una por obra, de frente, bien iluminada, sin reflejos, la obra ocupando todo el cuadro**, con el mismo nombre que pusiste en `photo`. Del celular sirve (se reducen solas).
4. Valida y construye:
   ```bash
   pip3 install pillow
   python3 gallery/tools/build_inventory.py --csv gallery/inventario/inventario.csv \
       --photos gallery/inventario/fotos --gallery-name "NOMBRE DE LA GALERÍA" \
       --notes "ej. entrega gratis en CDMX; aceptamos transferencia"
   ```
   Si hay errores (precio mal escrito, id repetido, foto faltante) te los dice y **no escribe nada**. Genera `gallery/data/`.
5. Imprime o pega en cada cartela un **código grande y legible** igual a `placard_code` (ej. «A-12»). Es el plan B cuando el reconocimiento visual dude.

## Paso 2 · Arrancar el servidor (en tu Mac o en Ludwig)

```bash
cd VisionClaw        # rama gallery-mode
cp gallery/env.galeria.example gallery/.env.galeria
# edita gallery/.env.galeria: LiveKit x3, GOOGLE_API_KEY, GATEWAY_TOKENS=<secreto-largo>:julio,
# GATEWAY_SERVICE_TOKEN=<otro secreto>, GALLERY_DIR=./gallery/data
gallery/run_local.sh
```
Necesita Node 20+ y Python 3.12. La primera vez instala dependencias (varios minutos). Deja esa terminal abierta. Para probar primero con los datos de EJEMPLO deja `GALLERY_DIR=./gallery/data_ejemplo`.

## Paso 3 · App en el iPhone

1. `cd samples/CameraAccess && cp CameraAccess/Secrets.swift.example CameraAccess/Secrets.swift`, abre `CameraAccess.xcodeproj`, elige tu iPhone, **Cmd+R**. (Mismo proceso que ya usaste; el SDK es el 0.9 del repo.)
2. Primera pantalla (código de acceso): abre **«Using your own gateway?»** → URL `http://<IP-Tailscale-de-tu-equipo>:8788` (en el equipo: `tailscale ip -4`) y como código el secreto de `GATEWAY_TOKENS` (lo que va **antes** de los dos puntos).
3. Ajustes de la app: fuente de cámara = **Glasses** (o iPhone para ensayar sin lentes), motor = **Gemini**.
4. Conecta los lentes como en Talent Land (Meta AI abierta, lentes puestos y desdoblados), inicia la llamada.

## Paso 4 · Guion de prueba (con el inventario de EJEMPLO, esta tarde)

1. «¿Qué ves?» (el asistente debe decir que es la galería de ejemplo).
2. Mira una foto impresa/pantalla de EJ-07 → «¿Cuánto cuesta esta?» → `$12,900 MXN`, disponible, tarjeta en pantalla.
3. Mira dos obras → «¿Y la de la izquierda?».
4. «¿Qué tienes de menos de 15 mil?» → EJ-04, EJ-08, EJ-07.
5. «Dame el pitch completo de Ámbar» / «¿hasta cuánto puedo bajar en esa?» (debe darte `$20,000 MXN` solo a ti).
6. «¿Cuánto cuesta el Picasso?» → «no lo tengo registrado».
7. Obra VENDIDA (EJ-05) → debe decirlo y ofrecer otra.

Con el **inventario real** repite 2–7 con 5 obras tuyas antes de ir a la galería.

## El domingo

- Corre `gallery/run_local.sh` con el equipo conectado a internet y Tailscale activo en el iPhone. Ensaya 10 minutos antes de abrir.
- Cambio de precio o de estado (se vendió una): edita el CSV, corre `build_inventory.py`, **reinicia `run_local.sh`** (≈10 s). No se recompila la app.
- **Los lentes hablan abierto**: los compradores pueden oírte a ti y, bajito, al asistente. Volumen bajo; el precio mínimo solo si no hay nadie cerca.
- Acércate: la obra debe llenar buena parte de la vista (≈1–2 m). Con luz tipo galería funciona mejor que con contraluz.
- Lentes con poca batería = pierdes video. Cárgalos al 100 %.

## Qué se probó y qué NO

**Probado en la caja (Linux), 33 pruebas automáticas:** `python3 -m pytest gallery/tests` con el venv del agente. Cubre el inventario (códigos, acentos, filtros, vendida/apartada, precio inexistente), el validador de CSV, que el precio mínimo **nunca** salga en la tarjeta ni en el prompt, el reconocimiento SIFT con cuadros sintéticos (pared + marco + rotación + brillo + desenfoque; en 24 cuadros de una obra: 0 errores, 19 aciertos y 5 «confianza baja» → cae a la cartela; lado izquierdo/derecho; pared vacía y obra ajena no se afirman), y las herramientas reales del agente con el SDK de LiveKit (cuadro I420 → `identify_artwork` → tarjeta `vc.ui`). Salida de ejemplo: `python3 gallery/tools/simulate_demo.py`. El gateway arrancó sin llave de Anthropic y emitió el token de LiveKit (con llaves falsas).

**NO se pudo probar aquí (solo con tu iPhone/lentes/llaves):**
- Voz real con Gemini Live (que obedezca el guion, la latencia, que hable bajo).
- Cuadros reales de los lentes (720×1280) con TUS obras: los umbrales de confianza (`assess()` en `agent/gallery.py`) están sin afinar; el agente registra `gallery identify ... inliers=... confidence=...` para ajustarlos. Las imágenes de ejemplo son sintéticas y lisas; las pinturas reales tienen más textura (suele ayudar).
- La app 0.9 contra tus lentes, Tailscale, LiveKit Cloud y `run_local.sh` de punta a punta (solo se comprobó sintaxis y arranque del gateway).
- Audio por los lentes (HFP) y la tarjeta en pantalla.

## Plan B si algo falla el domingo

1. Sin reconocimiento visual → di el código de la cartela: «cuánto cuesta la A-12» (funciona sin cámara).
2. Sin lentes → modo cámara del iPhone (misma app, mismo agente).
3. Sin red/servidor → hoja impresa del inventario (`inventario.csv` impreso).

## Rama alternativa (archivada)

`gallery-mode-direct-sdk04`: versión que habla directo con Gemini sin servidor (solo llave de Gemini + Xcode) y reconoce con Apple Vision en el iPhone. Está sobre una base de julio con el SDK DAT **0.4**, que según el historial del repo **no puede transmitir desde lentes con firmware 0.9** (sí funciona con la cámara del iPhone). Úsala solo si montar LiveKit resulta imposible y aceptas demo sin lentes. Sus 17 pruebas en Swift pasan en Linux; el código de iOS (Vision, UI) solo se verificó de sintaxis.


## Catálogo real (Galería Pedro Ávila, PDF «LA MEXICANA»)

El catálogo trae 164 piezas con título, técnica, medidas, año (parcial), precio MXN (+ IVA) y biografía del artista; **no trae disponibilidad, precio mínimo ni notas privadas**.

1. `python3 gallery/tools/extract_catalogo_pedroavila.py --pdf <catalogo.pdf>` genera `gallery/inventario/inventario.csv` y una foto por pieza en `gallery/inventario/fotos/` (ambos fuera de git a propósito: llevan precios).
2. Columnas nuevas: `price_note` («+ IVA; precio por pieza (c/u)») y `catalog_notes` (ediciones, sets, objetos de diseño).
3. **Disponibilidad vacía = «no registrada»**: el asistente no la da por disponible ni por vendida. Llena la columna `availability` (disponible / apartada / vendida) antes del domingo y vuelve a correr `build_inventory.py`.
4. Simulación con el inventario real: `python3 gallery/tools/simulate_real.py` (fotos del catálogo + recorte, rotación, luz, lejanía).
