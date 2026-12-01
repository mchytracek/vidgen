---
name: comfyui
description: Steuert das lokale ComfyUI über den MCP-Server comfy-mcp – Bilder (Z-Image Turbo), Videoclips (LTX-2.3), Sprache (ChatterBox) und Musik (ACE-Step) erzeugen, Jobs überwachen, Ergebnisse abholen und prüfen, Workflows anpassen. Verwenden, wenn Assets für ein Video erzeugt werden, ein ComfyUI-Workflow ausgeführt/angepasst werden soll, oder bei ComfyUI-Fehlern.
---

# ComfyUI über MCP

Alle Werkzeuge kommen vom MCP-Server **`comfy-mcp`** (Comfy-Org, baut auf `comfy-cli`).
Er spricht mit dem ComfyUI, das für dieses Repo konfiguriert ist – Default lokal
`127.0.0.1:8188`, sonst ein anderer Rechner (siehe „Entfernter ComfyUI-Server“ unten).
Workflows und ihre
Slot-Adressen: `comfy/workflows/README.md` – **vor dem ersten Lauf lesen.**

## Standard-Ablauf für ein Asset

1. `server_info` – läuft ComfyUI? (Einmal pro Sitzung.)
2. **Arbeitskopie** anlegen – `set_workflow_slot` schreibt *in place*, die Vorlagen in
   `comfy/workflows/` dürfen nie verändert werden:
   `cp comfy/workflows/image_z_image_turbo.json video/.work/s03_image.json`, dann
   `set_workflow_slot(workflow_path="video/.work/s03_image.json",
   overrides={"57.text": "<prompt>, <style.imagePrompt>", "57.width": 1344, "57.height": 768, "57.seed": 7, "9.filename_prefix": "vidgen/<storyboard.slug>/s03"})`.
3. `run_workflow(workflow_path=<kopie>, wait=true, timeout_seconds=…)`
   – Bild: 60–120 s, LTX-Clip 5 s: **600–1200 s** auf Apple Silicon.
   Bei langen Jobs `wait=false` und später `job(action="watch", prompt_id=…)`.
4. `fetch_outputs(prompt_id, out_dir="video/assets/images")`.
5. **Ansehen:** Bilder mit `Read` öffnen; Videos mit
   `preview_media(media_path=…)` als Kontaktbogen. Passt Stil/Motiv nicht →
   Prompt schärfen oder Seed wechseln, nicht weiterbauen.
6. Pfad ins Storyboard schreiben (`assets.image` / `assets.clip`).

## Batch für ein ganzes Storyboard

```bash
python3 tools/comfy_assets.py                                 # alle fehlenden Assets
python3 tools/comfy_assets.py                 --only s03,s07  # gezielt neu
python3 tools/comfy_assets.py                 --kind image    # nur Bilder
python3 tools/comfy_assets.py                 --reswap        # nur Figurentausch neu
python3 tools/comfy_assets.py                 --dry-run       # nur zeigen, was liefe
```

Das Skript nutzt dieselbe Engine (`comfy` CLI) wie der MCP-Server, wendet
`style.imagePrompt` an, erzeugt für `clip`-Szenen zuerst das Startbild (Z-Image)
und dann den LTX-i2v-Clip, und trägt alle Pfade ins Storyboard ein.
Bei vielen Clips im Hintergrund starten (`run_in_background`).
Es lädt das Storyboard vor jedem Schreiben frisch und ändert nur das jeweilige Asset –
Änderungen am Storyboard während eines langen Laufs gehen also nicht verloren.
`--force` wirkt nur auf die gewählte Art: `--kind clip --force` erneuert nur die Clips
(Startbilder bleiben), `--kind image --force` nur die Bilder; ohne `--kind` alles.

**Clip-Länge:** LTX-2.3 blendet die letzten ~2 s jedes Clips nach Schwarz ab. Clips werden
deshalb 3 s länger als die Szene erzeugt (max. 10 s); ist die Szene länger als ~7,7 s, setzt
das Skript `visual.props.playbackRate` (< 1, `ClipScene` spielt leicht verlangsamt).
Unter 0,85 warnt es – dann die Szene teilen. Eigene Clip-Komponenten müssen
`playbackRate` ebenfalls an `OffthreadVideo` weitergeben.

## Wiederkehrende Figur aus einem Foto

Soll eine echte Person (oder ein Maskottchen) als Figur durch das Video führen, reicht
eine Textbeschreibung nicht: Z-Image trifft keine Ähnlichkeit, und jede Szene variiert.
Stattdessen:

1. `python3 tools/character.py ref images/<foto>.jpg --name <id>` – Qwen Image 2.1 Edit macht aus dem
   Foto 3 Figurvarianten im Stil von `style.imagePrompt` (bzw. `style.characterStyle`);
   Vergleich mit dem Foto: `review/character/<id>/ref_grid.png`. **Ansehen und dem User zeigen**
   (Gate – die Figur prägt das ganze Video). Weitere Seeds/`--waist-up`/`--prompt` bei Bedarf.
   Große Fotos verkleinert das Tool auf ≤ 1536 px (sonst ~16 min pro Variante auf dem Mac).
