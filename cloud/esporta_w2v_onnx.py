#!/usr/bin/env python3
"""Esporta il modello di allineamento italiano (wav2vec2, quello che usa allinea_parole.py) in ONNX fp32,
con i pesi divisi in file da meno di 400 MB (limite di device_commit_files verso il Mac).

Gira nel cloud di Claude, dove torch c'è (cloud/installa.sh). Il risultato va in
"Tokiro 01/Progetti Video 2026/vendor/ml/modelli" e si usa sul Linux del Mac con:
    venv/bin/python allinea_parole.py CLIP.wav --json X.json --onnx modelli/w2v_it.onnx

Prova del 30 nov / 1 dic 2026: tempi identici a WhisperX (0 frame di differenza su 58 parole, 3 clip di
Piero Angela). La versione compressa int8 NON va bene: fino a 93 frame di errore.
"""
import json
import os
import sys

import onnx
import torch
from onnx.external_data_helper import set_external_data
from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

NOME = "jonatasgrosman/wav2vec2-large-xlsr-53-italian"
LIMITE = 330_000_000


def main(cartella: str) -> None:
    os.makedirs(cartella, exist_ok=True)
    modello = Wav2Vec2ForCTC.from_pretrained(NOME).eval()
    proc = Wav2Vec2Processor.from_pretrained(NOME)
    with open(os.path.join(cartella, "vocab.json"), "w") as f:
        json.dump(proc.tokenizer.get_vocab(), f, ensure_ascii=False)
    intero = os.path.join(cartella, "_intero.onnx")
    torch.onnx.export(modello, (torch.randn(1, 64000),), intero, input_names=["audio"], output_names=["logits"],
                      dynamic_axes={"audio": {1: "n"}, "logits": {1: "t"}}, opset_version=17, dynamo=False)
    m = onnx.load(intero)
    k, off = 0, 0
    f = open(os.path.join(cartella, "w2v_it_pesi_0.bin"), "wb")
    for t in m.graph.initializer:
        raw = t.raw_data or onnx.numpy_helper.to_array(t).tobytes()
        if len(raw) < 1024:
            continue
        if off + len(raw) > LIMITE and off > 0:
            f.close()
            k, off = k + 1, 0
            f = open(os.path.join(cartella, f"w2v_it_pesi_{k}.bin"), "wb")
        f.write(raw)
        set_external_data(t, location=f"w2v_it_pesi_{k}.bin", offset=off, length=len(raw))
        for campo in ("raw_data", "float_data", "int64_data"):
            t.ClearField(campo)
        t.data_location = onnx.TensorProto.EXTERNAL
        off += len(raw)
    f.close()
    onnx.save(m, os.path.join(cartella, "w2v_it.onnx"))
    os.remove(intero)
    print(f"{k + 1} file di pesi in {cartella}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "w2v_onnx")
