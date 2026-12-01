#!/usr/bin/env bash
# Modelle und Custom Nodes für Musikvideos – auf dem Rechner, auf dem ComfyUI läuft.
# Mac-tauglich: keine fp8-Dateien (laden auf MPS nicht); Wan Animate als int8 (Speicher).
#
#   scripts/models-musicvideo.sh --lipsync    # InfiniteTalk (Wan 2.1, ~56 GB inkl. gemeinsamer Dateien)
#   scripts/models-musicvideo.sh --animate    # Wan Animate 2 Distill int8 (~30 GB inkl. gemeinsamer Dateien)
#   scripts/models-musicvideo.sh --rmbg       # BiRefNet (eingebaut) + ComfyUI-RMBG (SAM 2, Video-Freistellen)
#   scripts/models-musicvideo.sh --all
#
# Pfade: COMFYUI_PATH (Default ~/Applications/ComfyUI), COMFY_PYTHON (Default: python3).
# Abgebrochene Downloads einfach erneut starten (curl -C -).
set -euo pipefail
COMFY="${COMFYUI_PATH:-$HOME/Applications/ComfyUI}"
PY="${COMFY_PYTHON:-python3}"
M="$COMFY/models"
HF="https://huggingface.co"
[[ -d "$M" ]] || { echo "✖ $M nicht gefunden – COMFYUI_PATH setzen"; exit 1; }
[[ $# -gt 0 ]] || { sed -n '2,12p' "$0"; exit 1; }

get() {  # get <ordner> <url> [dateiname]
  local dir="$M/$1" url="$2" name="${3:-$(basename "$2")}"
  mkdir -p "$dir"
  if [[ -f "$dir/$name" && ! -f "$dir/$name.part" ]]; then echo "  ✔ $1/$name"; return; fi
  echo "  ↓ $1/$name"
  touch "$dir/$name.part"
  curl -fL -C - --retry 5 --retry-delay 5 -o "$dir/$name" "$url"
  rm -f "$dir/$name.part"
}

shared() {  # von InfiniteTalk und Wan Animate 2 gemeinsam genutzt
  echo "▶ Gemeinsame Wan-Dateien"
  get text_encoders "$HF/Comfy-Org/Wan-Animate-2/resolve/main/text_encoders/umt5_xxl_fp16.safetensors"          # 11,4 GB (statt fp8)
  get clip_vision   "$HF/Comfy-Org/Wan-Animate-2/resolve/main/clip_vision/clip_vision_h.safetensors"
  get vae           "$HF/Comfy-Org/Wan-Animate-2/resolve/main/vae/Wan2_1_VAE_bf16.safetensors"
  get loras         "$HF/Comfy-Org/Wan-Animate-2/resolve/main/loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"
}

lip=0; ani=0; rmbg=0
for arg in "$@"; do  # ohne case-Fallthrough (;;&), damit es mit macOS-Bash 3.2 läuft
  case "$arg" in
    --lipsync) lip=1 ;;
    --animate) ani=1 ;;
    --rmbg) rmbg=1 ;;
    --all) lip=1; ani=1; rmbg=1 ;;
    *) echo "✖ unbekannt: $arg"; exit 1 ;;
  esac
done

if [[ $lip == 1 || $ani == 1 ]]; then shared; fi
if [[ $lip == 1 ]]; then
  echo "▶ InfiniteTalk (Lip-Sync, Template video_wan2_1_infinitetalk)"
  get diffusion_models "$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/diffusion_models/wan2.1_i2v_480p_14B_bf16.safetensors"   # 32,8 GB (statt fp8_scaled_KJ)
  get model_patches    "$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/model_patches/wan2.1_infiniteTalk_single_fp16.safetensors"  # 5,1 GB
  get model_patches    "$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/model_patches/wan2.1_infiniteTalk_multi_fp16.safetensors"   # 5,1 GB
  get audio_encoders   "$HF/Kijai/wav2vec2_safetensors/resolve/main/wav2vec2-chinese-base_fp16.safetensors"
fi
if [[ $ani == 1 ]]; then
  echo "▶ Wan Animate 2 Distill int8 (Motion Transfer, Template 'Wan Animate 2 Distilled')"
  # int8 statt bf16: bf16 (32,8 GB) + Text-Encoder + Pose-Cache passten nicht in 96 GB
  get diffusion_models "$HF/Comfy-Org/Wan-Animate-2/resolve/main/diffusion_models/wan_animate_2_distill_int8_convrot.safetensors"   # 16,7 GB
fi
if [[ $rmbg == 1 ]]; then
  echo "▶ BiRefNet (in ComfyUI eingebaut, Workflow image_birefnet_rmbg.json)"
  get background_removal "$HF/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors"
  echo "▶ ComfyUI-RMBG (BiRefNet, SAM 2/3, VRMBG-Video; Modelle lädt der Node beim ersten Lauf)"
  if [[ -d "$COMFY/custom_nodes/ComfyUI-RMBG" ]]; then
    git -C "$COMFY/custom_nodes/ComfyUI-RMBG" pull --ff-only
  else
    git clone https://github.com/1038lab/ComfyUI-RMBG "$COMFY/custom_nodes/ComfyUI-RMBG"
  fi
  req="$COMFY/custom_nodes/ComfyUI-RMBG/requirements.txt"
  if [[ "$(uname)" == Darwin ]]; then
    # onnxruntime-gpu (CUDA) und decord gibt es für macOS/Apple Silicon nicht als Paket;
    # onnxruntime (CPU/CoreML) reicht, decord nur für SAM 3 auf Video (Ersatz: eva-decord).
    # protobuf<6 nicht übernehmen: es stuft protobuf herunter, dann lädt onnx nicht mehr
    # (bricht u. a. ComfyUI_Fill-ChatterBox über s3tokenizer).
    grep -vE '^(onnxruntime-gpu|decord|protobuf)\b' "$req" > "${TMPDIR:-/tmp}/rmbg-req-mac.txt"
    req="${TMPDIR:-/tmp}/rmbg-req-mac.txt"
  fi
  "$PY" -m pip install -r "$req"
  if [[ "$(uname)" == Darwin ]]; then "$PY" -m pip install eva-decord || echo "  (eva-decord nicht installierbar – nur SAM 3 auf Video betroffen)"; fi
fi
echo
echo "Fertig. ComfyUI neu starten (mit --gpu-only). In den Templates die fp8/int8-Lader auf die"
echo "bf16/fp16-Dateien umstellen (macht scripts/build-musicvideo-workflows.py)."