2. `python3 tools/character.py pick <seed> --name <id> [--label "Tante Birgit"]` →
   `assets/images/character_<id>.png`, `style.characters.<id>`. Für jede weitere Person
   (Vivi, Mari, Gerald …) Schritte 1–2 mit eigener `--name` wiederholen; `character.py list` zeigt alle.
   Ohne `--name`: altes Einzelfeld `style.characterRef` (eine Figur).
3. In jeder Szene mit Figuren `visual.character` setzen – `"vivi"` oder `["vivi", "mari"]`
   bzw. Objekte mit `target`/`action`/`wear` (Skill `storyboard`). Alle Figuren einer Szene
   setzt Qwen in **einem** Durchgang ein (Szenenbild + je Figur ein Referenzbild, max. 9).
   `visual.prompt` beschreibt Set, Handlung und eine ungefähr passende Figur – Z-Image liefert
   den Bildaufbau (`images/<id>_base.png`), Qwen setzt die Referenzfigur ein.
4. `python3 tools/comfy_assets.py --kind image` und die Bilder ansehen. Passt Mimik oder
   Kleidung nicht: `visual.character.action`/`wear` schärfen, `--reswap --only <id>`.

Erst danach Clips erzeugen (ein Figurenwechsel macht alle Clips ungültig).

**Ohne Foto** (erfundene Figur): eine wortgleiche Figurbeschreibung in allen Prompts + gleicher
Seed hält sie erstaunlich stabil; für mehr Konsistenz eine Figur einmal mit Z-Image erzeugen,
als Referenz ablegen (`style.characterRef`) und genauso per `visual.character` einsetzen.

## Modelle & Auflösungen

| Zweck | Workflow | Auflösung | Hinweis |
|-------|----------|-----------|---------|
| Standbild 16:9 | Z-Image Turbo | 1344×768 | 8 Steps; kein Text im Bild anfordern |
| Standbild 9:16 | Z-Image Turbo | 768×1344 | |
| Figur aus Foto / Figurentausch | Qwen Image 2.1 Turbo Edit | 1344×768 | `tools/character.py`, `visual.character` |
| Clip | LTX-2.3 i2v | 1280×720, Szene + 3 s (max. 10 s), 25 fps | aus dem Szenenbild → konsistenter Look; letzte ~2 s abgeblendet |
| Clip ohne Bild | LTX-2.3 t2v | 1280×720 | Slot-Namen weichen ab! |
| Sprache | ChatterBox Multilingual | – | siehe Skill `voiceover` |
| Musik | ACE-Step 1.5 XL Turbo | – | `[instrumental]`, Lautstärke im Mix 0.10–0.18 |

**Musikvideo:** Lip-Sync `visual.lipsync` → InfiniteTalk (`video_infinitetalk_lipsync*.json`, ~10 min je
3 s auf dem Mac, Segmente automatisch), Freistellen `visual.cutout` → BiRefNet (`image_birefnet_rmbg.json`),
beides über `tools/comfy_assets.py` (Skill `storyboard`). Motion Transfer (`video_wan_animate2_motion.json`)
**läuft auf Apple Silicon derzeit nicht** (Swap, kein Fortschritt). Video-Freistellen nur per ComfyUI-RMBG
(VRMBG, SAM 2), noch ohne vidgen-Workflow. Slots: `comfy/workflows/README.md`. Modelle: `scripts/models-musicvideo.sh --all` auf dem
ComfyUI-Rechner. Auf dem Mac nur bf16/fp16 (fp8 lädt auf MPS nicht) und ComfyUI mit `--gpu-only`;
14B-Videomodelle sind dort langsam – kurze Clips in 480p, Distill/LightX2V (wenige Steps).

Ausgaben des Compositors werden auf Zielauflösung skaliert (Bilder `cover`).

## Prompting

- **Z-Image Turbo**: natürlichsprachige, dichte Beschreibung (Englisch; Chinesisch geht auch).
  Reihenfolge Motiv → Komposition → Stil → Licht. Keine Negativ-Prompts (cfg 1).
- **LTX-2.3**: Beschreibe *Bewegung über Zeit* in 1–3 Sätzen, eine Kamerabewegung.
  `prompt_enhance` an, wenn der Prompt kurz ist. LTX erzeugt auch Ton –
  im Compositor stumm schalten, wenn Sprache drüberliegt.
- **Qwen Image 2.1 Edit**: Anweisung im Imperativ („Replace … with …“, „Turn this person into …“),
  Bilder als `<image1>`/`<image2>`. Was bleiben soll, pauschal benennen („keep everything else
  unchanged“), was sich ändern soll, konkret – inkl. Mimik und Kleidung.

