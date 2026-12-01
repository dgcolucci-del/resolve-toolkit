"""0.2.11: Beat This! (secondo parere su BPM e primo battito), WhisperX (tempi parola), whisper con Metal."""
import importlib.util
import json
import os
import wave

import numpy as np
import pytest

from resolve_toolkit import montaggio, musica
from resolve_toolkit.connessione import ErroreToolkit

QUI = os.path.dirname(__file__)
CLOUD = os.path.join(QUI, "..", "cloud")


def _carica(nome):
    spec = importlib.util.spec_from_file_location(nome, os.path.join(CLOUD, nome + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- musica
def test_fase_da_primi_battiti():
    b = np.arange(0, 40) * 0.5
    d = b[2::4] + 0.02
    v = musica.fase_da_primi_battiti(b, d, 4)
    assert v["fase"] == 2 and v["accordo"] == 1.0 and v["voti"][2] == len(d)


def test_sfasamento_griglie():
    b = np.arange(0, 40) * 0.5
    assert musica.sfasamento_griglie(b, b + 0.01)["sfasate"] is False
    s = musica.sfasamento_griglie(b, b + 0.25)
    assert s["sfasate"] is True and abs(abs(s["sfasamento_ms"]) - 250) < 1


def test_leggi_beat_this(tmp_path):
    p = tmp_path / "bt.json"
    battute = list(np.arange(0, 20) * 2.0)
    battute[5] += 0.5  # una battuta storta non sposta il BPM
    p.write_text(json.dumps({"metodo": "beat_this_final0_onnx", "battiti_s": [], "battute_s": battute,
                             "battiti_per_battuta": 4}))
    r = musica.leggi_beat_this(str(p))
    assert r["bpm_dalle_battute"] == 120.0 and r["battute_regolari"] < 1
    p.write_text(json.dumps({"metodo": "altro"}))
    with pytest.raises(ErroreToolkit):
        musica.leggi_beat_this(str(p))


def _click(path, sr=22050, dur=30, t0=0.5, per=0.5):
    y = np.zeros(sr * dur, dtype=np.float32)
    n = int(0.08 * sr)
    tt = np.arange(n) / sr
    k = 0
    while t0 + k * per < dur - 0.2:
        s = int((t0 + k * per) * sr)
        y[s:s + n] += (np.sin(2 * np.pi * 60 * tt) * np.exp(-tt * 25) * (1.0 if k % 4 == 0 else 0.6))[: len(y) - s]
        k += 1
    y /= np.abs(y).max() * 1.2
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((y * 32767).astype(np.int16).tobytes())


def test_analizza_brano_con_beat_this(tmp_path):
    f = tmp_path / "click.wav"
    _click(f)
    base = musica.analizza_brano(str(f), 120)
    b = np.array(base["battiti_s"])
    # stessi battiti, primi di battuta sulla fase 1: la fase deve venire da Beat This!
    bt = tmp_path / "bt.json"
    bt.write_text(json.dumps({"metodo": "beat_this_final0_onnx", "battiti_s": b.tolist(),
                              "battute_s": b[1::4].tolist(), "battiti_per_battuta": 4}))
    r = musica.analizza_brano(str(f), 120, str(bt))
    sp = r["secondo_parere"]
    assert sp["fase_primo_battito_da"] == "beat_this" and sp["sfasate"] is False
    assert r["battute_s"][0] == pytest.approx(b[1], abs=0.002)
    assert sp["due_metodi_concordano"] and r["esito"] == "ok"
    # griglia sfasata di un quarto di battito: si chiede di ascoltare
    bt.write_text(json.dumps({"metodo": "beat_this_final0_onnx", "battiti_s": (b + 0.125).tolist(),
                              "battute_s": (b[::4] + 0.125).tolist(), "battiti_per_battuta": 4}))
    r = musica.analizza_brano(str(f), 120, str(bt))
    assert r["esito"] == "griglie_da_verificare_all_ascolto"
    assert r["secondo_parere"]["fase_primo_battito_da"] == "cambio_armonico"
    assert "battiti_beat_this_s" in r["secondo_parere"]


# ---------------------------------------------------------------- tempi parola
def _allineamento(tmp_path, parole):
    p = tmp_path / "x.allineamento.json"
    p.write_text(json.dumps({"metodo": "whisperx_wav2vec2", "parole": parole, "parole_interpolate": [],
                             "parole_deboli": []}))
    return str(p)


def test_tempi_parole_allineati_e_confronto(tmp_path):
    a = _allineamento(tmp_path, [{"testo": "Oggi", "inizio_s": 1.2, "fine_s": 1.6, "affidabilita": 0.9},
                                 {"testo": "ti", "inizio_s": 1.76, "fine_s": 1.89, "affidabilita": 0.8}])
    w = tmp_path / "w.json"
    w.write_text(json.dumps({"transcription": [{"text": " Oggi", "offsets": {"from": 0, "to": 590}},
                                               {"text": " ti", "offsets": {"from": 1760, "to": 1890}}]}))
    r = montaggio.tempi_parole_allineati(a, fps=25, confronta_con=str(w))
    assert r["parole"][0]["inizio_frame"] == 30
    assert r["esito"] == "tempi_diversi"
    assert [d["parola"] for d in r["confronto"]["oltre_soglia"]] == ["Oggi"]
    assert r["confronto"]["oltre_soglia"][0]["differenza_frame"] == -30


def test_tempi_parole_formato_sbagliato(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"metodo": "altro"}))
    with pytest.raises(ErroreToolkit):
        montaggio.tempi_parole_allineati(str(p))


