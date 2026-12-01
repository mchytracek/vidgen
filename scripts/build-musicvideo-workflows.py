#!/usr/bin/env python3
"""Baut die Musikvideo-Workflows für comfy/workflows/ aus den offiziellen ComfyUI-Vorlagen.

  python3 scripts/build-musicvideo-workflows.py            # Vorlagen von GitHub holen
  python3 scripts/build-musicvideo-workflows.py --src DIR  # bereits geladene Vorlagen (DIR/<name>.json)

Ergebnis (UI-Format, Slots siehe comfy/workflows/README.md):
  video_infinitetalk_lipsync.json   ← video_wan2_1_infinitetalk     (1 Sprecher statt 2, 1 Segment)
  video_infinitetalk_lipsync_extend.json  dasselbe + LoadVideo → previous_frames (Folgesegmente)
  video_wan_animate2_motion.json    ← video_wan_animate2_distilled  (1 Durchgang, ohne Vergleichsvideo)
  image_birefnet_rmbg.json          ← utility_birefnet_remove_background (SaveImage statt Vorschau)

Auf dem Mac (MPS) laden fp8-Dateien nicht → Lader auf bf16/fp16; Wan Animate als int8 (Speicher).
"""
from __future__ import annotations

import argparse
import copy
import json
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "comfy" / "workflows"
RAW = "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/{}.json"
MODELS = {  # fp8/int8 aus den Vorlagen → Mac-taugliche Dateien (scripts/models-musicvideo.sh)
    "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors": "wan2.1_i2v_480p_14B_bf16.safetensors",
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": "umt5_xxl_fp16.safetensors",
    # Wan Animate bleibt int8 (16,7 statt 32,8 GB): bf16 + Text-Encoder + Pose-Cache sprengten 96 GB.
    # int8-Diffusionsmodelle laufen auf MPS ordentlich (Qwen Edit int8: 35–90 s) – langsam war nur
    # der int8-Text-Encoder, solange er auf der CPU lief.
    "wan_animate_2_int8_convrot.safetensors": "wan_animate_2_distill_int8_convrot.safetensors",  # Altwert im Subgraph
    "wan2.1_infiniteTalk_multi_fp16.safetensors": "wan2.1_infiniteTalk_single_fp16.safetensors",
}


