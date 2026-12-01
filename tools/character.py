#!/usr/bin/env python3
"""Wiederkehrende Figur(en) aus einem Foto: Varianten erzeugen, eine als Referenz wählen.

Mehrere Figuren pro Video (empfohlen, auch für eine): mit --name
  python3 tools/character.py ref images/vivi.jpg --name vivi   # 3 Varianten → review/character/vivi/
  python3 tools/character.py pick 2 --name vivi                # → assets/images/character_vivi.png + style.characters.vivi
  python3 tools/character.py list                              # definierte Figuren

Eine einzige Figur (älteres Feld style.characterRef): ohne --name
  python3 tools/character.py ref images/tobi.png              # 3 Varianten → review/character/
  python3 tools/character.py ref images/tobi.png --seeds 4,5 --waist-up
  python3 tools/character.py ref images/tobi.png --prompt "Turn this person into …"
  python3 tools/character.py pick 2                           # → assets/images/character_ref.png + style.characterRef

Ablauf: Qwen Image 2.1 Turbo Edit stilisiert das Foto im Stil von `style.imagePrompt`
(bzw. `style.characterStyle`, falls gesetzt). Der User wählt per Vergleichsbild
`review/character/ref_grid.png`. Danach setzt `comfy_assets.py` die Figur in jede Szene
mit `visual.character` ein (Z-Image liefert nur noch Bildaufbau und Set) – `"vivi"`,
`["vivi", "mari"]` oder `[{"id": "vivi", "action": …}, …]`.

Große Handyfotos werden vorher auf höchstens 1536 px (längere Seite) verkleinert, kleine auf
1024 px Höhe vergrößert; die Ausgabe hat immer die Größe aus IMAGE_SIZE (459.switch=true).

Fotos von Personen nur mit deren Einverständnis verwenden; sie bleiben lokal
(assets/ ist git-ignoriert).
"""
from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

from _common import die, load_sb, patch_sb, project_dir, run, story_characters
from comfy_assets import IMAGE_SIZE, QEDIT, QEDIT_MAX_SIDE, QEDIT_TIMEOUT, fit_image, orientation, run_workflow, stage

DEFAULT_PROMPT = (
    "Turn the person in this photo into a {framing} character in this visual style: {style}. "
    "Stylize the face the way this style does, but keep the person clearly recognizable: the same face shape, "
    "the same hairstyle and hair colour, the same facial hair, the same eyes, eyebrows and smile, the same body shape "
    "and the same clothing and colours. {pose} Plain softly lit backdrop in matching style."
)
FRAMING = {
    "full": ("full-body", "The character stands facing the camera, the whole figure visible from head to shoes."),
    "waist": ("waist-up", "The character faces the camera, framed from the waist up."),
}


def check_name(name: str | None) -> str | None:
    if name and not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        die(f"--name '{name}': nur Kleinbuchstaben, Ziffern, - und _ (z. B. vivi, tante-birgit)")
    return name


def cmd_ref(pdir: Path, a) -> None:
    sb = load_sb(pdir)
    name_ = check_name(a.name)
    photo = (pdir / "assets" / a.photo) if not Path(a.photo).is_absolute() else Path(a.photo)
    if not photo.is_file():
        die(f"Foto nicht gefunden: {photo}")
    style = (sb["style"].get("characterStyle") or sb["style"].get("imagePrompt") or "").strip().rstrip(".")
    framing, pose = FRAMING["waist" if a.waist_up else "full"]
    prompt = a.prompt or DEFAULT_PROMPT.format(framing=framing, style=style, pose=pose)
    # Kleine Handyfotos hochskalieren (Qwen Edit ignoriert die Anweisung sonst gern), große
    # verkleinern (ein 12-MP-Foto kostet auf dem Mac ~16 min statt < 1 min pro Variante)
    tag = f"character_{name_}_src" if name_ else "character_src"
    fitted = pdir / ".work" / f"{tag}.png"
    fit_image(photo, fitted, QEDIT_MAX_SIDE, min_height=1024)
    name = stage(pdir, fitted, f"vidgen_{sb['slug']}_{tag}.png", a.dry_run)
    w, h = (1024, 1024) if a.waist_up else IMAGE_SIZE[orientation(sb["format"])]
    out_dir = pdir / "review" / "character" / (name_ or "")
    out_dir.mkdir(parents=True, exist_ok=True)
    seeds = [int(x) for x in a.seeds.split(",")]
    made = []
    for seed in seeds:
        print(f"Variante Seed {seed}")
        label = f"character_{name_}_{seed}" if name_ else f"character_{seed}"
        out = run_workflow(pdir, f"{label}_ref", QEDIT, {
            "prompt": prompt, "width": w, "height": h, "switch": "true", "seed": seed, "image": name,
            "prefix": f"vidgen/{sb['slug']}/{label}"}, timeout=QEDIT_TIMEOUT, dry=a.dry_run)
        if out:
            dst = out_dir / f"ref_{seed}.png"
            shutil.copyfile(out, dst)
            made.append(dst)
    if made:
        grid = out_dir / "ref_grid.png"
        inputs = ["-i", str(photo)] + [x for p in made for x in ("-i", str(p))]
        n = len(made) + 1
        chains = ";".join(f"[{i}]scale=-2:480,pad=iw+16:480:8:0:white[v{i}]" for i in range(n))
        run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex",
             f"{chains};{''.join(f'[v{i}]' for i in range(n))}hstack=inputs={n}", str(grid)])
        print(f"✔ Vergleich (Foto links, dann Seeds {a.seeds}): {grid.relative_to(pdir)}")
        print("  → ansehen, dem User zeigen, dann: python3 tools/character.py pick <seed>"
              + (f" --name {name_}" if name_ else ""))