# ---------------------------------------------------------------- whisper con Metal
def test_scegli_whisper(tmp_path, monkeypatch):
    monkeypatch.setattr(montaggio, "WHISPER_METAL", str(tmp_path / "nessuno"))
    assert montaggio.scegli_whisper()[2] is False
    w = tmp_path / "whisper.cpp"
    (w / "build/bin").mkdir(parents=True)
    (w / "models").mkdir()
    (w / "build/bin/whisper-cli").write_text("")
    (w / "models/ggml-large-v3.bin").write_text("")
    monkeypatch.setattr(montaggio, "WHISPER_METAL", str(w))
    cli, mod, gpu = montaggio.scegli_whisper()
    assert gpu and cli.startswith(str(w))
    assert montaggio.scegli_whisper(forza_cpu=True)[2] is False


# ---------------------------------------------------------------- script del cloud (parti senza torch)
def test_cloud_interpola_e_segmenti(tmp_path):
    ap = _carica("allinea_parole")
    parole = [{"testo": "a", "inizio_s": 0.0, "fine_s": 0.5}, {"testo": "7", "inizio_s": None, "fine_s": None},
              {"testo": "kW", "inizio_s": None, "fine_s": None}, {"testo": "b", "inizio_s": 1.5, "fine_s": 2.0}]
    ap.interpola(parole, 3.0)
    assert parole[1]["inizio_s"] == 0.5 and parole[2]["fine_s"] == 1.5
    w = tmp_path / "w.json"
    w.write_text(json.dumps({"transcription": [
        {"text": " uno", "offsets": {"from": 0, "to": 400}}, {"text": " due", "offsets": {"from": 400, "to": 800}},
        {"text": " tre", "offsets": {"from": 2000, "to": 2400}}]}))
    seg = ap.segmenti_da_json(str(w), 3.0)
    assert [s["text"] for s in seg] == ["uno due", "tre"]


def test_cloud_battute_parti_numpy():
    bt = _carica("battute")
    spect = np.zeros((4000, 128), dtype=np.float32)
    chunks, starts = bt.split_piece(spect)
    assert all(len(c) == bt.CHUNK for c in chunks) and starts[0] == -bt.BORDO
    assert starts[-1] == len(spect) - (bt.CHUNK - bt.BORDO)
    logit = np.full(100, -5.0, dtype=np.float32)
    logit[[10, 11, 50]] = [2.0, 2.0, 1.0]
    p = bt.picchi(logit)
    assert list(bt.deduplica(p)) == [10.5, 50.0]


def test_cloud_allineatore_onnx_trellis():
    ap = _carica("allinea_parole")
    # 3 token (1,2,3) in 9 frame: emissione netta, blank=0 tra un token e l'altro
    T, V = 9, 4
    em = np.full((T, V), -10.0)
    for t, v in enumerate([0, 1, 1, 0, 2, 0, 0, 3, 0]):
        em[t, v] = 0.0
    tok = [1, 2, 3]
    path = ap._backtrack(ap._trellis(em, tok), em, tok)
    segs = ap._merge_repeats(path)
    assert [s[0] for s in segs] == [1, 4, 7]
