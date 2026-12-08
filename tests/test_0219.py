"""0.2.19 (8 dic 2026): problemi misurati nei registri del 4-8 dic (reel 0.2.13 -> 0.2.18).
- 60 prove dell'intero montato (9,85 GB, 96 min di render), fotogrammi estratti a mano;
- master bloccati dal controllo a vista del Deliver (REEL 028, TruccaBimbi usciti fuori dal Toolkit);
- 14 trascrizioni da render + estrazione a mano; coda trascrizioni ferma (Tessa 15 clip, Prato Feste 6);
- sostituisci_clip "Non leggo la durata" sui WAV (3 volte) e 77 timeline archiviate dai ripieghi;
- timeline_alternative KeyError 'nome_clip' in 3 reel su 3; monta_sequenza "C8099" non trovato;
- preset "H.264 Master" inesistente (4 prove bloccate); segna_modifica_color "C7541" vs "C7541.MP4";
- analizza_parlato con 'Master/Clip'; avvio_reel falso allarme a ogni avvio; OCR 'Jii,' fuori safe zone;
- pulisci_progetto: trascrizioni nel Cestino e nomi [null, null]; percorso _claude/trascrizioni raddoppiato;
- render fermo su un overlay che Resolve non decodificava; punch-in con "zoom" -> KeyError 'scala'.
"""
import json
import os
import shutil
import subprocess
import wave

import numpy as np
import pytest

from resolve_toolkit import (avvio, calibrazione, color, connessione, consegne, effetti, grafiche, immagini, lavoro,
                             mix, montaggio, operazioni, overlay, regole, sottotitoli)
from resolve_toolkit.connessione import ErroreToolkit
from resolve_toolkit.stato import fotografia
from finto_resolve import FintaCartella, FintaTimeline, FintoGrafo, FintoItem, FintoMPI, FintoResolve

ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="serve ffmpeg")


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrazione, "FILE", str(tmp_path / "cal.json"))
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(effetti, "CARTELLA_COMP", str(tmp_path / "comp"))
    monkeypatch.setattr(immagini, "CARTELLA_TEMP", str(tmp_path / "temp"))
    monkeypatch.setattr(operazioni, "ATTESA_PAGINA_S", 0)
    monkeypatch.setattr(operazioni, "_file_jobs", lambda: str(tmp_path / "jobs.json"))
    monkeypatch.setattr(overlay, "CARTELLA", str(tmp_path / "ov"))
    monkeypatch.setattr(sottotitoli, "CARTELLA", str(tmp_path / "tk"))
    progetti = tmp_path / "Progetti Video 2026"
    monkeypatch.setattr(regole, "FILE_UTENTE", str(tmp_path / "regole.json"))
    (tmp_path / "regole.json").write_text(json.dumps({"cartella_progetti": str(progetti)}))
    r = FintoResolve()
    t = r.p._aggiungi(FintaTimeline("NP028_03_MONTAGGIO", inizio=90000, fps="25"))
    reel = progetti / "Nico Pierri Parrucchieri" / "REEL 028"
    (reel / "video").mkdir(parents=True)
    (reel / "_claude").mkdir()
    mpi = FintoMPI("C7996.MP4", path=str(reel / "video") + "/", fps="25")
    mpi.props["Frames"] = "300"
    r.p.radice.sotto = list(r.p.radice.sotto) + [FintaCartella("Clip", [mpi])]
    t.tracce["video"][0] += [FintoItem("C7996.MP4", 90000, 90100, 0, mpi)]
    connessione.imposta_resolve(r)
    yield r, t, reel
    connessione.imposta_resolve(None)