def load(name: str, src: Path | None) -> dict:
    if src:
        return json.loads((src / f"{name}.json").read_text(encoding="utf-8"))
    with urllib.request.urlopen(RAW.format(name), timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


# --- Graph-Helfer: Top-Level-Links sind Listen [id, from, from_slot, to, to_slot, type],
#     Subgraph-Links Dicts {id, origin_id, origin_slot, target_id, target_slot, type}.
#     Subgraph-Eingang = Knoten -10, Ausgang = -20.

def _lk(l):
    if isinstance(l, dict):
        return l["id"], l["origin_id"], l["origin_slot"], l["target_id"], l["target_slot"]
    return l[0], l[1], l[2], l[3], l[4]


def _set(l, key, val):
    idx = {"origin_slot": 2, "target_slot": 4, "origin_id": 1}[key]
    if isinstance(l, dict):
        l[key] = val
    else:
        l[idx] = val


def drop_links(g: dict, ids: set[int]) -> None:
    """Links entfernen und alle Verweise darauf (Node-Ein-/Ausgänge, Subgraph-Ein-/Ausgänge) löschen."""
    g["links"] = [l for l in g["links"] if _lk(l)[0] not in ids]
    for n in g["nodes"]:
        for i in n.get("inputs") or []:
            if i.get("link") in ids:
                i["link"] = None
        for o in n.get("outputs") or []:
            if o.get("links"):
                o["links"] = [x for x in o["links"] if x not in ids]
    for io_ in (g.get("inputs") or []) + (g.get("outputs") or []):
        if "linkIds" in io_:
            io_["linkIds"] = [x for x in io_["linkIds"] if x not in ids]


def drop_nodes(g: dict, ids: set[int]) -> None:
    drop_links(g, {_lk(l)[0] for l in g["links"] if _lk(l)[1] in ids or _lk(l)[3] in ids})
    g["nodes"] = [n for n in g["nodes"] if n["id"] not in ids]


def drop_node_input(g: dict, nid: int, name: str) -> None:
    """Eingang `name` von Node `nid` entfernen (inkl. Link) und target_slot der übrigen Links anpassen."""
    node = next(n for n in g["nodes"] if n["id"] == nid)
    idx = next(k for k, i in enumerate(node["inputs"]) if i["name"] == name)
    if node["inputs"][idx].get("link") is not None:
        drop_links(g, {node["inputs"][idx]["link"]})
    del node["inputs"][idx]
    for l in g["links"]:
        _, _, _, t, ts = _lk(l)
        if t == nid and ts > idx:
            _set(l, "target_slot", ts - 1)


def drop_subgraph_input(sg: dict, name: str) -> None:
    idx = next(k for k, i in enumerate(sg["inputs"]) if i["name"] == name)
    drop_links(sg, set(sg["inputs"][idx].get("linkIds") or []))
    del sg["inputs"][idx]
    for l in sg["links"]:
        _, o, os_, _, _ = _lk(l)
        if o == -10 and os_ > idx:
            _set(l, "origin_slot", os_ - 1)


def rename_models(obj) -> None:
    """Modell-Dateinamen überall ersetzen (widgets_values, properties.models)."""
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if isinstance(v, str) and v in MODELS:
                obj[k] = MODELS[v]
            else:
                rename_models(v)
        models = obj.get("properties", {}).get("models") if isinstance(obj.get("properties"), dict) else None
        for m in models or []:
            if m.get("name") in MODELS.values():
                m.pop("url", None)  # Vorlagen-URL zeigte auf die fp8/int8-Datei
    elif isinstance(obj, list):
        for k, v in enumerate(obj):
            if isinstance(v, str) and v in MODELS:
                obj[k] = MODELS[v]
            else:
                rename_models(v)


def set_widget(n: dict, idx: int, name: str, value) -> None:
    """Widget-Wert setzen – in widgets_values und (neuere Vorlagen) widgets_values_named."""
    n["widgets_values"][idx] = value
    if isinstance(n.get("widgets_values_named"), dict):
        n["widgets_values_named"][name] = value


def node(g, nid):
    return next(n for n in g["nodes"] if n["id"] == nid)


def subgraph(w, prefix):
    return next(s for s in w["definitions"]["subgraphs"] if s["id"].startswith(prefix))


def finish(w: dict, name: str, keep_subgraphs: set[str]) -> None:
    w["definitions"]["subgraphs"] = [s for s in w["definitions"]["subgraphs"] if s["id"] in keep_subgraphs]
    w["groups"] = []
    rename_models(w)
    path = OUT / name
    path.write_text(json.dumps(w, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"✔ {path.relative_to(REPO)}")


def build_infinitetalk(w: dict) -> None:
    """2 Sprecher × 2 Segmente → 1 Sprecher, 1 Segment (Bild 32 + Audio 24 → Subgraph 188 → Video 162)."""
    drop_nodes(w, {90, 113, 140, 141, 172, 174, 175, 324})
    # Video bekommt die Tonspur direkt vom Audio (statt vom AudioConcat beider Sprecher)
    nid = max(_lk(l)[0] for l in w["links"]) + 1
    nid = max(nid, w.get("last_link_id", 0) + 1)
    cv = node(w, 138)
    a_idx = next(k for k, i in enumerate(cv["inputs"]) if i["name"] == "audio")
    w["links"].append([nid, 24, 0, 138, a_idx, "AUDIO"])
    cv["inputs"][a_idx]["link"] = nid
    node(w, 24)["outputs"][0].setdefault("links", []).append(nid)
    w["last_link_id"] = max(w.get("last_link_id", 0), nid)
    tal = node(w, 188)
    for name in ("mode.mask_1", "mode.mask_2", "audio_1"):
        drop_node_input(w, 188, name)
    set_widget(tal, 0, "mode", "single_speaker")
    sg = subgraph(w, tal["type"][:8])
    drop_nodes(sg, {93})  # zweiter Audio-Encoder
    for name in ("mode.audio_encoder_output_2", "mode.mask_1", "mode.mask_2"):
        drop_node_input(sg, 129, name)
    for name in ("mode.mask_1", "mode.mask_2", "audio_1"):
        drop_subgraph_input(sg, name)
    set_widget(node(sg, 129), 0, "mode", "single_speaker")
    set_widget(node(w, 162), 0, "filename_prefix", "video/vidgen_lipsync")
    finish(w, "video_infinitetalk_lipsync.json", {sg["id"]})


def build_infinitetalk_extend(base: dict, animate_tpl: dict) -> None:
    """Folgesegment: bisheriges Video (LoadVideo 400) → GetVideoComponents 401 → 188.previous_frames.

    InfiniteTalk nimmt davon die letzten 9 Frames als Bewegungskontext und liest das Audio ab
    Frame (len(previous) - 9) – das Audio bleibt also die ganze Passage ab Szenenbeginn."""
    w = copy.deepcopy(base)
    tpl = {n["id"]: n for n in animate_tpl["nodes"]}
    lv, gv = copy.deepcopy(tpl[240]), copy.deepcopy(tpl[288])
    l1 = max(_lk(l)[0] for l in w["links"]) + 1
    l1 = max(l1, w.get("last_link_id", 0) + 1)
    l2 = l1 + 1
    lv.update(id=400, pos=[-900, -400], title="Bisheriges Video (Folgesegment)")
    lv["outputs"][0]["links"] = [l1]
    set_widget(lv, 0, "file", "previous.mp4")
    gv.update(id=401, pos=[-900, 100])
    gv["inputs"][0]["link"] = l1
    for o in gv["outputs"]:
        o["links"] = None
    gv["outputs"][0]["links"] = [l2]
    tal = node(w, 188)
    idx = next(k for k, i in enumerate(tal["inputs"]) if i["name"] == "previous_frames")
    tal["inputs"][idx]["link"] = l2
    w["nodes"] += [lv, gv]
    w["links"] += [[l1, 400, 0, 401, 0, "VIDEO"], [l2, 401, 0, 188, idx, "IMAGE"]]
    w["last_link_id"] = l2
    w["last_node_id"] = max(w.get("last_node_id", 0), 401)
    path = OUT / "video_infinitetalk_lipsync_extend.json"
    path.write_text(json.dumps(w, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"✔ {path.relative_to(REPO)}")


def build_animate(w: dict) -> None:
    """Zwei Durchgänge + Vergleich → ein Durchgang (Figur 189 + Tanzvideo 240 → Subgraph 261 → Video 246)."""
    drop_nodes(w, {603, 291, 292, 536, 537, 538})
    sub = node(w, 261)
    sg = subgraph(w, sub["type"][:8])
    # Werte: [offset, text, ref_strength, text_4, pose_strength, pose_start, pose_end, switch_1,
    #         device_1, dtype_1, value_1, width, height, seed, length, unet, clip, clip_vision, vae]
    set_widget(sub, 9, "dtype_1", "default")  # Pose-Cache nicht in int8 (convrot läuft auf dem Mac nur langsam)
    for n in sg["nodes"]:
        if n["type"] == "WanAnimate2Cache":
            set_widget(n, 1, "dtype", "default")
    # scale_method "area" nutzt adaptive_avg_pool2d – auf MPS nur bei glatt teilbaren Größen
    # ("Adaptive pool MPS: input sizes must be divisible by output sizes") → bilinear
    for n in sg["nodes"]:
        if n["type"] == "ResizeImageMaskNode" and "area" in n["widgets_values"]:
            set_widget(n, n["widgets_values"].index("area"), "scale_method", "bilinear")
    set_widget(node(w, 246), 0, "filename_prefix", "video/vidgen_animate")
    finish(w, "video_wan_animate2_motion.json", {sg["id"]})


def build_birefnet(w: dict) -> None:
    """Vorschau → SaveImage (RGBA-PNG), Masken-Vorschau weg."""
    drop_nodes(w, {20})
    n = node(w, 18)
    n["type"] = "SaveImage"
    n["properties"] = {"Node name for S&R": "SaveImage"}
    n["widgets_values"] = ["vidgen_rmbg"]
    n["widgets_values_named"] = {"filename_prefix": "vidgen_rmbg"}
    finish(w, "image_birefnet_rmbg.json", {s["id"] for s in w["definitions"]["subgraphs"]})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, help="Ordner mit bereits geladenen Vorlagen")
    a = ap.parse_args()
    animate_tpl = load("video_wan_animate2_distilled", a.src)
    build_infinitetalk(load("video_wan2_1_infinitetalk", a.src))
    build_infinitetalk_extend(json.loads((OUT / "video_infinitetalk_lipsync.json").read_text(encoding="utf-8")),
                              animate_tpl)
    build_animate(copy.deepcopy(animate_tpl))
    build_birefnet(load("utility_birefnet_remove_background", a.src))


if __name__ == "__main__":
    main()
