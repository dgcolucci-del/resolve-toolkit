"""Correzioni 0.2.10: errori del REEL 019 Prato Pescheria (29 nov 2026)."""
import json
import os

import numpy as np
import pytest

from resolve_toolkit import grafiche, lavoro, misure_audio, montaggio, stato
from resolve_toolkit.connessione import ErroreToolkit
from resolve_toolkit import calibrazione, connessione, effetti, immagini, operazioni, regole
from finto_resolve import FintaTimeline, FintoItem, FintoResolve


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrazione, "FILE", str(tmp_path / "cal.json"))
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(effetti, "CARTELLA_COMP", str(tmp_path / "comp"))
    monkeypatch.setattr(immagini, "CARTELLA_TEMP", str(tmp_path / "temp"))
    monkeypatch.setattr(operazioni, "ATTESA_PAGINA_S", 0)
    monkeypatch.setattr(regole, "FILE_UTENTE", str(tmp_path / "nessuno.json"))
    r = FintoResolve()
    t = r.p._aggiungi(FintaTimeline("Timeline 1"))
    mpi = r.p.radice.clip[0]
    t.tracce["video"][0] += [FintoItem("C7597.MP4", 90000, 90050, 10, mpi), FintoItem("C7602.MP4", 90050, 90100, 0, mpi)]
    connessione.imposta_resolve(r)
    yield r, t


def _db_da_segnale(x, sr=16000):
    n = len(x) // 160
    return 20 * np.log10(np.sqrt((x[:n * 160].astype(np.float64).reshape(n, 160) ** 2).mean(axis=1)) + 1e-9)


def _voce(sr, tratti, durata):
    x = np.zeros(int(sr * durata), np.float32)
    for a, b in tratti:
        i0, i1 = int(a * sr), int(b * sr)
        x[i0:i1] = 0.3 * np.sin(np.arange(i1 - i0) * 0.2)
    x += 0.0005 * np.random.default_rng(1).standard_normal(len(x)).astype(np.float32)
    return x


# ---------------------------------------------------------------- trascrizione

def test_prima_frase_riportata_sull_attacco_vero():
    """C7614: whisper metteva "Qui" a 0,0 s, la voce parte a 0,6 s."""
    db = _db_da_segnale(_voce(16000, [(0.6, 2.6)], 3.5))
    parole = [{"testo": "Qui", "inizio_s": 0.0, "fine_s": 0.5}, {"testo": "da", "inizio_s": 0.5, "fine_s": 0.7},
              {"testo": "Prato", "inizio_s": 0.7, "fine_s": 1.2}, {"testo": "siamo", "inizio_s": 1.2, "fine_s": 2.6}]
    assert montaggio.allinea_inizio_frase(parole, db=db) == 4
    assert abs(parole[0]["inizio_s"] - 0.6) <= 0.03 and parole[0]["inizio_whisper_s"] == 0.0
    assert parole[-1]["fine_s"] == 2.6  # la fine della frase resta dove l'ha messa whisper
    assert all(a["inizio_s"] <= b["inizio_s"] for a, b in zip(parole, parole[1:]))


def test_prima_frase_gia_giusta_non_si_tocca():
    db = _db_da_segnale(_voce(16000, [(0.3, 2.0)], 3.0))
    parole = [{"testo": "uno", "inizio_s": 0.3, "fine_s": 1.0}, {"testo": "due", "inizio_s": 1.0, "fine_s": 2.0}]
    assert montaggio.allinea_inizio_frase(parole, db=db) == 0


def test_ultima_parola_chiusa_sulla_voce():
    """C7602: "dell'anno" fino a 5,76 s con la voce finita a 4,7 s."""
    db = _db_da_segnale(_voce(16000, [(0.5, 4.7)], 6.0))
    parole = [{"testo": "periodo", "inizio_s": 3.0, "fine_s": 3.6}, {"testo": "anno", "inizio_s": 4.1, "fine_s": 5.76}]
    assert montaggio.chiudi_ultima_parola(parole, db) == 1
    assert abs(parole[-1]["fine_s"] - 4.8) <= 0.03


def test_stacco_agganciato_alla_pausa_vera():
    db = _db_da_segnale(_voce(16000, [(0.2, 1.0), (1.08, 2.0)], 2.5))
    parole = [{"testo": "uno", "inizio_s": 0.2, "fine_s": 1.15}, {"testo": "due", "inizio_s": 1.15, "fine_s": 2.0}]
    assert montaggio.aggancia_alle_pause(parole, db=db) == 1
    assert 1.0 <= parole[1]["inizio_s"] <= 1.08


def test_trascrizioni_in_claude_non_accanto_al_girato(tmp_path):
    reel = tmp_path / "REEL 019"
    (reel / "video").mkdir(parents=True)
    f = reel / "video" / "C7614.MP4"
    f.write_bytes(b"x")
    assert montaggio.cartella_trascrizioni(str(f)) == str(reel / "_claude" / "trascrizioni")
    assert montaggio._base_trascrizione(str(f)).endswith("_claude/trascrizioni/C7614.trascrizione")