def _wav(path, secondi=2.0, sr=48000, freq=440.0, livello=0.3, canali=1, silenzi=()):
    n = int(secondi * sr)
    tt = np.arange(n) / sr
    x = livello * np.sin(2 * np.pi * freq * tt)
    for a, b in silenzi:
        x[int(a * sr):int(b * sr)] = 0
    pcm = (np.repeat(x[:, None], canali, axis=1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(canali); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    return str(path)


# ---------------------------------------------------------------- durata dei WAV e sostituisci_clip

@ffmpeg
@pytest.mark.file_veri
def test_durata_dei_wav_senza_frames(ambiente, tmp_path):
    r, t, reel = ambiente
    f = _wav(reel / "musica_v4.wav", secondi=3.0)
    m = FintoMPI("musica_v4.wav", path=str(reel) + "/", fps="")
    assert operazioni.durata_clip_frame(m, 25) == 75  # dal file con ffprobe
    m.props["Duration"] = "00:00:02:10"
    assert operazioni.durata_clip_frame(m, 25) == 60  # dal timecode


@ffmpeg
@pytest.mark.file_veri
def test_sostituisci_clip_audio(ambiente):
    r, t, reel = ambiente
    vecchia_f = _wav(reel / "MUSICA_v1.wav", secondi=4.0)
    nuova_f = _wav(reel / "MUSICA_v2.wav", secondi=4.0)
    mv = FintoMPI("MUSICA_v1.wav", path=str(reel) + "/", fps="")
    mn = FintoMPI("MUSICA_v2.wav", path=str(reel) + "/", fps="")
    r.p.radice.clip += [mv, mn]
    vecchia = FintoItem("MUSICA_v1.wav", 90000, 90100, 0, mv)
    t.tracce["audio"][0] += [vecchia]
    out = operazioni.sostituisci_clip(fotografia()["impronta"], vecchia.GetUniqueId(), "MUSICA_v2.wav")
    assert out["sostituita"] == "MUSICA_v1.wav" and out["con"] == "MUSICA_v2.wav"
    nomi = [i.GetName() for i in t.GetItemListInTrack("audio", 1)]
    assert nomi == ["MUSICA_v2.wav"]


# ---------------------------------------------------------------- montaggio

def test_timeline_alternative_accetta_le_voci_di_analizza_parlato(ambiente):
    r, t, reel = ambiente
    riprese = [{"battuta": "1 Chronos 419", "clip": "C7996.MP4", "segmenti_s": [[0.8, 2.0], [2.4, 3.0]]},
               {"battuta": "1 Chronos 419", "clip": "C7996"}]  # senza tempi: clip intera; senza estensione
    out = montaggio.timeline_alternative(riprese, "NP028_RIPRESE_DA_SCEGLIERE")
    assert out["esito"] == "ok" and len(out["riprese"]) == 2
    assert out["riprese"][0]["sorgente"] == [20, 75] and out["riprese"][1]["sorgente"] == [0, 300]
    assert out["riprese"][0]["etichetta"] == "1 Chronos 419 - C7996.MP4"


def test_timeline_alternative_errore_non_lascia_timeline_vuota(ambiente):
    r, t, reel = ambiente
    prima = r.p.GetTimelineCount()
    with pytest.raises(ErroreToolkit, match="non trovata"):
        montaggio.timeline_alternative([{"clip": "NON_ESISTE.MP4"}], "X_RIPRESE")
    assert r.p.GetTimelineCount() == prima


def test_monta_sequenza_nome_senza_estensione_e_nome_occupato(ambiente):
    r, t, reel = ambiente
    out = montaggio.monta_sequenza([{"nome_clip": "C7996", "segmenti_frame": [[10, 40]]}], "NP028_03_MONTAGGIO")
    assert out["timeline"] == "NP028_03_MONTAGGIO_v2"  # la prima è piena: non si tocca
    vuota = r.p.mp.CreateEmptyTimeline("VUOTA")
    out2 = montaggio.monta_sequenza([{"clip": "C7996.MP4", "segmenti_frame": [[0, 25]]}], "VUOTA", cartella="Master/Clip")
    assert out2["timeline"] == "VUOTA" and len(vuota.GetItemListInTrack("video", 1)) == 1


def test_trova_bin_con_o_senza_master(ambiente):
    r, t, reel = ambiente
    assert montaggio.trova_bin("Master/Clip").GetName() == "Clip"
    assert montaggio.trova_bin("clip").GetName() == "Clip"
    with pytest.raises(ErroreToolkit, match="Bin presenti"):
        montaggio.trova_bin("Girato")


# ---------------------------------------------------------------- render di prova e master

def test_render_di_prova_leggera_senza_preset(ambiente, monkeypatch):
    r, t, reel = ambiente
    r.p.LoadRenderPreset = lambda p: False  # come sul Mac di Diego: "H.264 Master" non c'è
    out = operazioni.render_di_prova(0, 60)
    s = r.p.render_impostazioni
    assert (s["FormatWidth"], s["FormatHeight"], s["VideoQuality"]) == (540, 960, 4000)
    assert out["qualita"] == "leggera" and "/_claude/prove/" in out["file"]
    assert "provino" in out or "provino_non_riuscito" in out  # il file finto non è un video vero
    operazioni.render_di_prova(0, 60, qualita="piena", provino=False)
    assert r.p.render_impostazioni["FormatWidth"] == 1080


@ffmpeg
def test_provino_su_video_vero(tmp_path):
    v = tmp_path / "prova.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=270x480:rate=25:duration=3",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    out = operazioni.fai_provino(str(v), 8)
    assert os.path.exists(out["provino"]) and len(out["tempi_s"]) == 8
    assert len(out.get("numeri_frame", [])) == 8


def test_master_controllato_da_solo(ambiente, monkeypatch):
    r, t, reel = ambiente
    chiamate = {}

    def finto_controllo(path, *a):
        chiamate["args"] = a
        return {"tutto_ok": True, "falliti": [], "loudness": {"lufs_integrati": -14.0}, "formato": {}}
    monkeypatch.setattr(operazioni.audio, "controllo_consegna", finto_controllo)
    out = operazioni.render_sicuro("", "NP028_4K", "esporta")
    assert out["controllo_automatico"]["tutto_ok"] is True
    assert chiamate["args"][:2] == (2160, 3840)  # standard master
    assert r.p.render_impostazioni["EncodingProfile"] == "High"


# ---------------------------------------------------------------- color

def test_segna_modifica_color_senza_estensione(ambiente):
    r, t, reel = ambiente
    item = t.GetItemListInTrack("video", 1)[0]
    out = color.segna_modifica_color("V1_001_C7996", None)
    assert out["esito"] == "ok"


def test_controllo_schema_nodi(ambiente):
    r, t, reel = ambiente
    item = t.GetItemListInTrack("video", 1)[0]
    item.grafo = FintoGrafo(["CST IN", "Bilanciamento", "Esposizione"])
    schema = ["CST IN", "Bilanciamento", "Esposizione", "Saturazione HSV"]
    out = color.controllo_schema_nodi(schema, misura_cst=False)
    assert out["esito"] == "diverso_dal_prompt"
    diff = out["clip_diverse"][0]["differenze"]
    assert "nodi 3 invece di 4" in diff and any("Saturazione HSV" in d for d in diff)
    item.grafo = FintoGrafo(["cst in", "Bilanciamento", "Esposizione", "Saturazione HSV"])
    assert color.controllo_schema_nodi(schema, misura_cst=False)["esito"] == "ok"
    item.grafo = FintoGrafo(["CST IN", "Esposizione", "Bilanciamento", "Saturazione HSV"])
    assert any("invece di 'Bilanciamento'" in d for d in color.controllo_schema_nodi(schema, misura_cst=False)["clip_diverse"][0]["differenze"])


# ---------------------------------------------------------------- avvio, percorsi, pulizia, OCR

def test_avvio_senza_falso_allarme_cartella_media(ambiente, monkeypatch):
    r, t, reel = ambiente
    r.p.corrente = r.p.mp.CreateEmptyTimeline("VUOTA")
    orig = r.p.GetSetting
    r.p.GetSetting = lambda k=None: ({**orig(), "videoMediaLocation": str(reel / "video")} if k is None
                                     else orig(k))
    out = avvio.avvio_reel()
    assert not any("non verificabile" in x for x in out.get("problemi", []))


def test_radice_reel_con_file_dentro_claude(ambiente):
    r, t, reel = ambiente
    f = reel / "_claude" / "trascrizioni" / "DISNEY_montato_v3_audio.wav"
    assert operazioni.radice_reel_da_file(str(f)) == str(reel)
    assert montaggio.cartella_trascrizioni(str(f)) == str(reel / "_claude" / "trascrizioni")


def test_pulizia_tiene_trascrizioni_e_sorgenti(ambiente, monkeypatch):
    r, t, reel = ambiente
    c = reel / "_claude"
    (c / "trascrizioni").mkdir()
    (c / "sorgenti").mkdir()
    tr = c / "trascrizioni" / "C7996.trascrizione.json"; tr.write_text("{}")
    sc = c / "sorgenti" / "sottotitoli.py"; sc.write_text("print(1)")
    prova = c / "prova_1.mov"; prova.write_bytes(b"x" * 10)
    m = FintoMPI(prova.name, path=str(c) + "/")
    r.p.radice.clip.append(m)

    def cancella(items):
        for i in items:
            r.p.radice.clip.remove(i)
        return True
    r.p.mp.DeleteClips = cancella
    out = lavoro.pulisci_progetto("Diego: cancella tutto ciò che non serve", definitivo=True)
    assert out["file"] == 1 and tr.exists() and sc.exists() and not prova.exists()
    assert out["clip_tolte_dal_media_pool"] == [prova.name]  # nomi, non [null]


def test_controllo_grafiche_dubbi_non_bloccano(monkeypatch, tmp_path):
    from PIL import Image
    p = tmp_path / "f.png"; Image.new("RGB", (108, 192)).save(p)
    monkeypatch.setattr(grafiche.visione, "rileva", lambda path: {"motore": "Apple Vision", "box": [
        {"tipo": "testo", "testo": "Jii,", "x": 1, "y": 1, "w": 30, "h": 10}]})
    out = grafiche.controllo_grafiche([str(p)])
    assert out["esito"] == "ok" and out["dubbi"] and not out["problemi"]


# ---------------------------------------------------------------- trascrizioni

def test_coda_lavoro_parte_se_ci_sono_trascrizioni_in_attesa(ambiente, monkeypatch, tmp_path):
    from resolve_toolkit import coda_lavoro
    partiti = []
    monkeypatch.delenv("RESOLVE_TOOLKIT_SENZA_CODA_LAVORO", raising=False)
    monkeypatch.setattr(coda_lavoro, "assicura", lambda: partiti.append(1) or {"pid": 1, "avviato": True})
    montaggio._scrivi_coda([{"file": "/x.wav", "base": "/x", "messa_in_coda": 0}])
    montaggio._assicura_avanzamento()
    assert partiti == [1]


def test_allinea_testo_corretto():
    parole = [{"testo": w, "inizio_s": i * 0.5, "fine_s": i * 0.5 + 0.4}
              for i, w in enumerate("questa è la ghd cronos a 419 euro".split())]
    out, riep = sottotitoli.allinea_testo(parole, "Questa è la GHD Chronos a 419 euro")
    assert [w["testo"] for w in out] == "Questa è la GHD Chronos a 419 euro".split()
    assert out[4]["inizio_s"] == 2.0  # "Chronos" prende i tempi di "cronos"
    assert riep["cambi"] and riep["cambi"][0]["era"] == "cronos"


def test_correggi_parole_scrive_il_file_in_sorgenti(ambiente, tmp_path):
    r, t, reel = ambiente
    c = reel / "_claude" / "trascrizioni"; c.mkdir(parents=True)
    f = c / "NP028_voce.json"
    json.dump({"parole": [{"testo": "edizione", "inizio_s": 0, "fine_s": 0.5},
                          {"testo": "limitada", "inizio_s": 0.5, "fine_s": 1.0}]}, open(f, "w"))
    out = sottotitoli.correggi_parole(str(f), "edizione limitata")
    assert out["file_parole"] == str(reel / "_claude" / "sorgenti" / "NP028_voce_parole_v1.json")
    assert json.load(open(out["file_parole"]))["testo"] == "edizione limitata"
    with pytest.raises(ErroreToolkit, match="somiglia"):
        sottotitoli.correggi_parole(str(f), "tutt'altro discorso di un altro reel senza niente in comune")


@ffmpeg
def test_trascrivi_timeline(ambiente, monkeypatch):
    r, t, reel = ambiente
    t.tracce["audio"][0] += [FintoItem("C7996.MP4", 90000, 90100, 0, t.GetItemListInTrack("video", 1)[0].mpi)]
    creati = {}

    def finto_render(cartella, nome, *a, **k):
        os.makedirs(cartella, exist_ok=True)
        f = _wav(os.path.join(cartella, nome + ".wav"))
        creati["timeline"] = a[5]
        return {"esito": "ok", "file": f}
    monkeypatch.setattr(operazioni, "_render", finto_render)
    monkeypatch.setattr(montaggio, "trascrivi", lambda f: {"esito": "ok", "json": f + ".json", "testo": "ciao",
                                                           "parole": []})
    out = sottotitoli.trascrivi_timeline("NP028_03_MONTAGGIO")
    assert out["esito"] == "ok" and out["wav"].startswith(str(reel / "_claude" / "trascrizioni"))
    assert creati["timeline"].startswith(sottotitoli.PREFISSO_VOCE)
    assert not any(r.p.GetTimelineByIndex(i).GetName().startswith(sottotitoli.PREFISSO_VOCE)
                   for i in range(1, r.p.GetTimelineCount() + 1))  # copia tolta


# ---------------------------------------------------------------- grafiche rigenerate sul Mac

SCRIPT = '''import argparse, subprocess
a = argparse.ArgumentParser()
for k in ("--uscita", "--larghezza", "--altezza", "--fps", "--parole"):
    a.add_argument(k)
x = a.parse_args()
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                f"color=c=red@0.5:s={x.larghezza}x{x.altezza}:r={x.fps}:d=1,format=rgba",
                "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le", x.uscita], check=True)
'''


@ffmpeg
@pytest.mark.file_veri
def test_rigenera_overlay_importa_e_sostituisce(ambiente, monkeypatch):
    import time as _t
    r, t, reel = ambiente
    s = reel / "_claude" / "sorgenti"; s.mkdir(parents=True)
    script = s / "sottotitoli.py"; script.write_text(SCRIPT)
    (reel / "_claude" / "NP028_sottotitoli_v1.mov").write_bytes(b"v1")  # la versione in timeline esiste su disco
    vecchio = FintoMPI("NP028_sottotitoli_v1.mov", path=str(reel / "_claude") + "/")
    vecchio.props["Frames"] = "25"
    r.p.radice.clip.append(vecchio)
    v_item = FintoItem("NP028_sottotitoli_v1.mov", 90000, 90025, 0, vecchio)
    t.tracce["video"].append([v_item])
    r.p.mp.ImportMedia = lambda percorsi: [r.p.radice.clip.append(FintoMPI(os.path.basename(p), path=os.path.dirname(p) + "/"))
                                           or r.p.radice.clip[-1] for p in percorsi]
    out = sottotitoli.rigenera_overlay(str(script), "NP028_sottotitoli", larghezza=216, altezza=384, fps=25,
                                       id_clip_da_sostituire=v_item.GetUniqueId())
    assert out["uscita"].endswith("NP028_sottotitoli_v2.mov")  # versione nuova: niente cache di Resolve
    for _ in range(60):
        st = overlay.stato_overlay(out["job_id"], importa=False)
        if st["esito"] != "in_corso":
            break
        _t.sleep(0.5)
    assert st["esito"] == "ok", st
    for m in r.p.radice.clip:
        if m.GetName() == os.path.basename(out["uscita"]):
            m.props["Frames"] = "25"
    st = overlay.stato_overlay(out["job_id"], importa=True)
    assert st["sostituzione"]["con"] == os.path.basename(out["uscita"])


# ---------------------------------------------------------------- audio

@ffmpeg
def test_prepara_audio_musica_sotto_la_voce(tmp_path):
    voce = _wav(tmp_path / "voce.wav", secondi=6.0, freq=300, livello=0.3, silenzi=[(2.0, 3.5)])
    musica = _wav(tmp_path / "musica.wav", secondi=6.0, freq=880, livello=0.5, canali=2)
    out = mix.prepara_audio(musica, voce, sfx_s=[4.0], sotto_voce_db=14)
    assert os.path.exists(out["file"]) and "CLAUDE mix v1" in out["file"]
    assert abs(out["musica_sotto_la_voce_db"] - 14) < 1.5
    assert out["guadagno_musica_pause_db"] - out["guadagno_musica_parlato_db"] == pytest.approx(6.0)
    assert out["picco_file_dbfs"] <= -1.0


# ---------------------------------------------------------------- consegne

@ffmpeg
@pytest.mark.file_veri
def test_export_whatsapp_sotto_16_mb(tmp_path):
    m = tmp_path / "MASTER_4K.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=25:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=500:sample_rate=48000:duration=6",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(m)], check=True)
    with pytest.raises(ErroreToolkit, match="richiesta esplicita"):
        consegne.export_whatsapp(str(m), "")
    out = consegne.export_whatsapp(str(m), "Diego: fammi la versione whatsapp", mb_max=2)
    assert out["mb"] <= 2 and out["true_peak_dbtp"] <= -1.0 and out["risoluzione"] == "720x1280"
    assert out["file"].endswith("MASTER_4K_WhatsApp.mp4")


