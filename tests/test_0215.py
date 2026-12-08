"""0.2.15 (5 dic 2026, REEL 005 Piero Angela "Messicano"): errori della sessione.
- master partito senza guardare Force sizing / debayer, fps scelti senza chiedere, GammaTag che scrive "unknown";
- misura audio con il Solo acceso su A1 (musica -70 LUFS, mix identico alla voce) registrata come buona;
- file non usati nella cartella GRAFICA (al singolare) rifiutati dal cestino senza dire perché."""
import os
import shutil
import subprocess

import pytest

from resolve_toolkit import audio, calibrazione, connessione, effetti, immagini, lavoro, operazioni, regole
from resolve_toolkit.connessione import ErroreToolkit
from resolve_toolkit.misure_audio import allarmi_solo_mute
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
    t = r.p._aggiungi(FintaTimeline("PA005", fps="30"))
    reel = tmp_path / "REEL 005"
    (reel / "video").mkdir(parents=True)
    mpi = FintoMPI("C7514.MP4", path=str(reel / "video") + "/")
    t.tracce["video"][0] += [FintoItem("C7514.MP4", 90000, 90050, 0, mpi)]
    connessione.imposta_resolve(r)
    yield r, t, reel
    connessione.imposta_resolve(None)


# ---------------------------------------------------------------- master

def test_master_parte_senza_controllo_a_vista_del_deliver(ambiente):
    """0.2.19 (7-8 dic 2026): il blocco sul Deliver ha fatto uscire due master fuori dal Toolkit."""
    r, t, reel = ambiente
    out = operazioni.render_sicuro("", "PA005_4K", "esportiamo alla massima qualità", formato="mp4", codec="H264",
                                   fps_confermati=30)
    assert out["file"] == str(reel / "PA005_4K.mp4")
    assert "controllo_automatico" in out  # il file si controlla da solo


def test_master_fps_della_timeline_se_non_indicati(ambiente):
    r, t, reel = ambiente
    out = operazioni.render_sicuro("", "PA005_4K", "esporta")
    s = r.p.render_impostazioni
    assert (s["FormatWidth"], s["FormatHeight"]) == (2160, 3840)  # standard master di Diego
    assert s["VideoQuality"] == 120000 and s["EncodingProfile"] == "High"
    assert out["file"].endswith("PA005_4K.mp4")


def test_master_rifiutato_se_fps_diversi_dalla_timeline(ambiente):
    r, t, reel = ambiente
    with pytest.raises(ErroreToolkit, match="timeline è a 30"):
        operazioni.render_sicuro("", "PA005_4K", "esporta", formato="mp4", codec="H264",
                                 deliver_verificato=True, fps_confermati=25)


def test_master_tag_rec709_di_default(ambiente):
    r, t, reel = ambiente
    out = operazioni.render_sicuro("", "PA005_4K", "esporta", formato="mp4", codec="H264", profilo="High",
                                   larghezza=2160, altezza=3840, bitrate=120000,
                                   deliver_verificato=True, fps_confermati=30)
    s = r.p.render_impostazioni
    assert s["ColorSpaceTag"] == "Rec.709" and s["GammaTag"] == "Rec.709"
    assert out["file"] == str(reel / "PA005_4K.mp4")


def test_confronta_atteso_segnala_transfer_unknown():
    diffs = operazioni.confronta_atteso({"transfer": "bt709"},
                                        {"codec_video": "h264", "colore_transfer": None})
    assert diffs and "bt709" in diffs[0]
    assert operazioni.confronta_atteso({"transfer": "bt709"},
                                       {"codec_video": "h264", "colore_transfer": "bt709"}) == []


def _ffmpeg_ok():
    return shutil.which("ffmpeg") is not None


@pytest.mark.senza_video
@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg assente")
@pytest.mark.parametrize("trc,atteso", [("bt709", True), (None, False)])
def test_controllo_consegna_tag_colore(tmp_path, trc, atteso):
    f = tmp_path / "m.mp4"
    tag = ["-color_primaries", "bt709", "-colorspace", "bt709"] + (["-color_trc", trc] if trc else [])
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=216x384:r=30:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", *tag,
                    "-c:a", "aac", "-shortest", str(f)], check=True)
    out = audio.controllo_consegna(str(f), 216, 384, lufs_obiettivo=-20, tolleranza_lufs=30, true_peak_max=0)
    assert out["controlli"]["tag_colore"] is atteso
    assert out["formato"]["colore_primarie"] == "bt709"


# ---------------------------------------------------------------- audio

def test_solo_dimenticato_numeri_del_reel_005():
    # prima misura del 5 dic 2026: A1 in Solo
    misure = {"mix": {"lufs_integrati": -14.1, "lra": 2.8, "true_peak_dbtp": -1.2},
              "musica": {"lufs_integrati": -70.0, "lra": 0.0, "true_peak_dbtp": None},
              "voce": {"lufs_integrati": -14.1, "lra": 2.8, "true_peak_dbtp": -1.2}}
    allarmi = allarmi_solo_mute(misure)
    assert any("musica" in a and "muto" in a for a in allarmi)


def test_mix_identico_a_una_traccia_con_altre_che_suonano():
    misure = {"mix": {"lufs_integrati": -14.1, "lra": 2.8, "true_peak_dbtp": -1.2},
              "musica": {"lufs_integrati": -22.9, "lra": 4.5, "true_peak_dbtp": -11.0},
              "voce": {"lufs_integrati": -14.1, "lra": 2.8, "true_peak_dbtp": -1.2}}
    assert any("identico a 'voce'" in a for a in allarmi_solo_mute(misure))


def test_misura_buona_senza_allarmi():
    # seconda misura del 5 dic 2026, Solo spento
    misure = {"mix": {"lufs_integrati": -14.1, "lra": 3.3, "true_peak_dbtp": -1.2},
              "musica": {"lufs_integrati": -22.9, "lra": 4.5, "true_peak_dbtp": -11.0},
              "voce": {"lufs_integrati": -14.1, "lra": 2.8, "true_peak_dbtp": -1.2}}
    assert allarmi_solo_mute(misure) == []


# ---------------------------------------------------------------- pulizia

def test_cartella_grafica_al_singolare(ambiente):
    r, t, reel = ambiente
    (reel / "GRAFICA").mkdir()
    for n in ("PA005_safezone_V7.mov", "PA005_safezone.png"):
        (reel / "GRAFICA" / n).write_bytes(b"x")
    trovati = {os.path.basename(e["file"]) for e in lavoro.file_di_lavoro_non_usati(str(reel))}
    assert {"PA005_safezone_V7.mov", "PA005_safezone.png"} <= trovati


def test_cestino_dice_quale_timeline_usa_il_file(ambiente):
    r, t, reel = ambiente
    f = str(reel / "video" / "C7514.MP4")
    with pytest.raises(ErroreToolkit, match="usato in: PA005"):
        lavoro.sposta_nel_cestino([f], "procedi")
