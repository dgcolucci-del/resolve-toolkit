"""0.2.16 (6 dic 2026, Palazzo41 REEL 004 MasterGrade_Pro): errori del Toolkit nella sessione.
- inserisci_clip bloccava la safe zone PNG su V7 ("durata 150 invece di 1"): immagine fissa tagliata a 1 frame;
- dopo render_di_prova Resolve restava sulla pagina Deliver e i click per la pagina Color finivano altrove;
- verifica_render_prova dava solo i PNG: il flash B/N della clip 14 si è controllato a mano con ffmpeg sul Mac;
- dopo l'Audio Assistant gli SFX erano a −15 e coperti dalla musica, ma chiudi_audio guardava solo il LUFS."""
import shutil
import subprocess
import wave

import numpy as np
import pytest

from resolve_toolkit import audio, calibrazione, connessione, effetti, immagini, lavoro, misure_audio, operazioni, regole
from resolve_toolkit.stato import fotografia
from finto_resolve import FintaTimeline, FintoItem, FintoMPI, FintoResolve


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrazione, "FILE", str(tmp_path / "cal.json"))
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(effetti, "CARTELLA_COMP", str(tmp_path / "comp"))
    monkeypatch.setattr(immagini, "CARTELLA_TEMP", str(tmp_path / "temp"))
    monkeypatch.setattr(operazioni, "ATTESA_PAGINA_S", 0)
    monkeypatch.setattr(regole, "FILE_UTENTE", str(tmp_path / "nessuno.json"))
    r = FintoResolve()
    t = r.p._aggiungi(FintaTimeline("P41_004_REEL_MasterGrade_Pro", inizio=108000, fps="30"))
    reel = tmp_path / "REEL 004"
    (reel / "video").mkdir(parents=True)
    (reel / "_claude").mkdir()
    mpi = FintoMPI("C7420.MP4", path=str(reel / "video") + "/", fps="25")
    t.tracce["video"][0] += [FintoItem("C7420.MP4", 108000, 108587, 30, mpi)]
    for _ in range(6):
        t.tracce["video"].append([])
    connessione.imposta_resolve(r)
    yield r, t, reel
    connessione.imposta_resolve(None)


def _safezone(reel):
    m = FintoMPI("P41_004_SAFEZONE.png", path=str(reel / "_claude") + "/", fps="30")
    m.props.update({"Type": "Still", "Frames": "1"})
    return m


def _append_come_resolve(r, durata_immagini=lambda: 150):
    """Resolve vero: un'immagine fissa entra con la durata standard delle immagini, qualunque endFrame."""
    mp = r.p.mp
    originale = mp.AppendToTimeline

    def append(infos):
        out = originale(infos)
        for it, info in zip(out, infos):
            if str(info["mediaPoolItem"].GetClipProperty("Type") or "") == "Still":
                it.fine = it.inizio + durata_immagini()
        return out
    mp.AppendToTimeline = append


def test_safezone_png_non_piu_bloccata(ambiente):
    r, t, reel = ambiente
    r.p.radice.clip.append(_safezone(reel))
    _append_come_resolve(r)
    out = operazioni.inserisci_clip(fotografia()["impronta"], "P41_004_SAFEZONE.png", 0, 587, 7, 0)
    assert out["esito"] == "da_allungare"
    assert out["inizio"] == 108000 and out["durata"] == 150 and out["durata_chiesta"] == 587
    assert "bordo destro" in out["come_finire"] and "01:00:19:17" in out["come_finire"]
    assert len(t.tracce["video"][6]) == 1  # la clip resta, niente annullato
    assert len(t.tracce["video"][0]) == 1  # il montaggio non è stato toccato


