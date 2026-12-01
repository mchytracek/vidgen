# ComfyUI-Workflows

Offizielle ComfyUI-Vorlagen (per `comfy templates fetch` geholt), im UI-Format.
`comfy-cli` (und damit `comfy-mcp`) setzt Werte über **Slot-Adressen**
(`<node-id>.<feld>`, in Subgraphen `<subgraph-id>/<node-id>.<feld>`).
Aktuelle Slots jederzeit nachsehen: MCP `list_workflow_slots` bzw.
`comfy --json workflow slots <datei>`.

Status geprüft am 2026-11-09 mit `comfy validate --input <object_info.json>` (comfy-cli 1.13, `scripts/doctor.sh`).

## `image_z_image_turbo.json` – Text → Bild ✅ lauffähig

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `57.text` | Prompt | – |
| `57.width` / `57.height` | Auflösung | 1024 / 1024 → für 16:9 **1344×768**, 9:16 **768×1344** |
| `57.seed` | Seed | 0 |
| `57.steps` | Schritte | 8 (Turbo: 8 reicht) |
| `9.filename_prefix` | Ausgabename | `z-image-turbo` |

## `image_qwen_2_1_turbo_edit.json` / `image_qwen_2_1_turbo_edit_ref.json` – Bild bearbeiten ✅ lauffähig

Qwen Image 2.1 Turbo Edit (Gallery-Vorlage `image_qwen_2_1_turbo_image_edit`, geprüft 2026-11-13 auf
ComfyUI v0.43). Einsatz: **wiederkehrende Figur** – Foto einer Person → Figur im Videostil
(`_edit`, 1 Bild, `tools/character.py`) und Figur in jedes Szenenbild einsetzen
(`_edit_ref`, Bild 1 = Szenenbild aus Z-Image, Bild 2 = Referenzfigur, `tools/comfy_assets.py`).
Im Prompt heißen die Bilder `<image1>`, `<image2>`.