def test_coda_una_trascrizione_alla_volta(tmp_path, monkeypatch):
    """7 trascrizioni lanciate insieme giravano tutte insieme e una da 23 s ci metteva 4 minuti."""
    import resolve_toolkit.lavoro as lav
    monkeypatch.setattr(lav, "CARTELLA", str(tmp_path / "stato"))
    avviate = []

    def finta_avvia(voce, lingua, modello):
        voce.update({"pid": os.getpid(), "avvio": 0, "stima_s": 30, "durata_audio_s": 5})  # pid vivo: "gira"
        avviate.append(voce["file"])
        return voce
    monkeypatch.setattr(montaggio, "_avvia_whisper", finta_avvia)
    reel = tmp_path / "REEL"
    (reel / "video").mkdir(parents=True)
    file = []
    for n in ("A", "B", "C"):
        p = reel / "video" / f"{n}.MP4"
        p.write_bytes(b"x")
        file.append(str(p))
    r1 = montaggio.trascrivi(file[0])
    r2 = montaggio.trascrivi(file[1])
    r3 = montaggio.trascrivi(file[2])
    assert r1["esito"] == "in_corso" and r1["in_coda_dopo"] == 0
    assert r2["esito"] == "in_coda" and r2["posizione"] == 1
    assert r3["esito"] == "in_coda" and r3["posizione"] == 2
    assert len(avviate) == 1  # ne gira una sola


# ---------------------------------------------------------------- sottotitoli

ZONE_LOGO = {"fps": "25", "inizio_timeline": 90000, "clip": [
    {"inizio": 90000, "fine": 90100, "box": [
        {"x": 640, "y": 1280, "w": 200, "h": 100, "tipo": "testo", "frame": 90012}]}]}


def test_sottotitoli_sempre_centrati_e_riga_accorciata():
    """REEL 019 clip 3: "E QUI A SAN PIETRO" toccava il logo; Diego: sempre centrati, accorciare la riga."""
    parole = [{"testo": t, "inizio_s": i * 0.2, "fine_s": i * 0.2 + 0.2} for i, t in
              enumerate(["E", "QUI", "A", "SAN", "PIETRO"])]
    out = grafiche.piano_sottotitoli(parole, {"font": "Archivo Narrow", "interlinea": 0.9, "larghezza_carattere": 0.5},
                                     ZONE_LOGO, 50, y_centro_px=1303)
    assert out["righe_accorciate"] >= 1
    assert all(r["allineamento"] == "centro" for r in out["righe"])
    assert {r["y_centro_px"] for r in out["righe"]} == {1303}
    for r in out["righe"]:
        assert len(r["testo"]) * 50 * 0.5 / 2 <= r["mezza_larghezza_libera_px"] or r in out["da_decidere"]


def test_logo_fuori_dal_tempo_della_riga_non_conta():
    parole = [{"testo": "E QUI A SAN PIETRO", "inizio_s": 2.0, "fine_s": 3.0}]
    out = grafiche.piano_sottotitoli(parole, {"font": "X", "interlinea": 0.9}, ZONE_LOGO, 50, y_centro_px=1303)
    assert out["righe_accorciate"] == 0  # il logo è stato visto a 0,48 s, la riga è a 2-3 s


def test_viso_al_centro_da_decidere():
    zone = {"fps": "25", "inizio_timeline": 90000, "clip": [
        {"inizio": 90000, "fine": 90100, "box": [{"x": 300, "y": 1200, "w": 500, "h": 300, "tipo": "viso", "frame": 90005}]}]}
    out = grafiche.piano_sottotitoli([{"testo": "CIAO", "inizio_s": 0.0, "fine_s": 0.5}], {"font": "X"}, zone, 50,
                                     y_centro_px=1303)
    assert out["esito"] == "da_decidere_con_diego"


def test_frame_delle_righe():
    assert grafiche.frame_delle_righe([{"inizio_s": 1.0, "fine_s": 2.0}]) == [25, 38, 49]


def test_testi_nostri_ignorati_nella_mappa():
    boxes = [{"tipo": "testo", "testo": "SIAMO PRONTI"}, {"tipo": "testo", "testo": "PRATO PESCHERIA"},
             {"tipo": "viso"}]
    out = grafiche._filtra_testi_ignorati(boxes, ["SIAMO PRONTI", "BUONE FESTE A TUTTI"])
    assert [b.get("testo") for b in out] == ["PRATO PESCHERIA", None]


def test_tracce_sopra_spente_e_riaccese(ambiente):
    r, t = ambiente
    t.tracce["video"] = [[], [], []]
    spente = grafiche._nascondi_tracce(t, grafiche._tracce_sopra(t, 1))
    assert spente == [2, 3] and not t.GetIsTrackEnabled("video", 2)
    assert grafiche._riaccendi_tracce(t, spente) == []
    assert t.GetIsTrackEnabled("video", 2) and t.GetIsTrackEnabled("video", 3)


