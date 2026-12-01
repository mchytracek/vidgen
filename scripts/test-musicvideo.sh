#!/usr/bin/env bash
# Kurzer Testlauf der Musikvideo-Workflows gegen das konfigurierte ComfyUI.
#   scripts/test-musicvideo.sh rmbg|lipsync|extend|animate|all  [bild] [audio] [video]
# extend: Folgesegment (45 Frames) an ein vorhandenes Lip-Sync-Video (PREV=…, in input/) anhängen.
# Bild/Audio/Video sind Dateinamen in ComfyUIs input/ (Defaults: siehe unten).
# Ergebnisse: ComfyUI output/vidgen_test/…, Laufzeiten in der Ausgabe.
# Lip-Sync-Format passend zum Bild wählen (Default hochkant 480×832; quer: LIPSYNC_W=832 LIPSYNC_H=480),
# sonst schneidet InfiniteTalk mittig zu und der Mund ist evtl. nicht im Bild.
# Wan Animate: Pose-Cache int8 (~6 GB statt ~12 GB); ANIMATE_CACHE=default|int8|int4.
#   ANIMATE_LEN=Frames (4n+1, Default 33); ANIMATE_CTX=Fensterlänge in Latent-Frames (z. B. 6) schaltet
#   Kontextfenster ein (Speicher sinkt, Laufzeit steigt), ANIMATE_CTX_OVERLAP (Default 3).
set -euo pipefail
cd "$(dirname "$0")/.."
what="${1:-all}"
IMG="${2:-vidgen_tpl-test_charref.png}"
AUD="${3:-martin_ref.wav}"
VID="${4:-vidgen_test_drive.mp4}"
tmp="$(mktemp -d)"
c() { python3 tools/_common.py comfy "$@"; }

run() {  # run <name> <workflow> <timeout> <slot=wert>...
  local name="$1" wf="$2" to="$3"; shift 3
  cp "comfy/workflows/$wf" "$tmp/$name.json"
  c workflow set-slot "$tmp/$name.json" "$@" > "$tmp/$name.slots.json" || { cat "$tmp/$name.slots.json"; return 1; }
  echo "▶ $name ($wf) – Start $(date +%H:%M:%S)"
  local t0=$SECONDS
  if c run --workflow "$tmp/$name.json" --wait --timeout "$to" > "$tmp/$name.run.json"; then
    echo "  ✔ $name in $((SECONDS - t0)) s"
    python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("  →", *(d.get("data") or {}).get("outputs", []))' "$tmp/$name.run.json"
  else
    echo "  ✖ $name nach $((SECONDS - t0)) s"; tail -c 2000 "$tmp/$name.run.json"; return 1
  fi
}

[[ $what == rmbg || $what == all ]] && run rmbg image_birefnet_rmbg.json 600 \
  "17.image=$IMG" "18.filename_prefix=vidgen_test/rmbg"
[[ $what == lipsync || $what == all ]] && run lipsync video_infinitetalk_lipsync.json 7200 \
  "32.image=$IMG" "24.audio=$AUD" "188.text=The character talks to the camera with natural head movement." \
  "188.length=81" "188.noise_seed=42" "149.value=${LIPSYNC_W:-480}" "150.value=${LIPSYNC_H:-832}" \
  "162.filename_prefix=vidgen_test/lipsync"
[[ $what == extend ]] && run extend video_infinitetalk_lipsync_extend.json 7200 \
  "32.image=$IMG" "24.audio=$AUD" "400.file=${PREV:-vidgen_test_prev.mp4}" \
  "188.text=The character talks to the camera with natural head movement." \
  "188.length=45" "188.noise_seed=42" "149.value=${LIPSYNC_W:-480}" "150.value=${LIPSYNC_H:-832}" \
  "162.filename_prefix=vidgen_test/extend"
[[ $what == animate || $what == all ]] && run animate video_wan_animate2_motion.json 7200 \
  "189.image=$IMG" "240.file=$VID" \
  "605.value=Character appearance description: the character from the reference image. Background description: a plain light studio." \
  "604.value=A person doing an energetic street dance." "261.length=${ANIMATE_LEN:-33}" "261.noise_seed=42" \
  "261.dtype_1=${ANIMATE_CACHE:-int8}" \
  ${ANIMATE_CTX:+"261.switch_1=true" "261/257.context_length=$ANIMATE_CTX" "261/257.context_overlap=${ANIMATE_CTX_OVERLAP:-3}"} \
  "246.filename_prefix=vidgen_test/animate"
echo "Fertig (Arbeitsdateien: $tmp)"
