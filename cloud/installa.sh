#!/usr/bin/env bash
# Installa nel cloud di Claude (Linux) quello che serve a cloud/battute.py e cloud/allinea_parole.py.
# NON va lanciato sul Mac: sul Mac Intel con Python 3.14 torch non si installa.
# Provato il 30 nov 2026 (Python 3.13, 2 CPU). Il disco del cloud è piccolo: niente cache di pip.
set -euo pipefail
VENV="${VENV:-$HOME/venv_ml}"
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
# Beat This! via ONNX: bastano numpy e onnxruntime (niente torch)
"$VENV/bin/pip" install -q --no-cache-dir numpy onnxruntime
# WhisperX (porta con sé torch, circa 6 GB nel venv). Saltabile con SOLO_BATTUTE=1
if [ "${SOLO_BATTUTE:-0}" != "1" ]; then
  "$VENV/bin/pip" install -q --no-cache-dir whisperx
fi
command -v ffmpeg >/dev/null || { echo "Manca ffmpeg"; exit 1; }
echo "Pronto: $VENV/bin/python cloud/battute.py BRANO.wav  |  $VENV/bin/python cloud/allinea_parole.py CLIP.wav --json X.json"
