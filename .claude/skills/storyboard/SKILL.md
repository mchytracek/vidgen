---
name: storyboard
description: Übersetzt eine Story in ein maschinenlesbares storyboard.json – Szenen mit Sprechtext, Bild-/Video-Prompts für ComfyUI, Bildschirmtext, Komponenten und Renderer. Verwenden in Phase 3 des Explainer-Workflows oder wenn Szenen, Prompts, Reihenfolge oder visuelle Planung eines Videos geändert werden.
---

# Storyboard

Eingabe: `story.md`. Ausgabe: `storyboard.json` gemäß `schemas/storyboard.schema.json`.
Nach jedem Schreiben: `python3 tools/storyboard.py validate`.

## Globale Felder festlegen

- `format`: 1920×1080 (16:9) oder 1080×1920 (9:16), `fps` 30.
- `style.imagePrompt`: **ein** Stil-Suffix, das an jeden Bildprompt gehängt wird –
  das ist der wichtigste Hebel für ein einheitliches Video. Beispiel:
  `"flat vector illustration, clean geometric shapes, soft grain, limited palette of deep navy, coral and cream, generous negative space, no text"`.
- `style.palette`, `style.font`: für Code-Szenen (Titel, Diagramme).
- `style.characters`: wiederkehrende Figuren aus Fotos, per ID (`{"vivi": {"ref": "images/character_vivi.png",
  "name": "Vivi"}}`; setzt `tools/character.py pick <seed> --name vivi`, Ablauf im Skill `comfyui`,
  „Wiederkehrende Figur aus einem Foto“). Älteres Einzelfeld für genau eine Figur: `style.characterRef`.
- `voice`, `music`, `compositor` aus dem Brief übernehmen.

## Visual-Arten pro Szene (`visual.kind`)

| kind        | Erzeugt von                         | Gut für |
|-------------|-------------------------------------|---------|
| `image`     | Z-Image Turbo (ComfyUI)              | Illustration/Metapher, im Compositor mit Ken-Burns/Parallax animiert |
| `clip`      | LTX-2.3 i2v (aus dem Szenenbild) oder t2v | echte Bewegung: Atmosphäre, Prozess, Figur |
| `code`      | Compositor-Komponente                | Diagramme, Zahlen, Listen, Code, Typo |
| `hyperframes` / `tesseract` | eigene Engine, als MP4 eingebunden | Spezial-Motion-Graphics, 3D |

Faustregeln: ≥ 40 % `code`-Szenen (Präzision, Lesbarkeit), Clips sparsam
(teuer: mehrere Minuten pro 5-s-Clip), maximal 2 Visual-Arten hintereinander gleich.
`image` und `code` lassen sich kombinieren: Bild als Hintergrund, `component` darüber.

## Prompt-Regeln für ComfyUI

- **Englisch**, konkret, Bildaufbau zuerst: Motiv → Handlung → Umgebung → Licht → Kamera.
- **Kein Text im Bild** anfordern – Schrift kommt immer aus dem Code (scharf, übersetzbar).
- Freiraum für Overlays einplanen: „subject on the left third, empty space on the right“.
- Wiederkehrende Figuren/Objekte mit identischer Beschreibung + gleichem `seed`.
  Soll die Figur einer echten Person ähneln: `style.characters` + `visual.character` (unten).
- `visual.motionPrompt` (nur `clip`): **eine** Bewegung + Kamera, z. B.
  „slow dolly-in, gears begin to turn, steam rises gently“. LTX-Clips 25 fps, 1280×720, so lang
  wie die Szene + 3 s Reserve (max. 10 s) – Szenen mit Clip daher **≤ 7,5 s** Sprechzeit planen.

## Figur einsetzen (`visual.character`)

Qwen Image Edit ersetzt Figuren des Z-Image-Bildes durch Referenzfiguren aus `style.characters`
(bzw. `style.characterRef`). `visual.prompt` beschreibt weiter Set, Handlung und ungefähr passende
Figuren – **bei mehreren Figuren genau so viele Personen und ihre Position** („three people
standing side by side: a girl on the left, a woman in the middle, a bearded man on the right“).

