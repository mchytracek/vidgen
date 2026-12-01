#!/usr/bin/env python3
"""Erzeugt fehlende Bild-/Clip-/Musik-Assets eines Storyboards im lokalen ComfyUI.

Nutzt dieselbe Engine wie der MCP-Server comfy-mcp (comfy-cli). Die Vorlagen in
comfy/workflows/ bleiben unverändert; pro Job entsteht eine Arbeitskopie in .work/.

  python3 tools/comfy_assets.py   # alles Fehlende
  python3 tools/comfy_assets.py --only s03,s05 --force
  python3 tools/comfy_assets.py --kind image     # image | clip | cutout | music
  python3 tools/comfy_assets.py --reswap         # nur Figurentausch neu (Basisbild bleibt)
  python3 tools/comfy_assets.py --dry-run

Wiederkehrende Figuren: Sind `style.characters` (bzw. das ältere `style.characterRef`) gesetzt
(siehe tools/character.py) und hat eine Szene `visual.character`, wird das Z-Image-Bild als
Bildaufbau benutzt (`images/<id>_base.png`) und Qwen Image 2.1 Edit setzt die Referenzfigur(en)
ein – mehrere Figuren in einem Durchgang (je Figur ein Referenzbild).

Lip-Sync (Musikvideo): Szenen mit `visual.lipsync` (kind=clip) bekommen statt LTX einen
InfiniteTalk-Clip – Szenenbild + Ausschnitt der Gesangsspur (`lipsync.audio`, Default
`music.vocals`, ab `lipsync.start`, Default = Szenenbeginn im Video). Längere Szenen werden in
Segmenten zu 81 Frames erzeugt und verkettet (je Segment ~10 min auf dem Mac).

Freistellen: `visual.cutout: true` → BiRefNet macht aus dem Szenenbild `images/<id>_cutout.png`
(RGBA, `assets.cutout`).

Das Storyboard wird nach jedem Asset frisch geladen und nur punktuell geändert –
Änderungen, die während eines langen Laufs am Storyboard gemacht werden, bleiben erhalten.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

from _common import (DEFAULT_CHARACTER, WORKFLOWS, comfy, comfy_history_ids, comfy_output, comfy_wait_for_output,
                     die, load_sb, media_duration, patch_sb, patch_scene, project_dir, run, scene_characters, select_scenes)

# Slot-Zuordnung je Workflow (siehe comfy/workflows/README.md)
IMAGE = {"file": "image_z_image_turbo.json", "prompt": "57.text", "width": "57.width",
         "height": "57.height", "seed": "57.seed", "prefix": "9.filename_prefix"}
I2V = {"file": "video_ltx2_3_i2v.json", "image": "269.image", "prompt": "320.value",
       "enhance": "320.value_1", "width": "320.value_2", "height": "320.value_3",
       "seconds": "320.value_4", "fps": "320.value_5", "seed": "320.noise_seed",
       "prefix": "75.filename_prefix"}
MUSIC = {"file": "audio_ace_step1_5_xl_turbo.json", "tags": "94.tags", "lyrics": "94.lyrics",
         "bpm": "94.bpm",
         # 99 ist ein reiner UI-PrimitiveNode (nicht in object_info) – comfy-cli ≥ 1.13 lehnt
         # Slots darauf ab. Beim Konvertieren ins API-Format zählen ohnehin die Widget-Werte
         # der Ziel-Nodes, deshalb die Dauer direkt in 98/94 setzen.
         "seconds": ["98.seconds", "94.duration"], "seed": "109.value", "prefix": "111.filename_prefix"}
# Qwen Image 2.1 Turbo Edit: 1 Bild (Umstilen, z. B. Foto → Figur) bzw. 2 Bilder (Szene + Referenzfigur).
# 459.switch=true → Ausgabegröße aus width/height; bei false übernimmt Qwen die Größe von Bild 1
# (ein 2142×2856-Handyfoto ergab so 2144×2848 und ~16 min statt < 1 min).
QEDIT = {"file": "image_qwen_2_1_turbo_edit.json", "prompt": "459.prompt", "width": "459.width",
         "height": "459.height", "switch": "459.switch", "seed": "459.seed", "image": "470.image",
         "prefix": "461.filename_prefix"}
QEDIT_REF = {**QEDIT, "file": "image_qwen_2_1_turbo_edit_ref.json", "ref": "600.image"}
# Qwen Edit braucht auf dem Mac (MPS) bei großen Bildern deutlich länger als auf CUDA
QEDIT_TIMEOUT = 2400
# Eingabebilder für Qwen Edit höchstens so groß (längere Seite) – größer kostet nur Zeit
QEDIT_MAX_SIDE = 1536

# InfiniteTalk (Wan 2.1 I2V 480p): Bild + Audio → Lip-Sync-Clip, 25 fps; Folgesegmente lesen das
# bisherige Video (previous_frames) und nutzen dessen letzte LIPSYNC_MOTION Frames als Kontext
LIPSYNC = {"file": "video_infinitetalk_lipsync.json", "image": "32.image", "audio": "24.audio",
           "prompt": "188.text", "length": "188.length", "seed": "188.noise_seed", "scale": "188.audio_scale",
           "width": "149.value", "height": "150.value", "prefix": "162.filename_prefix"}
LIPSYNC_EXT = {**LIPSYNC, "file": "video_infinitetalk_lipsync_extend.json", "previous": "400.file"}
LIPSYNC_FPS = 25
LIPSYNC_SEG = 81      # Frames pro Segment (4n+1; mehr sprengt auf dem Mac den Speicher)
LIPSYNC_MOTION = 9    # Kontext-Frames, die ein Folgesegment am Anfang wiederholt
LIPSYNC_XFADE = 4     # davon die letzten n Frames überblenden statt hart schneiden
LIPSYNC_SIZE = {"landscape": (832, 480), "portrait": (480, 832), "square": (624, 624)}
LIPSYNC_TIMEOUT = 3600
# BiRefNet (in ComfyUI eingebaut): Bild → RGBA-PNG
CUTOUT = {"file": "image_birefnet_rmbg.json", "image": "17.image", "prefix": "18.filename_prefix"}

IMAGE_SIZE = {"landscape": (1344, 768), "portrait": (768, 1344), "square": (1024, 1024)}
CLIP_SIZE = {"landscape": (1280, 720), "portrait": (720, 1280), "square": (960, 960)}

# LTX-2.3 blendet die letzten ~2 s eines Clips nach Schwarz ab (beobachtet bei i2v, 25 fps).
# Clips deshalb länger erzeugen als die Szene; reicht auch das nicht (Szene > ~7,7 s bei
# max. 10 s), spielt der Compositor den Clip leicht verlangsamt (visual.props.playbackRate).
LTX_FADE_TAIL = 2.3
CLIP_EXTRA = 3
CLIP_MAX = 10


def orientation(fmt: dict) -> str:
    w, h = fmt["width"], fmt["height"]
    return "landscape" if w > h else "portrait" if h > w else "square"


def run_workflow(pdir: Path, name: str, spec: dict, overrides: dict, timeout: int, dry: bool) -> Path | None:
    """Arbeitskopie der Vorlage anlegen, Slots setzen, ausführen, Ausgabe als lokale Datei.

    Gibt `comfy run` nach `timeout` auf, läuft der Job in ComfyUI aber weiter, wartet die Funktion
    noch einmal bis zu `timeout` Sekunden und holt das Ergebnis aus der ComfyUI-History
    (erkannt am filename_prefix, nur Jobs, die nach dem Start dieses Aufrufs entstanden sind)."""
    work = pdir / ".work" / f"{name}.json"
    work.parent.mkdir(exist_ok=True)
    shutil.copyfile(WORKFLOWS / spec["file"], work)  # absoluter spec["file"] (generiert) bleibt absolut
    pairs = [f"{slot}={v}" for k, v in overrides.items()
             for slot in (spec[k] if isinstance(spec[k], list) else [spec[k]])]
    if dry:
        print(f"  [dry] {spec['file']}: " + "  ".join(p[:70] for p in pairs))
        return None
    env = comfy("workflow", "set-slot", str(work), *pairs)
    if not env["ok"]:
        die(f"set-slot {name}: {env['error']}")
    prefix = str(overrides.get("prefix") or "")
    before = comfy_history_ids() if prefix else set()
    t0 = time.time()
    try:
        env = comfy("run", "--workflow", str(work), "--wait", "--timeout", str(timeout), timeout=timeout + 60)
    except subprocess.TimeoutExpired:
        env = {"ok": False, "error": f"comfy run nach {timeout + 60} s abgebrochen"}
    if env["ok"] and (env.get("data") or {}).get("status") == "completed":
        outs = env["data"].get("outputs") or []
        if not outs:
            die(f"{name}: keine Ausgabedatei gemeldet")
        print(f"  ✔ {name} in {time.time() - t0:.0f} s")
        return comfy_output(outs[0], pdir)
    problem = env.get("error") or env.get("data")
    if prefix:
        print(f"  … {name}: comfy run meldet {str(problem)[:200]} – prüfe, ob der Job in ComfyUI weiterläuft")
        url = comfy_wait_for_output(prefix, before, max_wait=timeout)
        if url:
            print(f"  ✔ {name} in {time.time() - t0:.0f} s (Ergebnis aus der ComfyUI-History)")
            return comfy_output(url, pdir)
    die(f"{name} fehlgeschlagen: {problem}\n→ MCP get_logs / job(action='status') prüfen")
    return None


def store(src: Path, pdir: Path, sub: str, sid: str) -> str:
    dst = pdir / "assets" / sub / f"{sid}{src.suffix}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return f"{sub}/{dst.name}"


def fit_image(src: Path, dst: Path, max_side: int, min_height: int | None = None) -> None:
    """Bild so skalieren, dass die längere Seite ≤ max_side ist (und optional die Höhe ≥ min_height).

    Läuft komplett in ffmpeg-Ausdrücken, damit die EXIF-Drehung von Handyfotos (ffmpeg dreht
    automatisch) schon berücksichtigt ist."""
    L = max_side
    if min_height:
        M = min_height
        w = f"if(gte(iw,ih),if(gt(iw,{L}),{L},if(lt(ih,{M}),-2,iw)),-2)"
        h = f"if(gte(iw,ih),if(gt(iw,{L}),-2,if(lt(ih,{M}),{M},ih)),if(gt(ih,{L}),{L},if(lt(ih,{M}),{M},ih)))"
    else:
        w = f"if(gte(iw,ih),if(gt(iw,{L}),{L},iw),-2)"
        h = f"if(gte(iw,ih),-2,if(gt(ih,{L}),{L},ih))"
    dst.parent.mkdir(parents=True, exist_ok=True)
    cp = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf",
              f"scale='{w}':'{h}':flags=lanczos", "-frames:v", "1", str(dst)])
    if cp.returncode != 0:
        die(f"ffmpeg (Skalieren {src.name}): {cp.stderr.strip()}")


def stage(pdir: Path, src: Path, name: str, dry: bool, max_side: int | None = None) -> str:
    """Datei unter `name` in ComfyUIs input/ hochladen (lokal oder entfernt).
    Mit `max_side` wird ein Bild vorher auf diese längere Seite verkleinert."""
    if not dry:
        staged = pdir / ".work" / name
        staged.parent.mkdir(exist_ok=True)
        if max_side:
            fit_image(src, staged, max_side)
        else:
            shutil.copyfile(src, staged)
        env = comfy("upload", str(staged), "--overwrite")
        if not env["ok"]:
            die(f"Upload {name}: {env['error']}")
    return name


ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]


def character_prompt(chars) -> str:
    """Anweisung für den Figurentausch: <image1> = Szenenbild, <image2>, <image3> … = Referenzfiguren.

    `chars`: Liste aus scene_characters() (oder – alt – true / {wear, action} für eine Figur).
    Bei mehreren Figuren sagt `target`, welche Figur im Szenenbild ersetzt wird
    (Default: „the first/second … character from the left“)."""
    if not isinstance(chars, list):
        chars = [chars if isinstance(chars, dict) else {}]
    if len(chars) == 1:
        c = chars[0]
        target = c.get("target") or "the main character"
        wear = c.get("wear") or "The character wears the outfit of <image2>."
        action = c.get("action") or ""
        keep = "pose, action, position and size" if action else "pose, action, facial expression, position and size"
        return (f"Replace {target} in <image1> with the character from <image2>, so that it becomes exactly "
                "that character: the same face, the same hairstyle and facial hair, the same body shape. "
                f"{wear} {action} Keep the {keep} from <image1>, and keep everything else in <image1> unchanged: "
                "the set, the props, any other characters, the lighting, the camera framing and the visual style.").replace("  ", " ")
    parts = [f"<image1> shows a scene with {len(chars)} characters."]
    for i, c in enumerate(chars):
        img = f"<image{i + 2}>"
        target = c.get("target") or f"the {ORDINALS[i]} character from the left"
        wear = c.get("wear") or f"They wear the outfit of {img}."
        parts.append(f"Replace {target} in <image1> with the character from {img}, so that it becomes exactly that "
                     f"character: the same face, the same hairstyle and facial hair, the same body shape. "
                     f"{wear} {c.get('action') or ''}")
    keep = ("pose, action, position and size" if any(c.get("action") for c in chars)
            else "pose, action, facial expression, position and size")
    parts.append(f"Each character from <image2> to <image{len(chars) + 1}> appears exactly once. Keep the {keep} "
                 "of every character from <image1>, and keep everything else in <image1> unchanged: the set, the "
                 "props, any other people, the lighting, the camera framing and the visual style.")
    return " ".join(parts).replace("  ", " ")


def qedit_refs_spec(pdir: Path, n: int) -> dict:
    """Slot-Zuordnung für Qwen Edit mit Szenenbild + n Referenzfiguren.

    n = 1 ist die Vorlage `image_qwen_2_1_turbo_edit_ref.json`. Für n > 1 entsteht daraus eine
    Arbeitskopie in .work/ mit weiteren LoadImage-Nodes an `images.image_3` … – so bleibt es eine
    Vorlage, und es hängen nie unbenutzte Bildeingänge am Subgraph. Slots: ref, ref_2, ref_3, …"""
    if n <= 1:
        return QEDIT_REF
    w = json.loads((WORKFLOWS / QEDIT_REF["file"]).read_text(encoding="utf-8"))
    nodes = {nd["id"]: nd for nd in w["nodes"]}
    edit, template = nodes[459], nodes[600]
    image_inputs = [i for i in edit["inputs"] if i["name"].startswith("images.")]
    next_node = max(max(nodes), w.get("last_node_id", 0)) + 1
    next_link = max([lk[0] for lk in w["links"]] + [w.get("last_link_id", 0)]) + 1
    spec = {**QEDIT_REF}
    for j in range(1, n):
        target = image_inputs[j + 1]  # images.image_3, image_4, …
        nd = copy.deepcopy(template)
        nd["id"] = next_node
        nd["pos"] = [template["pos"][0], template["pos"][1] + 360 * j]
        nd["outputs"][0]["links"] = [next_link]
        w["nodes"].append(nd)
        w["links"].append([next_link, next_node, 0, 459, edit["inputs"].index(target), "IMAGE"])
        target["link"] = next_link
        spec[f"ref_{j + 1}"] = f"{next_node}.image"
        next_node += 1
        next_link += 1
    w["last_node_id"], w["last_link_id"] = next_node - 1, next_link - 1
    path = pdir / ".work" / f"qedit_refs{n}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(w, ensure_ascii=False), encoding="utf-8")
    return {**spec, "file": str(path)}


def clip_plan(duration: float) -> tuple[int, float | None]:
    """Clip-Länge in s und ggf. nötige Verlangsamung, damit die LTX-Abblendung nie im Bild ist."""
    secs = min(max(math.ceil(duration) + CLIP_EXTRA, 3), CLIP_MAX)
    usable = secs - LTX_FADE_TAIL
    return secs, (round(usable / duration, 2) if duration > usable else None)


def audible_end(path: Path, noise_db: int = -45) -> float | None:
    """Zeitpunkt, ab dem die Datei bis zum Ende still bleibt (ffmpeg silencedetect); None = durchgehend hörbar."""
    cp = run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", f"silencedetect=noise={noise_db}dB:d=0.5", "-f", "null", "-"])
    starts = re.findall(r"silence_start: ([\d.]+)", cp.stderr)
    ends = re.findall(r"silence_end: ([\d.]+)", cp.stderr)
    if len(starts) > len(ends):  # letzte Stille reicht bis Dateiende (ffmpeg meldet dann kein Ende)
        return float(starts[-1])
    probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    total = float(probe.stdout.strip() or 0)
    if starts and ends and abs(float(ends[-1]) - total) < 0.05:
        return float(starts[-1])
    return None


def scene_start(sb: dict, sid: str) -> float:
    """Beginn der Szene im fertigen Video (Summe der vorherigen duration, wie im Compositor)."""
    t = 0.0
    for s in sb["scenes"]:
        if s["id"] == sid:
            return t
        if not s.get("duration"):
            die(f"{s['id']}: duration fehlt – erst Timing setzen (tools/storyboard.py timing) "
                f"oder visual.lipsync.start angeben")
        t += s["duration"]
    return t


def _frames_4n1(n: int) -> int:
    """Nächste gültige Länge ≥ n der Form 4k+1 (Wan)."""
    return max(5, ((max(n, 1) - 1 + 3) // 4) * 4 + 1)


def lipsync_plan(frames: int) -> list[int]:
    """Segmentlängen für `frames` Videoframes: erstes Segment voll, Folgesegmente wiederholen
    LIPSYNC_MOTION Frames als Kontext (die werden beim Zusammensetzen verworfen)."""
    segs = [min(LIPSYNC_SEG, _frames_4n1(frames))]
    have = segs[0]
    while have < frames:
        seg = min(LIPSYNC_SEG, _frames_4n1(frames - have + LIPSYNC_MOTION))
        segs.append(seg)
        have += seg - LIPSYNC_MOTION
    return segs


def _ff(args: list[str], what: str) -> None:
    cp = run(["ffmpeg", "-y", "-loglevel", "error", *args])
    if cp.returncode != 0:
        die(f"ffmpeg ({what}): {cp.stderr.strip()[-800:]}")


def lipsync_clip(pdir: Path, sb: dict, s: dict, ori: str, dry: bool) -> Path | None:
    """InfiniteTalk-Clip für Szene `s`: Ausschnitt der Gesangsspur ab Szenenbeginn, ggf. in Segmenten."""
    v, sid, slug = s["visual"], s["id"], sb["slug"]
    ls = v["lipsync"] if isinstance(v["lipsync"], dict) else {}
    audio_rel = ls.get("audio") or (sb.get("music") or {}).get("vocals")
    if not audio_rel:
        die(f"{sid}: visual.lipsync.audio bzw. music.vocals fehlt (Gesangsspur relativ zu assets/)")
    audio = pdir / "assets" / audio_rel
    if not dry and not audio.is_file():
        die(f"{sid}: Gesangsspur nicht gefunden: assets/{audio_rel}")
    img = pdir / "assets" / (s.get("assets") or {}).get("image", "")
    if not dry and not img.is_file():
        die(f"{sid}: Startbild fehlt – erst Bild erzeugen")
    dur = float(ls.get("duration") or s.get("duration") or 0)
    if dur <= 0:
        die(f"{sid}: duration fehlt (tools/storyboard.py timing oder visual.lipsync.duration)")
    start = float(ls["start"]) if ls.get("start") is not None else scene_start(sb, sid)
    frames = math.ceil(dur * LIPSYNC_FPS)
    segs = lipsync_plan(frames)
    w, h = LIPSYNC_SIZE[ori]
    mins = sum(segs) / LIPSYNC_SEG * 10
    print(f"{sid}: Lip-Sync InfiniteTalk ({w}x{h}, {dur:.1f} s ab {start:.2f} s in {audio_rel}, "
          f"{len(segs)} Segment(e) {segs}) – dauert ca. {mins:.0f} min")
    work = pdir / ".work"
    work.mkdir(exist_ok=True)
    seg_wav = work / f"{sid}_lipsync.wav"
    if not dry:
        # etwas länger schneiden: das letzte Segment ist auf 4n+1 Frames aufgerundet
        _ff(["-ss", f"{start:.3f}", "-t", f"{dur + 1:.3f}", "-i", str(audio), "-ac", "1", "-ar", "16000",
             str(seg_wav)], "Audio schneiden")
    img_in = stage(pdir, img, f"vidgen_{slug}_{sid}_lipsync{img.suffix or '.png'}", dry, max_side=QEDIT_MAX_SIDE)
    aud_in = stage(pdir, seg_wav, f"vidgen_{slug}_{sid}_lipsync.wav", dry)
    base = {"image": img_in, "audio": aud_in, "width": w, "height": h,
            "prompt": ls.get("prompt") or v.get("motionPrompt") or "The character sings expressively, natural head movement.",
            "seed": ls.get("seed") or v.get("seed") or 42, "scale": ls.get("audioScale", 1)}
    acc = work / f"{sid}_lipsync_acc.mp4"
    for k, length in enumerate(segs):
        prefix = f"video/vidgen/{slug}/{sid}_lipsync_{k + 1}"
        if k == 0:
            out = run_workflow(pdir, f"{sid}_lipsync_1", LIPSYNC, {**base, "length": length, "prefix": prefix},
                               timeout=LIPSYNC_TIMEOUT, dry=dry)
            if out:
                _ff(["-i", str(out), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(acc)], "Segment 1")
            continue
        prev_in = stage(pdir, acc, f"vidgen_{slug}_{sid}_lipsync_prev.mp4", dry)
        out = run_workflow(pdir, f"{sid}_lipsync_{k + 1}", LIPSYNC_EXT,
                           {**base, "length": length, "previous": prev_in, "prefix": prefix},
                           timeout=LIPSYNC_TIMEOUT, dry=dry)
        if out:
            nxt = work / f"{sid}_lipsync_acc_{k + 1}.mp4"
            # Die ersten LIPSYNC_MOTION Frames des Folgesegments zeigen dasselbe wie das Ende des bisherigen
            # Videos (leicht anders gerendert). Statt hart zu schneiden über die letzten LIPSYNC_XFADE davon
            # überblenden – sonst springt Helligkeit/Farbe am Übergang sichtbar (gemessen 5× Normalwert).
            have = round(media_duration(acc) * LIPSYNC_FPS)
            xf = LIPSYNC_XFADE
            _ff(["-i", str(acc), "-i", str(out), "-filter_complex",
                 f"[0:v]fps={LIPSYNC_FPS},format=yuv420p[a];"
                 f"[1:v]fps={LIPSYNC_FPS},format=yuv420p,trim=start_frame={LIPSYNC_MOTION - xf},setpts=PTS-STARTPTS[b];"
                 f"[a][b]xfade=transition=fade:duration={xf / LIPSYNC_FPS}:offset={(have - xf) / LIPSYNC_FPS}[v]",
                 "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(nxt)], f"Segment {k + 1}")
            shutil.move(str(nxt), acc)
    if dry:
        return None
    final = work / f"{sid}_lipsync.mp4"
    _ff(["-i", str(acc), "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(audio),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-t", f"{dur:.3f}",
         str(final)], "Ton anlegen")
    return final


def cutout_image(pdir: Path, sb: dict, s: dict, dry: bool) -> Path | None:
    sid, slug = s["id"], sb["slug"]
    img = pdir / "assets" / (s.get("assets") or {}).get("image", "")
    if not dry and not img.is_file():
        die(f"{sid}: Bild fehlt – erst Bild erzeugen")
    print(f"{sid}: Freistellen (BiRefNet)")
    name = stage(pdir, img, f"vidgen_{slug}_{sid}_cutout_src{img.suffix or '.png'}", dry)
    return run_workflow(pdir, f"{sid}_cutout", CUTOUT, {"image": name, "prefix": f"vidgen/{slug}/{sid}_cutout"},
                        timeout=600, dry=dry)


def _set_asset(key: str, rel: str):
    return lambda sc: sc.setdefault("assets", {}).__setitem__(key, rel)


def _set_rate(rate: float | None):
    def apply(sc: dict) -> None:
        props = sc["visual"].setdefault("props", {})
        if rate:
            props["playbackRate"] = rate
        else:
            props.pop("playbackRate", None)
        if not props:
            sc["visual"].pop("props")
    return apply


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", dest="project", help="Videoordner (Default: video/)")
    ap.add_argument("--only", help="Szenen-IDs, kommagetrennt")
    ap.add_argument("--kind", choices=["image", "clip", "cutout", "music"], help="nur diese Asset-Art")
    ap.add_argument("--force", action="store_true", help="vorhandene Assets neu erzeugen")
    ap.add_argument("--reswap", action="store_true",
                    help="nur den Figurentausch neu (vorhandenes images/<id>_base.png bleibt); Clip danach mit --kind clip --force")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--prompt-enhance", action="store_true", help="LTX prompt_enhance einschalten")
    a = ap.parse_args()

    pdir = project_dir(a.project)
    sb = load_sb(pdir)
    ori = orientation(sb["format"])
    style = sb["style"].get("imagePrompt", "").strip()
    slug = sb["slug"]

    # Figuren aller gewählten Szenen vorab prüfen, Referenzbilder je Figur nur einmal hochladen
    scene_chars: dict[str, list[dict]] = {}
    problems = []
    for s in select_scenes(sb, a.only):
        if s["visual"].get("character"):
            chars, errs = scene_characters(sb, s["visual"]["character"])
            problems += [f"{s['id']}: {e}" for e in errs]
            scene_chars[s["id"]] = chars
    if problems:
        die("Figuren im Storyboard:\n  " + "\n  ".join(problems))
    staged_refs: dict[str, str] = {}

    def ref_input(c: dict) -> str:
        if c["id"] not in staged_refs:
            ref_path = pdir / "assets" / (c["ref"] or "")
            if not c["ref"] or not ref_path.is_file():
                die(f"Referenzbild der Figur '{c['id']}' fehlt: assets/{c['ref']} – erst tools/character.py ref/pick")
            tag = "charref" if c["id"] == DEFAULT_CHARACTER else f"char_{c['id']}"
            staged_refs[c["id"]] = stage(pdir, ref_path, f"vidgen_{slug}_{tag}.png", a.dry_run, max_side=QEDIT_MAX_SIDE)
        return staged_refs[c["id"]]

    def have(s, key):
        """Asset vorhanden und nicht per --force neu verlangt. --force wirkt nur auf die gewählte Art:
        `--kind clip --force` erneuert Clips, lässt die Startbilder aber stehen."""
        rel = (s.get("assets") or {}).get(key)
        forced = a.force and (a.kind is None or {"image": "image", "clip": "clip", "cutout": "cutout", "music": "file"}[a.kind] == key)
        return bool(rel) and (pdir / "assets" / rel).exists() and not forced

    for s in select_scenes(sb, a.only):
        v, sid = s["visual"], s["id"]
        s.setdefault("assets", {})
        char = scene_chars.get(sid) or []
        needs_image = v["kind"] in ("image", "clip") and a.kind in (None, "image", "clip")
        redo_swap = a.reswap and bool(char)
        if needs_image and (not have(s, "image") or redo_swap):
            w, h = IMAGE_SIZE[ori]
            base = pdir / "assets" / "images" / f"{sid}_base.png"
            if not (redo_swap and base.is_file() and not (a.force and a.kind in (None, "image"))):
                prompt = f"{v['prompt'].rstrip('. ')}. {style}" if style else v["prompt"]
                print(f"{sid}: Bild ({w}x{h})")
                out = run_workflow(pdir, f"{sid}_image", IMAGE, {
                    "prompt": prompt, "width": w, "height": h, "seed": v.get("seed", 0),
                    "prefix": f"vidgen/{slug}/{sid}"}, timeout=600, dry=a.dry_run)
                if out and char:
                    store(out, pdir, "images", f"{sid}_base")
                elif out:
                    rel = store(out, pdir, "images", sid)
                    s["assets"]["image"] = rel
                    patch_scene(pdir, sid, _set_asset("image", rel))
            if char and (a.dry_run or base.is_file()):
                names = ", ".join(c["id"] if c["id"] != DEFAULT_CHARACTER else c["ref"] for c in char)
                print(f"{sid}: Figurentausch (Qwen Edit, {names})")
                img1 = stage(pdir, base, f"vidgen_{slug}_{sid}_base.png", a.dry_run, max_side=QEDIT_MAX_SIDE)
                spec = qedit_refs_spec(pdir, len(char))
                refs = {("ref" if i == 0 else f"ref_{i + 1}"): ref_input(c) for i, c in enumerate(char)}
                out = run_workflow(pdir, f"{sid}_swap", spec, {
                    "prompt": character_prompt(char), "width": w, "height": h, "switch": "true",
                    "seed": next((c["seed"] for c in char if c.get("seed")), 1),
                    "image": img1, **refs, "prefix": f"vidgen/{slug}/{sid}_swap"},
                    timeout=QEDIT_TIMEOUT, dry=a.dry_run)
                if out:
                    rel = store(out, pdir, "images", sid)
                    s["assets"]["image"] = rel
                    patch_scene(pdir, sid, _set_asset("image", rel))
                    if (pdir / "assets" / s["assets"].get("clip", "-")).is_file():
                        print(f"  ⚠ {sid}: Clip basiert noch auf dem alten Bild → --only {sid} --kind clip --force")

        if v["kind"] == "clip" and v.get("lipsync") and a.kind in (None, "clip") and not have(s, "clip"):
            out = lipsync_clip(pdir, load_sb(pdir), s, ori, a.dry_run)
            if out:
                rel = store(out, pdir, "clips", sid)
                s["assets"]["clip"] = rel

                def apply(sc, rel=rel):
                    _set_asset("clip", rel)(sc)
                    _set_rate(None)(sc)  # Lip-Sync läuft immer in Echtzeit
                patch_scene(pdir, sid, apply)
        elif v["kind"] == "clip" and a.kind in (None, "clip") and not have(s, "clip"):
            img = pdir / "assets" / s["assets"].get("image", "")
            if not a.dry_run and not img.is_file():
                die(f"{sid}: Startbild fehlt – erst Bild erzeugen")
            secs, rate = clip_plan(s.get("duration") or 5)
            w, h = CLIP_SIZE[ori]
            print(f"{sid}: Clip LTX-2.3 i2v ({w}x{h}, {secs} s) – dauert einige Minuten")
            if rate and rate < 0.85:
                print(f"  ⚠ {sid}: Szene ({s.get('duration')} s) ist für einen Clip zu lang – "
                      f"Wiedergabe auf {rate:.2f}× verlangsamt; besser Szene teilen")
            name_in_input = stage(pdir, img, f"vidgen_{slug}_{sid}{img.suffix or '.png'}", a.dry_run)
            out = run_workflow(pdir, f"{sid}_clip", I2V, {
                "image": name_in_input, "prompt": v["motionPrompt"],
                "enhance": str(a.prompt_enhance).lower(), "width": w, "height": h,
                "seconds": secs, "fps": 25, "seed": v.get("seed", 0) or 42,
                "prefix": f"vidgen/{slug}/{sid}"}, timeout=3600, dry=a.dry_run)
            if out:
                rel = store(out, pdir, "clips", sid)
                s["assets"]["clip"] = rel

                def apply(sc, rel=rel, rate=rate):
                    _set_asset("clip", rel)(sc)
                    _set_rate(rate)(sc)
                patch_scene(pdir, sid, apply)

        if v.get("cutout") and v["kind"] in ("image", "clip") and a.kind in (None, "cutout") and not have(s, "cutout"):
            out = cutout_image(pdir, sb, s, a.dry_run)
            if out:
                rel = store(out, pdir, "images", f"{sid}_cutout")
                s["assets"]["cutout"] = rel
                patch_scene(pdir, sid, _set_asset("cutout", rel))

    m = sb.get("music") or {}
    if a.kind in (None, "music") and m.get("enabled") and not a.only:
        if m.get("file") and (pdir / "assets" / m["file"]).exists() and not a.force:
            pass
        else:
            # ACE-Step komponiert einen Schluss und klingt einige Sekunden vor `seconds` aus –
            # deshalb großzügig länger erzeugen; der Compositor blendet am Videoende aus.
            secs = math.ceil((sb.get("totalDuration") or 90) + 12)
            print(f"Musik: ACE-Step ({secs} s)")
            out = run_workflow(pdir, "music", MUSIC, {
                "tags": m.get("tags") or "calm corporate ambient, soft piano, warm pads, instrumental",
                "lyrics": "[instrumental]", "bpm": m.get("bpm", 90), "seconds": secs,
                "seed": m.get("seed", 1), "prefix": f"vidgen/{slug}/music"},
                timeout=1800, dry=a.dry_run)
            if out:
                rel = store(out, pdir, "music", "music")
                patch_sb(pdir, lambda b, rel=rel: b.setdefault("music", {}).__setitem__("file", rel))
                end = audible_end(pdir / "assets" / rel)
                need = load_sb(pdir).get("totalDuration") or 0
                if end is not None and end < need + 1:
                    print(f"  ⚠ Musik klingt bei {end:.1f} s aus, Video dauert {need:.1f} s – "
                          f"anderen music.seed probieren und mit --kind music --force neu erzeugen")
                elif end is not None:
                    print(f"  Musik hörbar bis {end:.1f} s (Video {need:.1f} s)")

    if not a.dry_run:
        from storyboard import sync
        sync(pdir)
    print("Fertig.")


if __name__ == "__main__":
    main()