def test_pulisci_prove_tiene_le_ultime(ambiente, monkeypatch):
    r, t, reel = ambiente
    pr = reel / "_claude" / "prove"; pr.mkdir()
    for k in range(5):
        f = pr / f"prova_2026120{k}.mp4"; f.write_bytes(b"x" * 100)
        os.utime(f, (1000 + k, 1000 + k))
    spostati = []

    def finto_osascript(cmd, **kw):
        import re as _re
        for p in _re.findall(r'POSIX file "([^"]+)"', cmd[2]):
            spostati.append(p); os.remove(p)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(consegne.subprocess, "run", finto_osascript)
    with pytest.raises(ErroreToolkit, match="via di Diego"):
        consegne.pulisci_prove("")
    out = consegne.pulisci_prove("Diego: togli le prove vecchie", tieni=2)
    assert out["spostate"] == 3 and len(os.listdir(pr)) == 2
    assert sorted(os.listdir(pr)) == ["prova_20261203.mp4", "prova_20261204.mp4"]


# ---------------------------------------------------------------- import

@ffmpeg
@pytest.mark.file_veri
def test_importa_converte_overlay_illeggibile(ambiente, monkeypatch):
    r, t, reel = ambiente
    monkeypatch.setattr(lavoro, "regole", lambda: {"archivio_asset": "/Volumes/Tokiro 01/SFX",
                                                   "cartella_progetti": str(reel.parents[1])})
    f = reel / "_claude" / "MG_logo_natale_A_v1.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=25:d=1,format=rgba",
                    "-c:v", "qtrle", str(f)], check=True)
    r.p.mp.ImportMedia = lambda percorsi: [FintoMPI(os.path.basename(p), path=os.path.dirname(p) + "/") for p in percorsi]
    out = lavoro.importa_asset([str(f)])
    assert out["importate"] == ["MG_logo_natale_A_v1_prores.mov"]
    assert out["convertiti_in_prores"][0]["alfa"] is True