def test_safezone_con_durata_immagini_impostabile(ambiente):
    r, t, reel = ambiente
    r.p.radice.clip.append(_safezone(reel))
    impostazioni = {"timelineFrameRate": "30", "timelineStillsDuration": "150"}
    r.p.GetSetting = lambda k=None: dict(impostazioni) if k is None else impostazioni.get(k)

    def set_(k, v):
        impostazioni[k] = v
        return True
    r.p.SetSetting = set_
    _append_come_resolve(r, lambda: int(impostazioni["timelineStillsDuration"]))
    out = operazioni.inserisci_clip(fotografia()["impronta"], "P41_004_SAFEZONE.png", 0, 587, 7, 0)
    assert out["esito"] == "ok" and out["durata"] == 587
    assert impostazioni["timelineStillsDuration"] == "150"  # impostazione rimessa com'era


def test_video_normale_ancora_tagliato_alla_lunghezza(ambiente):
    r, t, reel = ambiente
    m = FintoMPI("overlay.mov", path=str(reel / "_claude") + "/", fps="30")
    m.props["Frames"] = "100"
    r.p.radice.clip.append(m)
    out = operazioni.inserisci_clip(fotografia()["impronta"], "overlay.mov", 0, 587, 2, 0)
    assert out["esito"] == "ok" and out["durata"] == 100


def test_dopo_il_render_torna_alla_pagina_di_partenza(ambiente):
    r, t, reel = ambiente
    r.pagina = "color"
    out = operazioni.render_di_prova(0, 587, nome_timeline="P41_004_REEL_MasterGrade_Pro")
    assert out["esito"] in ("ok", "da_guardare")
    assert r.pagina == "color" and out["pagina_resolve"] == "color"


def _ffmpeg_ok():
    return shutil.which("ffmpeg") is not None


@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg assente")
def test_serie_trova_il_flash_bianco_e_nero(tmp_path):
    # 1 s di colore a 30 fps, poi 2 frame grigi (il flash B/N), poi colore
    f = tmp_path / "prova.mov"
    filtro = ("color=c=0xb07050:s=108x192:r=30:d=1[a];color=c=0x808080:s=108x192:r=30:d=0.0667[b];"
              "color=c=0xb07050:s=108x192:r=30:d=0.5[c];[a][b][c]concat=n=3:v=1:a=0")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-filter_complex", filtro, "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-crf", "1", str(f)], check=True)
    out = audio.verifica_render_prova(str(f), [0.5], serie_da_s=0.8, serie_a_s=1.3)
    assert out["numeri_frame"][0]["saturazione_media"] > 100
    bn = [x for x in out["fotogrammi_speciali"] if "bianco_e_nero" in x["tipo"]]
    assert 1 <= len(bn) <= 3
    assert all(0.95 <= x["tempo_s"] <= 1.1 for x in bn), out["fotogrammi_speciali"]


def _wav(path, x, sr=48000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg assente")
def test_controllo_sfx_segnala_gli_sfx_coperti(ambiente, tmp_path):
    r, t, reel = ambiente
    sr, durata = 48000, 6.0
    rng = np.random.default_rng(0)
    x = 0.3 * rng.standard_normal(int(sr * durata))  # musica
    forte, debole = 2.0, 4.0
    a = int(forte * sr)
    x[a:a + int(0.25 * sr)] += 1.2 * rng.standard_normal(int(0.25 * sr))  # SFX che si sente
    b = int(debole * sr)
    x[b:b + int(0.25 * sr)] += 0.05 * rng.standard_normal(int(0.25 * sr))  # SFX a -15: coperto
    f = tmp_path / "mix.wav"
    _wav(f, x * 0.5)
    t.tracce["audio"] = [[FintoItem("Musica.wav", 108000, 108180, 0)],
                         [FintoItem("whoosh.wav", 108060, 108080, 0), FintoItem("shutter.wav", 108120, 108140, 0)]]
    out = misure_audio.controllo_sfx(str(f), "P41_004_REEL_MasterGrade_Pro")
    assert out["traccia_musica"] == 1
    assert out["esito"] == "sfx_coperti"
    per_clip = {c["clip"]: c["emerge_db"] for c in out["colpi"]}
    assert per_clip["whoosh.wav"] >= 3 and per_clip["shutter.wav"] < 3
    assert any("shutter.wav" in p for p in out["problemi"])
