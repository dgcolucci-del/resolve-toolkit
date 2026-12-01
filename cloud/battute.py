#!/usr/bin/env python3
"""Battiti e primi battiti di battuta con Beat This! (CPJKU, ISMIR 2024, licenza MIT).

Gira NEL CLOUD di Claude, non sul Mac: il Toolkit (Mac Intel, Python 3.14) non può installare torch.
Usa l'export ONNX del checkpoint final0 (musetric/beat-this-onnx, revisione fissata sotto): niente torch,
solo numpy + onnxruntime. Pre e post-elaborazione rifatte come nel codice originale
(beat_this/inference.py: split_piece, aggregate_prediction keep_first; postprocessor "minimal").

Uso:
    python battute.py BRANO.wav [--bpm-artlist 124] [-o battute.json]

Uscita (JSON letto dal Toolkit con analizza_brano(..., battiti_json=...)):
    {"metodo": "beat_this_final0_onnx", "battiti_s": [...], "battute_s": [...], "bpm": 124.0, ...}
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request

import numpy as np

REPO = "musetric/beat-this-onnx"
REVISIONE = "25308706dda545c0d5950065bb0604ad71bcf1f5"
SHA_ONNX = "1337dc6c21257ed6b803418efc320df42b5d8eb296ef16648ef60457cd4b9e55"
CARTELLA_MODELLO = os.environ.get("BEAT_THIS_MODELLI") or os.path.expanduser("~/.cache/beat_this_onnx")

SR, N_FFT, HOP, FPS = 22050, 1024, 441, 50.0
CHUNK, BORDO = 1500, 6


def scarica_modello() -> str:
    os.makedirs(CARTELLA_MODELLO, exist_ok=True)
    for nome in ("beat_this.onnx", "mel-filterbank.bin", "config.json"):
        dest = os.path.join(CARTELLA_MODELLO, nome)
        if not os.path.exists(dest):
            url = f"https://huggingface.co/{REPO}/resolve/{REVISIONE}/{nome}"
            urllib.request.urlretrieve(url, dest + ".part")
            os.replace(dest + ".part", dest)
    import hashlib
    h = hashlib.sha256(open(os.path.join(CARTELLA_MODELLO, "beat_this.onnx"), "rb").read()).hexdigest()
    if h != SHA_ONNX:
        raise SystemExit(f"beat_this.onnx con impronta diversa ({h}): non lo uso.")
    return CARTELLA_MODELLO


def leggi_audio(file: str) -> np.ndarray:
    """22050 Hz, media dei canali (NON ffmpeg -ac 1: è più forte di √2 e sposta i battiti)."""
    cmd = ["ffmpeg", "-v", "error", "-i", file, "-vn", "-af", "aresample=resampler=soxr",
           "-ar", str(SR), "-f", "f32le", "-"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=channels", "-of", "csv=p=0", file], capture_output=True, text=True, check=True)
    canali = int(probe.stdout.strip().split(",")[0] or 1)
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    if canali > 1:
        x = x[: len(x) // canali * canali].reshape(-1, canali).mean(axis=1)
    return x.astype(np.float32)


def log_mel(x: np.ndarray, filtri: np.ndarray) -> np.ndarray:
    """Come torchaudio MelSpectrogram(center=True, reflect, hann periodica, normalized='frame_length', power=1)."""
    pad = N_FFT // 2
    x = np.pad(x, (pad, pad), mode="reflect")
    n = 1 + (len(x) - N_FFT) // HOP
    finestra = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)  # periodica
    out = np.empty((n, N_FFT // 2 + 1), dtype=np.float32)
    for i in range(0, n, 4096):
        idx = np.arange(i, min(n, i + 4096))
        frames = np.stack([x[j * HOP:j * HOP + N_FFT] for j in idx]) * finestra
        out[idx] = np.abs(np.fft.rfft(frames, axis=1)) / np.sqrt(N_FFT)
    return np.log1p(1000.0 * (out @ filtri)).astype(np.float32)


def split_piece(spect: np.ndarray):
    starts = np.arange(-BORDO, len(spect) - BORDO, CHUNK - 2 * BORDO)
    if len(spect) > CHUNK - 2 * BORDO:
        starts[-1] = len(spect) - (CHUNK - BORDO)
    chunks = []
    for s in starts:
        c = spect[max(s, 0):min(s + CHUNK, len(spect))]
        sx, dx = max(0, -s), max(0, min(BORDO, s + CHUNK - len(spect)))
        chunks.append(np.pad(c, ((sx, dx), (0, 0))))
    return chunks, starts


def predici(spect: np.ndarray, sessione) -> tuple[np.ndarray, np.ndarray]:
    chunks, starts = split_piece(spect)
    pred = []
    for c in chunks:
        lung = len(c)
        if lung < CHUNK:  # il grafo vuole sempre [1, 1500, 128]: zeri in coda, poi maschera
            c = np.pad(c, ((0, CHUNK - lung), (0, 0)))
        b, d = sessione.run(["beat", "downbeat"], {"spect": c[None].astype(np.float32)})
        pred.append((b[0][:lung], d[0][:lung]))
    beat = np.full(len(spect), -1000.0, dtype=np.float32)
    down = np.full(len(spect), -1000.0, dtype=np.float32)
    for s, (b, d) in reversed(list(zip(starts, pred))):  # keep_first
        b, d = b[BORDO:-BORDO], d[BORDO:-BORDO]
        a = s + BORDO
        fine = min(a + len(b), len(spect))
        da = max(0, -a)
        beat[max(a, 0):fine] = b[da:da + fine - max(a, 0)]
        down[max(a, 0):fine] = d[da:da + fine - max(a, 0)]
    return beat, down


def deduplica(picchi, larghezza=1) -> np.ndarray:
    out, it = [], iter(int(p) for p in picchi)
    try:
        p = next(it)
    except StopIteration:
        return np.array([])
    c = 1
    for p2 in it:
        if p2 - p <= larghezza:
            c += 1
            p += (p2 - p) / c
        else:
            out.append(p)
            p, c = p2, 1
    out.append(p)
    return np.array(out, dtype=float)


def picchi(logit: np.ndarray) -> np.ndarray:
    pad = np.pad(logit, 3, constant_values=-1000.0)
    massimo = np.max(np.stack([pad[i:i + len(logit)] for i in range(7)]), axis=0)  # max_pool1d(7, 1, 3)
    return np.nonzero((logit == massimo) & (logit > 0))[0]


def analizza(file: str, bpm_artlist: float | None = None) -> dict:
    import onnxruntime as ort
    cartella = scarica_modello()
    filtri = np.fromfile(os.path.join(cartella, "mel-filterbank.bin"), dtype=np.float32).reshape(513, 128)
    x = leggi_audio(file)
    spect = log_mel(x, filtri)
    sess = ort.InferenceSession(os.path.join(cartella, "beat_this.onnx"), providers=["CPUExecutionProvider"])
    beat, down = predici(spect, sess)
    t_b = deduplica(picchi(beat)) / FPS
    t_d = deduplica(picchi(down)) / FPS
    if len(t_b):
        t_d = np.unique([t_b[np.argmin(np.abs(t_b - d))] for d in t_d])
    out = {"metodo": "beat_this_final0_onnx", "modello": f"{REPO}@{REVISIONE[:10]}", "file": os.path.basename(file),
           "durata_s": round(len(x) / SR, 3), "battiti_s": [round(float(t), 3) for t in t_b],
           "battute_s": [round(float(t), 3) for t in t_d]}
    if len(t_b) >= 8:
        periodo = float(np.polyfit(np.arange(len(t_b)), t_b, 1)[0])
        out["bpm"] = round(60 / periodo, 2)
        out["irregolarita_battiti"] = round(float(np.std(np.diff(t_b)) / periodo), 3)
        if len(t_d) >= 2:
            # quanti battiti tra due primi-di-battuta consecutivi (di solito 4)
            idx = [int(np.argmin(np.abs(t_b - d))) for d in t_d]
            passi = np.diff(idx)
            out["battiti_per_battuta"] = int(np.bincount(passi).argmax()) if len(passi) else None
    if bpm_artlist and out.get("bpm"):
        out["bpm_artlist"] = bpm_artlist
        out["coincide_con_artlist"] = any(abs(out["bpm"] * m - bpm_artlist) <= 0.5 for m in (1, 2, 0.5))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("--bpm-artlist", type=float, default=None)
    ap.add_argument("-o", "--uscita", default="")
    a = ap.parse_args(argv)
    res = analizza(a.file, a.bpm_artlist)
    testo = json.dumps(res, ensure_ascii=False, indent=1)
    if a.uscita:
        with open(a.uscita, "w") as f:
            f.write(testo)
    print(json.dumps({k: v for k, v in res.items() if k not in ("battiti_s", "battute_s")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