Modelle: `qwen_image_2.1_turbo_int8_convrot.safetensors` (diffusion_models),
`qwen3vl_8b_bf16.safetensors` (text_encoders, 17,5 GB, [Comfy-Org/Qwen3-VL](https://huggingface.co/Comfy-Org/Qwen3-VL); int8 lief auf dem Mac nur auf der CPU und hing), `qwen_image_2.1_vae_bf16.safetensors` (vae).

Gegenüber der Gallery-Vorlage gepatcht:
- Prompt-Link geht direkt vom Subgraph-Eingang an `TextEncodeQwenImage21` (Link 743). Die Vorlage
  führt ihn über einen `PreviewAny`-Node, der den Text erst in neueren ComfyUI-Versionen
  durchreicht – sonst kommt der Prompt **leer** an und das Modell gibt nur das Eingangsbild
  (bzw. freigestellt mit lila Hintergrund) zurück.
- Prompt-Enhancer (Qwen 3.5 9B) bleibt aus (`459.switch_1=false`); sein Lader zeigt auf das ohnehin
  nötige `qwen3vl_8b`, damit kein Zusatzmodell gebraucht wird.
- `_edit_ref`: zweiter `LoadImage` (Node 600) auf `images.image_2`. ImageCompare/Notizen entfernt.

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `459.prompt` | Anweisung (englisch, `<image1>`/`<image2>`) | – |
| `459.switch` | `true` = Ausgabegröße aus width/height; `false` = Größe von Bild 1 übernehmen (Vorlage) | false → die Tools setzen **true** |
| `459.width` / `459.height` | Ausgabegröße (nur bei `459.switch=true`) | 1024 / 1024 → 16:9 **1344×768** |
| `459.seed` | Seed | – |
| `470.image` | Bild 1 (Dateiname in `input/`) | `example.png` |
| `600.image` | Bild 2 / Referenz (nur `_edit_ref`) | `example.png` |
| `461.filename_prefix` | Ausgabename | `Qwen_image_2.1` |

**Mehrere Figuren:** `tools/comfy_assets.py` erzeugt aus `_edit_ref` zur Laufzeit eine Arbeitskopie
mit weiteren `LoadImage`-Nodes an `images.image_3` … `image_10` (Slots `601.image`, `602.image` …;
max. 9 Figuren). Die Vorlage selbst bleibt bei zwei Bildern.

**Mac (MPS):** Text-Encoder `qwen3vl_8b_bf16` statt int8 (int8 hing in der CPU-Dequantisierung) und
ComfyUI mit `--gpu-only` starten, sonst läuft der Text-Encoder auf der CPU. Eingabebilder ≤ 1536 px
(die Tools verkleinern automatisch) – ein 12-MP-Foto mit `switch=false` dauerte ~16 min.

Tipps: kleine Handyfotos vorher auf ≥ 1024 px hochskalieren (macht `tools/character.py`). Beim Figurentausch Mimik/Handlung
und abweichende Kleidung ausdrücklich nennen – sonst übernimmt Qwen den neutralen Ausdruck und
die Kleidung der Referenz (z. B. Imkeranzug wird zum Hemd).

## `video_ltx2_3_i2v.json` – Bild → Video ✅ lauffähig

Eingabebild muss vorher per `upload_file` in ComfyUIs `input/` liegen.
**LTX-2.3 blendet die letzten ~2 s jedes Clips nach Schwarz ab** – `comfy_assets.py` erzeugt
Clips deshalb 3 s länger als die Szene (max. 10 s) und setzt bei längeren Szenen
`visual.props.playbackRate`.

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `269.image` | Eingabebild (Dateiname in `input/`) | – |
| `320.value` | Prompt (Bewegung + Kamera) | – |
| `320.value_1` | prompt_enhance (Gemma erweitert den Prompt) | false |
| `320.value_2` / `320.value_3` | Breite / Höhe | 1280 / 720 |
| `320.value_4` | Dauer in Sekunden | 5 |
| `320.value_5` | fps | 25 |
| `320.noise_seed` | Seed | – |
| `75.filename_prefix` | Ausgabename | `video/LTX_2.3_i2v` |

## `video_ltx2_3_t2v.json` – Text → Video ✅ lauffähig

**Achtung: andere Slot-Namen als i2v!**

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `267.value` | Prompt | – |
| `267.value_5` | prompt_enhance | true |
| `267.value_2` / `267.value_3` | Breite / Höhe | 1280 / 720 |
| `267.value_4` | Dauer in Sekunden | 5 |
| `267.value_1` | fps | 25 |
| `267.noise_seed` | Seed | – |
| `75.filename_prefix` | Ausgabename | `video/LTX_2.3_t2v` |

## `audio-chatterbox_tts_multilingual.json` – Text → Sprache ✅ lauffähig

Benötigt den Custom Node `FL_ChatterboxMultilingualTTS` (Paket *ComfyUI_Fill-ChatterBox*).
Installation: MCP `install_node` (fragt nach) oder ComfyUI-Manager; Modelle lädt der
Node beim ersten Lauf selbst. Danach Slots prüfen – erwartet:

| Slot | Bedeutung |
|------|-----------|
| `2.audio` | Referenzstimme (Datei in `input/`, 10–20 s sauberes Sprachsample) |
| `1.text` | Sprechtext |
| `1.language` | z. B. `German (de)` |
| `1.seed` | Seed (für reproduzierbare Takes fixieren) |
| `3.filename_prefix` | Ausgabename |

## `audio_ace_step1_5_xl_turbo.json` – Musik ✅ lauffähig

Modelle installiert (geprüft 2026-11-08, Größen = Hugging Face). Benötigt `acestep_v1.5_xl_turbo_bf16.safetensors`, `ace_1.5_vae.safetensors`,
`qwen_0.6b_ace15.safetensors`, `qwen_4b_ace15.safetensors`
(Hugging Face: `Comfy-Org/ace_step_1.5_ComfyUI_files`, Download per MCP `download_model`).

| Slot | Bedeutung |
|------|-----------|
| `94.tags` | Stil-Tags, z. B. `ambient corporate, soft piano, warm pads, 90 BPM, instrumental` |
| `94.lyrics` | `[instrumental]` für Hintergrundmusik |
| `94.bpm`, `94.keyscale`, `94.language` | Tempo, Tonart, Sprache |
| `98.seconds`, `94.duration` | Dauer in Sekunden – **beide** setzen. `99` ist ein reiner UI-Primitive (speist beide im Editor), comfy-cli ≥ 1.13 lehnt Slots darauf ab |
| `109.value` | Seed |
| `111.filename_prefix` | Ausgabename |

## Musikvideo-Workflows (gebaut mit `scripts/build-musicvideo-workflows.py`)

Aus den offiziellen Vorlagen abgeleitet, fp8-Lader auf bf16/fp16 umgestellt (Mac: fp8 lädt auf MPS nicht);
Wan Animate bleibt int8 – mit bf16 (32,8 GB) + Text-Encoder + Pose-Cache lief der Mac (96 GB) in den Swap.
Modelle: `scripts/models-musicvideo.sh --all`. ComfyUI mit `--gpu-only` starten. Neu bauen, wenn
Comfy-Org die Vorlagen ändert: `python3 scripts/build-musicvideo-workflows.py`.
Vor dem ersten Lauf prüfen: `python3 tools/_common.py comfy validate --workflow comfy/workflows/<datei>` und
`python3 tools/_common.py comfy workflow slots comfy/workflows/<datei>` (Slot-Namen unten gegenprüfen).

### `video_infinitetalk_lipsync.json` – Lip-Sync (Bild + Gesang/Sprache → Video)

InfiniteTalk (Wan 2.1 I2V 14B 480p + Patch *single*), **ein** Sprecher, **ein** Segment.
Das Audio wird ab Sekunde 0 benutzt → vorher auf den Szenenausschnitt schneiden
(`ffmpeg -ss <start> -t <dauer> -i song.wav seg.wav`), am besten nur die Gesangsspur
(Stems trennen, z. B. mit Demucs) – Instrumente stören die Mundbewegung.

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `32.image` | Startbild/Figur (Datei in `input/`) | – |
| `24.audio` | Audio (Datei in `input/`) | – |
| `188.text` | Prompt (Kamera/Stimmung, englisch) | – |
| `188.length` | Frames (25 fps, 4n+1: 81 ≈ 3,2 s) | 81 |
| `188.audio_scale` | Stärke der Audio-Steuerung | 1 |
| `188.noise_seed` | Seed | – |
| `149.value` / `150.value` | Breite / Höhe (Vielfache von 16) – **Seitenverhältnis wie das Bild**, sonst wird mittig beschnitten (Mund ggf. außerhalb) | 832 / 480 |
| `162.filename_prefix` | Ausgabename | `video/vidgen_lipsync` |

✅ getestet 2026-12-01 (Mac Studio, 96 GB): 81 Frames 480×832 in ~10 min.

**Längere Passagen:** `video_infinitetalk_lipsync_extend.json` – gleiche Slots plus `400.file`
(bisheriges Video in `input/`). InfiniteTalk nimmt dessen letzte 9 Frames als Bewegungskontext und
liest das Audio ab Frame `len(previous) − 9`; das Audio bleibt also die ganze Passage ab Szenenbeginn.
Die ersten 9 Frames jedes Folgesegments wiederholen das Ende und werden beim Zusammensetzen
verworfen. `tools/comfy_assets.py` erledigt das für Szenen mit `visual.lipsync` automatisch.

### `video_wan_animate2_motion.json` – Motion Transfer (Figur + Tanzvideo → Video)

⚠ **Läuft auf Apple Silicon derzeit nicht** (Stand 2026-12-01, ComfyUI 0.47): schon bei 33 Frames
30–60 GB Swap, kein einziger Sampling-Schritt – unabhängig von bf16/int8 und Pose-Cache. Auf
CUDA-Rechnern nutzbar.

Wan Animate 2 Distilled (**int8**, 10 Steps LCM), ein Durchgang. Resize im Subgraph auf `bilinear` statt `area` (MPS). Die Tonspur des Bewegungsvideos wird
übernommen. Keine Posen-Vorverarbeitung nötig.

| Slot | Bedeutung | Default |
|------|-----------|---------|
| `189.image` | Referenzfigur (z. B. `assets/images/character_vivi.png`, hochgeladen) | – |
| `240.file` | Bewegungsvideo (Datei in `input/`) | – |
| `605.value` | Figur + Hintergrund („Character appearance description: … Background description: …“) | – |
| `604.value` | Beschreibung der Bewegung im Video | – |
| `261.length` | Frames (81 ≈ 2,7 s bei 30 fps) | 81 |
| `261.resize_type.width` / `261.resize_type.height_1` | Ausgabegröße | 482 / 854 (hochkant) |
| `261.pose_strength_1` / `261.reference_image_strength_1` | Gewichtung Bewegung / Figur | 1 / 1 |
| `261.noise_seed` | Seed | – |
| `246.filename_prefix` | Ausgabename | `video/vidgen_animate` |

Pose-Cache (`261.device_1`=gpu, `261.dtype_1`=default) halbiert die Rechenzeit, braucht aber ~12 GB RAM (480×832, 81 Frames). Auf dem Mac (96 GB, Text-Encoder bleibt mit `--gpu-only` geladen) `261.dtype_1=int8` (~6 GB) oder `int4` setzen – gemessen lag ein Lauf mit `default` bei > 110 GB Prozessspeicher.

### `image_birefnet_rmbg.json` – Freistellen (Bild → RGBA-PNG)

BiRefNet, in ComfyUI eingebaut (`models/background_removal/birefnet.safetensors`).

| Slot | Bedeutung |
|------|-----------|
| `17.image` | Eingabebild (Datei in `input/`) |
| `18.filename_prefix` | Ausgabename (Default `vidgen_rmbg`) |

✅ getestet 2026-12-01. In vidgen: `visual.cutout: true` → `assets.cutout`.

Video freistellen: ComfyUI-RMBG (`VRMBG`, SAM 2) – noch kein vidgen-Workflow.

## Neue Workflows hinzufügen

1. `search_templates` / `fetch_template` (MCP) oder eigenen Workflow aus der ComfyUI-Oberfläche exportieren.
2. Hier ablegen, `validate_workflow` laufen lassen, Slot-Tabelle oben ergänzen.
3. In `tools/comfy_assets.py` (`WORKFLOWS`) die Slot-Zuordnung eintragen.