| Form | Bedeutung |
|------|-----------|
| `true` | die einzige Figur bzw. `style.characterRef` |
| `"vivi"` | Figur `vivi` aus `style.characters` |
| `{"id": "vivi", "wear": …, "action": …, "target": …, "seed": …}` | mit Kleidung/Mimik/Ziel |
| `["vivi", "mari", "gerald"]` / Liste aus Objekten | mehrere Figuren in einem Durchgang (max. 9) |

`target` sagt, welche Figur im Szenenbild ersetzt wird („the girl on the left“); Default bei einer
Figur „the main character“, bei mehreren „the first/second/third character from the left“ –
die Listenreihenfolge also von links nach rechts wählen oder `target` setzen. `seed` gilt für den
ganzen Tausch (erster gesetzter Wert).

```json
"visual": {
  "kind": "clip",
  "prompt": "<Figurbeschreibung>, in a white beekeeper suit, lifting the roof off a beehive …",
  "motionPrompt": "…",
  "character": {
    "wear": "They wear a full white beekeeper suit whose white hood frames the face, as in <image1>.",
    "action": "They lift the hive roof with an amazed face and an open mouth."
  }
}
```

- `true` genügt, wenn die Figur ihr Referenz-Outfit trägt und die Mimik egal ist.
- **Mimik/Handlung immer in `action` nennen**, wenn sie für den Gag zählt – sonst lächelt die
  Figur neutral wie auf der Referenz.
- Abweichende Kleidung (Anzug, Kostüm) in `wear` beschreiben, sonst trägt sie das Referenz-Outfit.
- Englisch, `<image1>` = Szenenbild, `<image2>`, `<image3>` … = Referenzfiguren in Listenreihenfolge.

Mehrere Figuren:

```json
"character": [
  { "id": "vivi", "target": "the girl on the left", "action": "She laughs and points at the cake." },
  { "id": "mari", "target": "the woman in the middle" },
  { "id": "gerald", "target": "the man on the right", "wear": "He wears a party hat and the outfit of <image4>." }
]
```

## Musikvideo: Lip-Sync und Freistellen

**Lip-Sync** (`visual.lipsync`, nur `kind: "clip"`): InfiniteTalk lässt die Figur im Szenenbild zur
Gesangsspur singen – statt eines LTX-Clips. Gesangsspur (nur Stimme, Stems vorher trennen) unter
`assets/audio/` ablegen und `music.vocals` setzen; der Ausschnitt beginnt automatisch beim
Szenenbeginn im Video (Summe der vorherigen `duration`).

```json
"visual": {
  "kind": "clip",
  "prompt": "close-up of <Figur> singing on a small stage, warm spotlight …",
  "character": "vivi",
  "lipsync": { "prompt": "She sings passionately, slight head movement.", "start": 42.5 }
}
```

- `true` genügt; `start`/`duration` nur, wenn die Szene nicht deckungsgleich mit dem Song liegt.
- **Brustbild oder Porträt** im `prompt` – im Ganzkörperbild ist der Mund zu klein.
- Kein `motionPrompt` nötig, keine LTX-Reserve: Clip = Szenenlänge, in Echtzeit.
- Auf dem Mac ~10 min je 3 s (Segmente à 81 Frames, automatisch verkettet) – Lip-Sync-Szenen sparsam.

**Freistellen** (`visual.cutout: true`, `image`/`clip`): BiRefNet legt zusätzlich
`assets.cutout` (RGBA-PNG des Szenenbilds) an – für Code-Szenen, die die Figur vor eigenem
Hintergrund zeigen.

## Szenen-Felder (Kurzreferenz)

```json
{
  "id": "s03",
  "beat": "Mechanismus",
  "narration": "Sprechtext, exakt so wie er vertont wird.",
  "visual": {
    "kind": "image",
    "prompt": "a giant lighthouse made of server racks …",
    "motionPrompt": null,
    "seed": 7,
    "component": "ImageWithCaption",
    "props": { "headline": "Ein Leuchtturm für Daten" }
  },
  "onScreenText": ["Ein Leuchtturm für Daten"],
  "transition": "fade",
  "padAfter": 0.4
}
```