def test_controllo_schema_nodi_vuoti_spenti_e_valori(ambiente, monkeypatch):
    r, t, reel = ambiente
    item = t.GetItemListInTrack("video", 1)[0]
    item.grafo = FintoGrafo(["01_INPUT_CST", "05_SHOT_MATCH_SAT", "09_OUTPUT_CST"],
                            strumenti=[["OFX: Color Space Transform"], [], ["OFX: Color Space Transform"]],
                            spenti={3})
    out = color.controllo_schema_nodi(["01_INPUT_CST", "05_SHOT_MATCH_SAT", "09_OUTPUT_CST"], misura_cst=False,
                                      valori_attesi={"05_SHOT_MATCH_SAT": {"saturazione": 1.1}})
    diff = out["clip_diverse"][0]["differenze"]
    assert any("VUOTO" in d for d in diff) and any("SPENTO" in d for d in diff)
    assert any("manca describe_grade" in d for d in diff)
    tc = out["clip_diverse"][0]["timecode"]
    # risposta vera di describe_grade (REEL 028, C8002, 8 dic 2026), ridotta
    desc = {"name": "C7996.MP4", "timecode": tc, "nodes": [
        {"index": 1, "tools": ["OFX: Color Space Transform"], "label": "01_INPUT_CST", "enabled": True},
        {"index": 2, "tools": ["Saturation, Hue & Lum Mix"], "label": "05_SHOT_MATCH_SAT", "enabled": True,
         "cdl": {"Slope": "1.000000 1.000000 1.000000", "Offset": "0 0 0", "Power": "1 1 1",
                 "Saturation": 1.100000023841858}},
        {"index": 3, "tools": ["OFX: Color Space Transform"], "label": "09_OUTPUT_CST", "enabled": True}]}
    item.grafo = FintoGrafo(["01_INPUT_CST", "05_SHOT_MATCH_SAT", "09_OUTPUT_CST"])
    ok = color.controllo_schema_nodi(["01_INPUT_CST", "05_SHOT_MATCH_SAT", "09_OUTPUT_CST"], misura_cst=False,
                                     descrizioni=[desc], valori_attesi={"05_SHOT_MATCH_SAT": {"saturazione": 1.1}})
    assert ok["esito"] == "ok", ok
    sbagliato = color.controllo_schema_nodi(["01_INPUT_CST", "05_SHOT_MATCH_SAT", "09_OUTPUT_CST"],
                                            misura_cst=False, descrizioni=[desc],
                                            valori_attesi={"05_SHOT_MATCH_SAT": {"saturazione": 1.2}})
    assert any("saturazione" in d for d in sbagliato["clip_diverse"][0]["differenze"])