def cmd_pick(pdir: Path, a) -> None:
    name_ = check_name(a.name)
    src = pdir / "review" / "character" / (name_ or "") / f"ref_{a.seed}.png"
    if not src.is_file():
        die(f"{src.relative_to(pdir)} fehlt – erst `character.py ref …{' --name ' + name_ if name_ else ''}` ausführen")
    rel = f"images/character_{name_}.png" if name_ else "images/character_ref.png"
    dst = pdir / "assets" / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if name_:
        def apply(sb):
            entry = sb["style"].setdefault("characters", {}).setdefault(name_, {})
            entry["ref"] = rel
            if a.label:
                entry["name"] = a.label
        patch_sb(pdir, apply)
        print(f"✔ style.characters.{name_}.ref = {rel}")
        print(f"  Szenen mit der Figur: visual.character = \"{name_}\", mehrere: [\"{name_}\", \"…\"]")
        print(f"  bzw. [{{\"id\": \"{name_}\", \"action\": …, \"target\": \"the girl on the left\"}}, …],")
    else:
        patch_sb(pdir, lambda sb: sb["style"].__setitem__("characterRef", rel))
        print(f"✔ style.characterRef = {rel}")
        print("  Szenen mit der Figur: visual.character = true bzw. {\"wear\": …, \"action\": …} setzen,")
    print("  dann python3 tools/comfy_assets.py --kind image (bestehende Bilder: --reswap bzw. --force)")


def cmd_list(pdir: Path, a) -> None:
    chars = story_characters(load_sb(pdir))
    if not chars:
        print("Keine Figuren definiert (tools/character.py ref … --name <id>, dann pick).")
    for cid, c in chars.items():
        ok = "✔" if c.get("ref") and (pdir / "assets" / c["ref"]).is_file() else "✖ fehlt"
        label = "style.characterRef" if cid == "_ref" else cid
        print(f"{label:20} {c.get('name') or '':16} assets/{c.get('ref')}  {ok}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", dest="project", help="Videoordner (Default: video/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("ref", help="Figurvarianten aus einem Foto erzeugen")
    r.add_argument("photo", help="Pfad relativ zu assets/ (z. B. images/tobi.png) oder absolut")
    r.add_argument("--seeds", default="1,2,3")
    r.add_argument("--waist-up", action="store_true", help="Brustbild statt ganzer Figur")
    r.add_argument("--prompt", help="eigene Anweisung statt der Vorgabe aus style.imagePrompt")
    r.add_argument("--name", help="Figuren-ID für mehrere Figuren, z. B. vivi (→ style.characters.vivi)")
    r.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("pick", help="Variante als Referenzfigur übernehmen")
    p.add_argument("seed")
    p.add_argument("--name", help="Figuren-ID (wie bei ref)")
    p.add_argument("--label", help="Anzeigename, z. B. \"Tante Birgit\" (style.characters.<id>.name)")
    sub.add_parser("list", help="definierte Figuren anzeigen")
    a = ap.parse_args()
    pdir = project_dir(a.project)
    {"ref": cmd_ref, "pick": cmd_pick, "list": cmd_list}[a.cmd](pdir, a)


if __name__ == "__main__":
    main()