## Fehlerbehebung

| Symptom | Maßnahme |
|---------|----------|
| `server_info` meldet nichts erreichbar | User bitten, ComfyUI zu starten, oder `launch_comfyui` (fragt nach) |
| `unknown_class_type` | Custom Node fehlt → `workflow_deps`, dann `install_node` (User fragen) |
| `unknown_enum_value` bei Modell | `search_models`, ggf. `download_model` (User fragen, große Downloads) |
| MPS Out-of-Memory / sehr langsam | `free_memory`, Auflösung/Dauer senken, Jobs nacheinander |
| Job hängt | `job(action="status")`, `get_logs(tail=200)`, ggf. `job(action="cancel")` |

**Nie ohne Zustimmung:** `partner_generate`, `confirm_spend=true`, `install_node`,
`download_model`, `update_comfyui`, `restart_comfyui`.
Neue Workflows: Ablauf in `comfy/workflows/README.md` („Neue Workflows hinzufügen“).

## Entfernter ComfyUI-Server

Die Adresse kommt aus `$COMFYUI_URL` > `.vidgen.env` (pro Klon, von `scripts/init.sh`,
git-ignoriert) > `~/.config/vidgen/env` > `http://127.0.0.1:8188`;
`python3 tools/_common.py comfy-url` zeigt die aktive. `scripts/comfy-mcp.sh` startet
comfy-mcp damit (`COMFYUI_URL`), die Python-Tools geben sie als `COMFY_LOCAL_URL` an comfy-cli.

- `server_info` zeigt dann einen `comfy_target`-Block mit dem Host. **Hardware-Angaben
  in `server_info` beschreiben diesen Mac, nicht den GPU-Rechner** – Speicher-/Dauer-
  Abschätzungen nicht daraus ableiten, im Zweifel den User fragen.
- Ausgaben liegen auf dem anderen Rechner: immer `fetch_outputs(prompt_id, out_dir=…)`
  benutzen (lädt per HTTP), nie Pfade im ComfyUI-Ordner annehmen. Die Tools
  (`comfy_assets.py`, `tts.py`) laden `/view`-URLs automatisch nach `video/.work/comfy_out/`.
- Eingaben (Startbilder, Referenzstimme) gehen per `upload_file` / `comfy upload` – das
  funktioniert remote unverändert.
- **object_info (comfy-cli ≥ 1.13):** `comfy workflow set-slot|slots` und `comfy validate`
  laden object_info im lokalen Modus nur von Loopback-Adressen (SSRF-Schutz, Fehler
  „Refusing to fetch object_info from non-loopback host“). `tools/_common.py` holt es deshalb
  selbst vom konfigurierten Server und übergibt es per `--input` – `tts.py`/`comfy_assets.py`
  laufen remote ohne Tunnel.
- **MCP `set_workflow_slot`, `list_workflow_slots`, `validate_workflow` scheitern remote** an
  dieser Sperre (comfy-mcp holt object_info von 127.0.0.1). Bei entferntem ComfyUI stattdessen
  den Wrapper nehmen – gleiche comfy-cli-Befehle, object_info kommt automatisch vom Server:
  ```bash
  python3 tools/_common.py comfy workflow set-slot video/.work/s03_image.json 57.text="…" 57.seed=7
  python3 tools/_common.py comfy workflow slots comfy/workflows/image_z_image_turbo.json
  python3 tools/_common.py comfy validate --workflow comfy/workflows/video_ltx2_3_i2v.json
  ```
  Ausführen (`run_workflow`/`job`) und `upload_file`/`fetch_outputs` funktionieren über MCP remote normal.
- **Lange Jobs:** Gibt `comfy run` nach dem Timeout auf, warten `comfy_assets.py`/`character.py`
  weiter und holen das Ergebnis aus der ComfyUI-History (erkannt am `filename_prefix`). Über MCP:
  `job(action='status')` bzw. `fetch_outputs(prompt_id)` statt neu zu starten.
- `download_model`, `install_node`, `restart_comfyui`, `update_comfyui` wirken auf
  **diesen** Rechner, nicht auf den Server – Modelle/Custom Nodes auf dem Server selbst
  installieren (User bitten) und danach `validate_workflow` erneut prüfen.
- Nur `http://host:port` ohne Pfad/TLS (Grenze von comfy-cli/comfy-mcp). Für Zugriff von
  außen VPN/Tailscale oder SSH-Tunnel (`ssh -L 8188:127.0.0.1:8188 gpu-box`, dann lokal lassen).
- Ein eigener Rechner im LAN/VPN ist **kein** Cloud-Dienst – Regel „Lokal-first“ bleibt
  erfüllt; Partner-/Cloud-Modelle brauchen weiterhin ausdrückliche Zustimmung.