def test_cst_misurato_riconosce_log_non_convertito():
    # numeri veri misurati l'8 dic 2026 su C8016 (REEL 028): sorgente S-Log3 e stessa clip con la catena CST
    log = {"luma_p1": 232, "luma_p50": 559, "luma_p99": 890, "saturazione_media": 83, "pixel_al_limite_pct": 0.0}
    assert color.controllo_cst_misurato(log)
    giusto = {"luma_p1": 33, "luma_p50": 545, "luma_p99": 985, "saturazione_media": 85, "pixel_al_limite_pct": 0.27}
    assert color.controllo_cst_misurato(giusto) == []


def test_master_accende_e_rilegge_force_sizing_e_debayer(ambiente):
    r, t, reel = ambiente
    from resolve_toolkit import deliver
    prima = deliver.leggi_deliver(r.p)
    assert prima["force_sizing"] is False and prima["audio_kbps"] == 256
    out = operazioni.render_sicuro("", "NP028_4K", "esporta")
    v = out["deliver_verificato_via_preset"]
    assert v["force_sizing"] is True and v["force_debayer"] is True and v["audio_kbps"] == 320
    assert "Force sizing to highest quality" not in out["da_spuntare_a_mano_nel_deliver"]
    dopo = deliver.leggi_deliver(r.p)
    assert dopo["force_sizing"] and dopo["force_debayer"]
    assert not [x for x in r.p.GetRenderPresetList() if x.startswith("_TK_")]  # preset temporanei tolti


def test_master_non_parte_se_le_spunte_non_si_rileggono(ambiente):
    r, t, reel = ambiente
    r.resolve = None
    r.ImportRenderPreset = lambda path: True  # importa "a vuoto": le spunte restano spente
    jobs_prima = len(r.p.jobs)
    with pytest.raises(ErroreToolkit, match="Force sizing|Deliver NON a posto"):
        operazioni.render_sicuro("", "NP028_4K", "esporta")
    assert len(r.p.jobs) == jobs_prima  # nessun render avviato