# ---------------------------------------------------------------- audio

def test_suggerimento_limiter_reel_019():
    s = misure_audio.suggerisci_limiter({"lufs_integrati": -15.2, "true_peak_dbtp": -1.9})
    assert s["input_gain_db"] == 1.2 or s["input_gain_db"] == 1.3  # obiettivo -14 (±0,1 di arrotondamento)
    assert s["ceiling_dbtp"] == -1.0 and s["soft"]


def test_chiudi_audio_indica_come_chiudere_e_il_limiter(ambiente, tmp_path, monkeypatch):
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path))
    out = lavoro.chiudi_audio({"lufs_integrati": -15.2, "true_peak_dbtp": -1.9, "lra": 2.1})
    assert out["esito"] == "aperto"
    assert "misura_tracce_audio" in out["come_chiudere"]
    assert out["suggerimento_master"]["ceiling_dbtp"] == -1.0


# ---------------------------------------------------------------- pulizia e stato

def test_stato_compatto_stessa_impronta(ambiente):
    r, t = ambiente
    foto = stato.fotografia()
    c = stato.compatta(foto)
    assert c["impronta"] == foto["impronta"]
    assert "clip" not in c and all(x["tipo"] == "video" for x in c["clip_video"])


def test_elimina_solo_copie_e_mai_la_corrente(ambiente):
    r, t = ambiente
    with pytest.raises(ErroreToolkit, match="Non sono copie"):
        lavoro.elimina_timeline_copie(["Timeline 1"], "via di Diego")
    with pytest.raises(ErroreToolkit, match="via di Diego"):
        lavoro.elimina_timeline_copie(["BACKUP 01 - X"], " ")


def test_non_usati_nel_reel(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    reel = tmp_path / "REEL 019"
    for d in ("GRAFICHE", "video", "SFX/CLAUDE mix v1", "SFX/CLAUDE mix v2"):
        (reel / d).mkdir(parents=True)
    (reel / "GRAFICHE" / "Sottotitoli_v1.mov").write_bytes(b"1")
    (reel / "GRAFICHE" / "Sottotitoli_v3.mov").write_bytes(b"3")
    (reel / "video" / "C1.MP4").write_bytes(b"v")
    (reel / "video" / "C1.trascrizione.json").write_text("{}")
    (reel / "SFX" / "CLAUDE mix v1" / "a.wav").write_bytes(b"a")
    (reel / "SFX" / "CLAUDE mix v2" / "a.wav").write_bytes(b"a")
    (reel / "MASTER_4K.mp4").write_bytes(b"m")
    usati = {str(reel / "GRAFICHE" / "Sottotitoli_v3.mov"), str(reel / "video" / "C1.MP4"),
             str(reel / "SFX" / "CLAUDE mix v2" / "a.wav")}
    monkeypatch.setattr(lavoro, "_file_usati_dal_progetto", lambda: usati)
    trovati = {os.path.relpath(e["file"], reel) for e in lavoro.file_di_lavoro_non_usati(str(reel))}
    assert trovati == {"GRAFICHE/Sottotitoli_v1.mov", "video/C1.trascrizione.json", "SFX/CLAUDE mix v1"}


def test_misura_tracce_su_copie_un_render_alla_volta(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    monkeypatch.setattr(misure_audio, "FILE_LOTTI", str(tmp_path / "lotti.json"))
    monkeypatch.setattr(operazioni, "CARTELLA_PROVE", str(tmp_path / "prove"))
    t.tracce["audio"] = [[FintoItem("voce", 90000, 90100, 0)], [FintoItem("musica", 90000, 90100, 0)]]
    misurati = []
    monkeypatch.setattr(misure_audio.audio, "misura_loudness",
                        lambda f: misurati.append(os.path.basename(f)) or {"lufs_integrati": -15.2, "true_peak_dbtp": -1.9})
    out = misure_audio.misura_tracce_audio({"voce": [1], "musica": [2]})
    assert out["esito"] == "in_corso" and out["gruppi"] == ["mix", "voce", "musica"]
    assert r.p.corrente is t  # si resta sulla timeline di Diego
    assert len(r.p.timeline) == 4  # 3 copie temporanee
    for _ in range(5):
        st = misure_audio.stato_misure_tracce(out["id_lotto"])
        if st["esito"] != "in_corso":
            break
    assert st["esito"] == "ok", st
    assert set(st["misure"]) == {"mix", "voce", "musica"} and len(misurati) == 3
    assert [x.GetName() for x in r.p.timeline] == ["Timeline 1"]  # copie cancellate
    assert st["registrato_nel_cancello_audio"] and st["suggerimento_master"]["ceiling_dbtp"] == -1.0
    assert len(t.tracce["audio"][0]) == 1  # timeline di Diego intatta


def test_misura_tracce_rifiuta_tracce_inesistenti(ambiente):
    with pytest.raises(ErroreToolkit, match="inesistenti"):
        misure_audio.misura_tracce_audio({"voce": [5]})
