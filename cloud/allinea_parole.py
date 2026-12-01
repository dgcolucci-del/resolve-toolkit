#!/usr/bin/env python3
"""Tempi parola per parola con WhisperX (allineamento forzato wav2vec2), da un testo già trascritto.

Gira NEL CLOUD di Claude, non sul Mac: WhisperX vuole torch, che sul Mac Intel con Python 3.14 non si installa.
Non trascrive di nuovo: prende il TESTO già fatto (trascrizione di Resolve, di whisper.cpp o corretta da
Diego) e trova dove cade ogni parola nell'audio vero. Serve per tagli e sottotitoli: la trascrizione di Resolve
sbaglia i tempi anche di 5-20 frame (15 nov 2026) e whisper metteva la prima parola a 0,0 s (REEL 019).

Uso:
    python allinea_parole.py CLIP.wav --json CLIP.trascrizione.json   # JSON di whisper.cpp (-ojf) o del Toolkit
    python allinea_parole.py CLIP.wav --testo "oggi ti porto a scoprire ..."
    python allinea_parole.py CLIP.wav --json X.json -o CLIP.allineamento.json

Uscita (letta dal Toolkit con tempi_parole_allineati):
    {"metodo": "whisperx_wav2vec2", "lingua": "it", "parole": [{"testo", "inizio_s", "fine_s", "affidabilita"}]}
Le parole che il modello non riesce ad agganciare (numeri scritti in cifre, sigle) prendono tempi
interpolati e "affidabilita": null, così si vedono.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import numpy as np

SR = 16000
# Modello di allineamento per l'italiano da HuggingFace: quello predefinito di WhisperX (VoxPopuli) si scarica
# da download.pytorch.org, che dal cloud di Claude è bloccato (30 nov 2026).
MODELLI = {"it": "jonatasgrosman/wav2vec2-large-xlsr-53-italian"}


def leggi_audio(file: str) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", file, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def segmenti_da_json(percorso: str, durata_s: float) -> list[dict]:
    """Accetta: whisper.cpp -ojf (transcription[].offsets/text), Toolkit (parole[].testo/inizio_s/fine_s),
    whisperX (segments[].text/start/end). Unisce le parole in frasi tagliando sulle pause > 0,6 s."""
    with open(percorso) as f:
        d = json.load(f)
    parole = []
    if "transcription" in d:
        for s in d["transcription"]:
            t = s.get("text", "").strip()
            if t:
                parole.append((t, s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000))
    elif "parole" in d:
        parole = [(p["testo"], p["inizio_s"], p["fine_s"]) for p in d["parole"] if p.get("testo", "").strip()]
    elif "segments" in d:
        return [{"text": s["text"], "start": s["start"], "end": s["end"]} for s in d["segments"]]
    else:
        raise SystemExit("JSON non riconosciuto: servono transcription, parole o segments.")
    if not parole:
        raise SystemExit("Nessuna parola nel JSON.")
    segmenti, cur = [], [parole[0]]
    for p in parole[1:]:
        if p[1] - cur[-1][2] > 0.6:
            segmenti.append(cur)
            cur = [p]
        else:
            cur.append(p)
    segmenti.append(cur)
    out = []
    for s in segmenti:
        out.append({"text": " ".join(w[0] for w in s),
                    "start": max(0.0, s[0][1] - 0.3), "end": min(durata_s, s[-1][2] + 0.3)})
    return out


def interpola(parole: list[dict], durata_s: float) -> None:
    """Parole senza tempi: spazio diviso in parti uguali tra la parola agganciata prima e quella dopo."""
    i = 0
    while i < len(parole):
        if parole[i].get("inizio_s") is not None:
            i += 1
            continue
        j = i
        while j < len(parole) and parole[j].get("inizio_s") is None:
            j += 1
        a = parole[i - 1]["fine_s"] if i > 0 else 0.0
        b = parole[j]["inizio_s"] if j < len(parole) else durata_s
        passo = max(0.0, b - a) / (j - i)
        for k in range(i, j):
            parole[k]["inizio_s"] = round(a + passo * (k - i), 3)
            parole[k]["fine_s"] = round(a + passo * (k - i + 1), 3)
        i = j


# ---------------------------------------------------------------- motore ONNX (niente torch)
# Stesso algoritmo di WhisperX 3.8.6 (alignment.py: pulizia del testo, colonna "jolly" per i caratteri fuori
# vocabolario, get_trellis, backtrack, merge_repeats, parola = primo/ultimo carattere agganciato), con il modello
# wav2vec2 italiano esportato in ONNX. Serve per il Linux dentro il Mac di Diego: lì torch non si installa
# (lo spazio temporaneo è di 3 GB e i file su Tokiro non si possono sostituire), onnxruntime sì.
def _trellis(em: np.ndarray, tok: list[int], blank: int = 0) -> np.ndarray:
    T, N = em.shape[0], len(tok)
    tr = np.empty((T + 1, N + 1), dtype=np.float64)
    tr[0, 0] = 0
    tr[1:, 0] = np.cumsum(em[:, blank])
    tr[0, -N:] = -np.inf
    tr[-N:, 0] = np.inf
    tk = np.asarray(tok)
    for t in range(T):
        tr[t + 1, 1:] = np.maximum(tr[t, 1:] + em[t, blank], tr[t, :-1] + em[t, tk])
    return tr


def _backtrack(tr: np.ndarray, em: np.ndarray, tok: list[int], blank: int = 0):
    j = tr.shape[1] - 1
    t_start = int(np.argmax(tr[:, j]))
    path = []
    for t in range(t_start, 0, -1):
        stayed = tr[t - 1, j] + em[t - 1, blank]
        changed = tr[t - 1, j - 1] + em[t - 1, tok[j - 1]]
        prob = float(np.exp(em[t - 1, tok[j - 1] if changed > stayed else blank]))
        path.append((j - 1, t - 1, prob))
        if changed > stayed:
            j -= 1
            if j == 0:
                break
    else:
        return None
    return path[::-1]


def _merge_repeats(path):
    segs, i1 = [], 0
    while i1 < len(path):
        i2 = i1
        while i2 < len(path) and path[i1][0] == path[i2][0]:
            i2 += 1
        segs.append((path[i1][1], path[i2 - 1][1] + 1, sum(p[2] for p in path[i1:i2]) / (i2 - i1)))
        i1 = i2
    return segs


def _log_softmax(x: np.ndarray) -> np.ndarray:
    m = x.max(axis=-1, keepdims=True)
    return x - m - np.log(np.exp(x - m).sum(axis=-1, keepdims=True))


def allinea_onnx(file: str, segmenti: list[dict], modello_onnx: str, vocab_json: str) -> dict:
    import onnxruntime as ort
    audio = leggi_audio(file)
    durata = len(audio) / SR
    with open(vocab_json) as f:
        dizionario = {k.lower(): v for k, v in json.load(f).items()}
    blank = dizionario.get("<pad>", dizionario.get("[pad]", 0))
    sess = ort.InferenceSession(modello_onnx, providers=["CPUExecutionProvider"])
    parole = []
    for seg in segmenti:
        testo = seg["text"].strip()
        t1, t2 = float(seg["start"]), float(seg["end"])
        pulito, idx = [], []
        for cdx, ch in enumerate(testo):
            c = ch.lower().replace(" ", "|")
            if c in dizionario or c not in (" ", "|"):
                pulito.append(c)
                idx.append(cdx)
        parole_seg = [w for w in testo.split(" ") if w.strip()]
        onda = audio[int(t1 * SR):int(t2 * SR)]
        if len(onda) < 400:
            onda = np.pad(onda, (0, 400 - len(onda)))
        em = _log_softmax(sess.run(["logits"], {"audio": onda[None].astype(np.float32)})[0][0])
        if any(c not in dizionario for c in pulito):
            nb = np.ones(em.shape[1], bool)
            nb[blank] = False
            em = np.concatenate([em, em[:, nb].max(axis=1, keepdims=True)], axis=1)
            jolly = em.shape[1] - 1
        else:
            jolly = None
        tok = [dizionario.get(c, jolly) for c in pulito]
        path = _backtrack(_trellis(em, tok, blank), em, tok, blank) if tok else None
        if not path:
            parole += [{"testo": w, "inizio_s": None, "fine_s": None, "affidabilita": None} for w in parole_seg]
            continue
        cs = _merge_repeats(path)
        ratio = (t2 - t1) / em.shape[0]
        car = {}
        for k, cdx in enumerate(idx):
            a, b, sc = cs[k]
            car[cdx] = (round(a * ratio + t1, 3), round(b * ratio + t1, 3), sc)
        # parole: caratteri tra gli spazi del testo originale
        pos = 0
        for w in testo.split(" "):
            if not w.strip():
                pos += len(w) + 1
                continue
            dentro = [car[c] for c in range(pos, pos + len(w)) if c in car]
            pos += len(w) + 1
            if dentro:
                parole.append({"testo": w.strip(), "inizio_s": min(d[0] for d in dentro),
                               "fine_s": max(d[1] for d in dentro),
                               "affidabilita": round(float(np.mean([d[2] for d in dentro])), 3)})
            else:
                parole.append({"testo": w.strip(), "inizio_s": None, "fine_s": None, "affidabilita": None})
    interpola(parole, durata)
    return {"metodo": "whisperx_wav2vec2", "motore": "onnx", "lingua": "it",
            "modello_allineamento": os.path.basename(modello_onnx), "file": os.path.basename(file),
            "durata_s": round(durata, 3), "parole": parole,
            "parole_interpolate": [p["testo"] for p in parole if p["affidabilita"] is None],
            "parole_deboli": [p["testo"] for p in parole if p["affidabilita"] is not None and p["affidabilita"] < 0.3]}


def allinea(file: str, segmenti: list[dict], lingua: str = "it", dispositivo: str = "cpu", modello_nome: str = "") -> dict:
    import whisperx
    import whisperx.alignment as wa

    class _FraseUnica:  # WhisperX divide le frasi con NLTK punkt_tab, che dal cloud non si scarica (30 nov 2026):
        def span_tokenize(self, t):  # i segmenti sono già tagliati sulle pause, quindi una frase per segmento
            return [(0, len(t))]
    wa.nltk_load = lambda *a, **k: _FraseUnica()
    audio = leggi_audio(file)
    durata = len(audio) / SR
    modello_nome = modello_nome or MODELLI.get(lingua)
    modello, meta = whisperx.load_align_model(language_code=lingua, device=dispositivo, model_name=modello_nome)
    res = whisperx.align(segmenti, modello, meta, audio, dispositivo, return_char_alignments=False)
    parole = []
    for s in res["segments"]:
        for w in s.get("words", []):
            testo = w.get("word", "").strip()
            if not testo:
                continue
            ok = "start" in w and "end" in w
            parole.append({"testo": testo,
                           "inizio_s": round(float(w["start"]), 3) if ok else None,
                           "fine_s": round(float(w["end"]), 3) if ok else None,
                           "affidabilita": round(float(w["score"]), 3) if ok and "score" in w else None})
    interpola(parole, durata)
    deboli = [p["testo"] for p in parole if p["affidabilita"] is not None and p["affidabilita"] < 0.3]
    return {"metodo": "whisperx_wav2vec2", "lingua": lingua,
            "modello_allineamento": modello_nome or "predefinito WhisperX",
            "file": os.path.basename(file), "durata_s": round(durata, 3), "parole": parole,
            "parole_interpolate": [p["testo"] for p in parole if p["affidabilita"] is None],
            "parole_deboli": deboli}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--json", help="trascrizione esistente (whisper.cpp, Toolkit o whisperX)")
    g.add_argument("--testo", help="testo della clip, tutto in una riga")
    ap.add_argument("--lingua", default="it")
    ap.add_argument("--modello", default="", help="modello wav2vec2 HuggingFace (predefinito per l'italiano: jonatasgrosman)")
    ap.add_argument("--onnx", default="", help="modello wav2vec2 in ONNX: allinea senza torch (Linux del Mac)")
    ap.add_argument("--vocab", default="", help="vocab.json del modello ONNX (predefinito: accanto al modello)")
    ap.add_argument("-o", "--uscita", default="")
    a = ap.parse_args(argv)
    durata = len(leggi_audio(a.file)) / SR
    segmenti = segmenti_da_json(a.json, durata) if a.json else [{"text": a.testo, "start": 0.0, "end": durata}]
    if a.onnx:
        res = allinea_onnx(a.file, segmenti, a.onnx, a.vocab or os.path.join(os.path.dirname(a.onnx), "vocab.json"))
    else:
        res = allinea(a.file, segmenti, a.lingua, modello_nome=a.modello)
    uscita = a.uscita or os.path.splitext(a.file)[0] + ".allineamento.json"
    with open(uscita, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({"uscita": uscita, "parole": len(res["parole"]), "interpolate": res["parole_interpolate"],
                      "deboli": res["parole_deboli"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