Dauern (`duration`) und Asset-Pfade (`assets.*`) **nicht** von Hand setzen – die
schreiben `voiceover`/`comfy_assets.py`. Ausnahme: eigene Medien aus `screens/` (s. u.).
Zum Schluss dem User die Szenentabelle zeigen.

## Szenen mit eigenen Screenshots (`assets/screens/`)

Für Produkt-Screenshots **nie** `kind: "image"` (ComfyUI würde ein Bild generieren),
sondern `kind: "code"` + `component: "ScreenshotFocus"` und `assets.image` von Hand:

```json
{
  "id": "s03",
  "beat": "Schritt 2: Kunde wählen",
  "narration": "Klick auf „Neue Rechnung“ und wähl den Kunden aus.",
  "visual": {
    "kind": "code",
    "component": "ScreenshotFocus",
    "props": {
      "step": 2, "steps": 5,
      "highlight": "box",
      "focus": [
        { "x": 0.78, "y": 0.06, "w": 0.16, "h": 0.06, "label": "Neue Rechnung" },
        { "x": 0.30, "y": 0.32, "w": 0.40, "h": 0.08, "label": "Kunde wählen", "at": 2.8 }
      ]
    }
  },
  "assets": { "image": "screens/02-dashboard.png" }
}
```

- **Koordinaten** = Anteile (0–1) der Bildbreite/-höhe, Ursprung oben links,
  Rechteck um das UI-Element mit etwas Luft. Nicht schätzen: `python3 tools/screens.py grid`
  erzeugt Rasterkopien in `review/screens/` (dünn 5 %, mittel 10 %, dick 50 %) –
  ansehen und ablesen.
- `focus` einzeln oder als Liste (mehrere Klicks auf einem Bildschirm, max. 3);
  `at` = Startzeit in s – an die Stelle im Sprechtext legen, an der das Element
  genannt wird (≈ Wörter davor / 2,3). Ohne `at`: gleichmäßig verteilt.
- `highlight`: `box` (Rahmen, Default) für Buttons/Felder, `spotlight` (Rest
  abdunkeln) für Bereiche/Panels, `none` für Übersichten.
- `cursor: false` für Szenen ohne Klick (Ergebnis zeigen); pro Fokus `click: {x,y}`,
  wenn der Klickpunkt nicht die Mitte des Rahmens ist, oder `click: false`.
- `zoom`: max. Vergrößerung (Default 2.2, berechnet aus der Rahmengröße);
  `1` = keine Kamerafahrt (Übersichtsszene am Anfang eines Ablaufs). Gerahmt darf die
  Kamera bis 4 % über die Bildkante fahren – Elemente direkt am Rand (Buttons ganz rechts)
  bleiben so vollständig sichtbar.
- `step`/`steps` → Badge „2/5“; `framed: false` nur, wenn der Screenshot exakt das
  Videoformat hat.
- Gleiche Datei in mehreren Szenen ist erlaubt (verschiedene Fokuspunkte).
- Bildschirmaufnahmen (MP4): `component: "ClipScene"`, `assets.clip: "screens/…mp4"`,
  ebenfalls `kind: "code"`.
- Faustregeln für Screenshot-Videos: Übersicht → Fokus → nächster Schritt; zwischen
  Schritten ruhig eine `code`-Szene (BulletList, BigNumber) für Nutzen/Ergebnis.
  Die 40-%-Code-Regel gilt hier nicht – ScreenshotFocus *ist* Code.
- `style.imagePrompt` bleibt Pflicht (für Intro/Outro-Bilder), auch wenn keines erzeugt wird.

Nach dem Schreiben: `python3 tools/storyboard.py validate` (prüft auch Fokus-Rechtecke)
und `python3 tools/screens.py check`.
