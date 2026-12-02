"""0.2.12: coda trascrizioni (zombie, lavori vecchi, annullamento), log GPU sospetta, cartella del reel, versione."""
import json
import os
import subprocess
import sys
import time

import pytest

from resolve_toolkit import lavoro, montaggio, operazioni


@pytest.fixture
def cartella_lavoro(tmp_path, monkeypatch):
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "lavoro"))
    return tmp_path


def test_zombie_non_e_vivo():
    # figlio che termina subito e non viene raccolto: prima di 0.2.12 os.kill(pid, 0) lo dava per vivo
    p = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    time.sleep(0.5)
    assert montaggio._vivo(p.pid) is False


def test_processo_vivo_e_vivo():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"], start_new_session=True)
    try:
        assert montaggio._vivo(p.pid) is True
    finally:
        p.kill()
        p.wait()


def test_coda_avanza_dopo_zombie(cartella_lavoro, monkeypatch):
    base1 = str(cartella_lavoro / "a.trascrizione")
    base2 = str(cartella_lavoro / "b.trascrizione")
    p = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    time.sleep(0.3)
    avvio = time.time() - 5
    with open(base1 + ".json", "w") as f:
        json.dump({"transcription": []}, f)
    montaggio._scrivi_coda([
        {"file": "/x/a.wav", "base": base1, "pid": p.pid, "avvio": avvio, "messa_in_coda": avvio},
        {"file": "/x/b.wav", "base": base2, "messa_in_coda": time.time()},
    ])
    avviate = []
    monkeypatch.setattr(montaggio, "_avvia_whisper", lambda v, l, m: avviate.append(v["file"]) or v.update(pid=0))
    coda = montaggio._avanza_coda()
    assert [v["file"] for v in coda] == ["/x/b.wav"]
    assert avviate == ["/x/b.wav"]


def test_lavori_vecchi_scartati(cartella_lavoro, monkeypatch):
    vecchio = time.time() - 7 * 3600
    montaggio._scrivi_coda([
        {"file": "/anna/C7618.MP4", "base": str(cartella_lavoro / "c1"), "messa_in_coda": vecchio},
        {"file": "/reel020/x.mp4", "base": str(cartella_lavoro / "c2"), "messa_in_coda": time.time()},
    ])
    monkeypatch.setattr(montaggio, "_avvia_whisper", lambda v, l, m: v)
    coda = montaggio._avanza_coda()
    assert [v["file"] for v in coda] == ["/reel020/x.mp4"]
    assert any("C7618.MP4" in r for r in montaggio.ultime_scartate())


def test_bloccata_fermata(cartella_lavoro, monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        montaggio._scrivi_coda([{"file": "/x/lunga.wav", "base": str(cartella_lavoro / "l"), "pid": p.pid,
                                 "avvio": time.time() - 40 * 60, "stima_s": 30, "messa_in_coda": time.time() - 2400}])
        coda = montaggio._avanza_coda()
        assert coda == []
        time.sleep(0.3)
        assert p.poll() is not None
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()


def test_annulla_trascrizioni(cartella_lavoro):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        montaggio._scrivi_coda([
            {"file": "/anna/REEL 001/video/C7618.MP4", "base": str(cartella_lavoro / "a"), "pid": p.pid,
             "avvio": time.time(), "messa_in_coda": time.time()},
            {"file": "/anna/REEL 001/video/C7619.MP4", "base": str(cartella_lavoro / "b"), "messa_in_coda": time.time()},
            {"file": "/prato/REEL 020/x.mp4", "base": str(cartella_lavoro / "c"), "messa_in_coda": time.time()},
        ])
        r = montaggio.annulla_trascrizioni("/anna")
        assert r["annullate"] == ["C7618.MP4", "C7619.MP4"]
        assert r["rimaste"] == ["/prato/REEL 020/x.mp4"]
        time.sleep(0.3)
        assert p.poll() is not None
        assert montaggio.annulla_trascrizioni()["annullate"] == ["x.mp4"]
        assert montaggio._leggi_coda() == []
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()


def test_log_gpu_sospetta(cartella_lavoro):
    montaggio._annota_gpu_sospetta("/x/a.wav", "parole con lettere 40%", "♪ ♪ ♪")
    testo = open(montaggio._file_log("whisper_gpu_sospette.log")).read()
    assert "/x/a.wav" in testo and "lettere 40%" in testo


@pytest.mark.parametrize("percorso,atteso", [
    ("/V/Prato Pescheria/REEL 020/SHOT/REEL020_PINGPONG_SHOT_v2.mov", "/V/Prato Pescheria/REEL 020"),
    ("/V/Prato Pescheria/REEL 020/video/C7851.MP4", "/V/Prato Pescheria/REEL 020"),
    ("/V/Prato Pescheria/REEL 020/SFX/CLAUDE mix v1/m.wav", "/V/Prato Pescheria/REEL 020"),
    ("/V/Anna/11. NOVEMBRE 2026/REEL 001/video/C7618.MP4", "/V/Anna/11. NOVEMBRE 2026/REEL 001"),
    ("/V/Anna/05. ESOSOMI/video/C5493.MP4", "/V/Anna/05. ESOSOMI"),
    ("/V/Anna/05. ESOSOMI/SHOT/x.mov", "/V/Anna/05. ESOSOMI"),
    ("/V/Reel Instagram/05. X/video/a.mp4", "/V/Reel Instagram/05. X"),
])
def test_radice_reel(percorso, atteso):
    assert operazioni.radice_reel_da_file(percorso) == atteso


def test_trascrizioni_nella_radice_del_reel():
    assert montaggio.cartella_trascrizioni("/V/P/REEL 020/PRATO_4K_020.mp4") == "/V/P/REEL 020/_claude/trascrizioni"
    assert montaggio.cartella_trascrizioni("/V/P/REEL 020/SHOT/s.mov") == "/V/P/REEL 020/_claude/trascrizioni"


def test_versione():
    from resolve_toolkit import __version__
    assert __version__ == "0.2.12"
