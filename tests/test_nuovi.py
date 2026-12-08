import numpy as np
import pytest

from resolve_toolkit import (avvio, calibrazione, color, connessione, effetti, grafiche, immagini, lavoro,
                             montaggio, musica, operazioni, regole)
from resolve_toolkit.connessione import ErroreToolkit
from resolve_toolkit.stato import fotografia
from finto_resolve import FintaTimeline, FintoGrafo, FintoItem, FintoMPI, FintoResolve
from resolve_toolkit import audio


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrazione, "FILE", str(tmp_path / "cal.json"))
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(effetti, "CARTELLA_COMP", str(tmp_path / "comp"))
    monkeypatch.setattr(immagini, "CARTELLA_TEMP", str(tmp_path / "temp"))
    monkeypatch.setattr(operazioni, "ATTESA_PAGINA_S", 0)
    monkeypatch.setattr(regole, "FILE_UTENTE", str(tmp_path / "nessuno.json"))
    r = FintoResolve()
    t = r.p._aggiungi(FintaTimeline("REEL 016"))
    mpi = r.p.radice.clip[0]
    t.tracce["video"][0] += [FintoItem("C6594.MP4", 90000, 90050, 10, mpi), FintoItem("C6595.MP4", 90050, 90100, 0, mpi)]
    connessione.imposta_resolve(r)
    yield r, t
    connessione.imposta_resolve(None)


# ---------------------------------------------------------------- avvio

def test_avvio_segnala_fps_diversi(ambiente):
    r, t = ambiente
    t.tracce["video"][0][0].mpi = FintoMPI("X.MP4", fps="24")
    out = avvio.avvio_reel("prato-pescheria")
    assert out["esito"] == "da_risolvere"
    assert any("24" in p and "frame persi" in p for p in out["problemi"])
    assert "protocollo-reel-diego" in out["skill_da_caricare"]


# ---------------------------------------------------------------- color

def test_stato_color_catena_non_adatta(ambiente):
    r, t = ambiente
    t.tracce["video"][0][1].mpi = FintoMPI("DJI.MP4", gamma="D-Log M")
    out = color.stato_color()
    assert out["esito"] == "da_verificare"
    assert any("NON adatta" in a and "C6595" in a for a in out["avvisi"])


def test_cancello_scope(ambiente):
    r, t = ambiente
    assert color.color_completa()["esito"] == "aperta"
    with pytest.raises(ErroreToolkit, match="davvero"):
        color.registra_controllo_scope("C6594.MP4", "ok", "ok", "ok", "ok")
    for n in ("C6594.MP4", "C6595.MP4"):
        color.registra_controllo_scope(n, "bianchi R=G=B a 890", "picchi a 920, neri a 64", "pelle sulla linea", "ok")
    assert color.color_completa()["esito"] == "completa"
    color.segna_modifica_color("C6595.MP4")
    out = color.color_completa()
    assert out["esito"] == "aperta" and out["senza_controllo_scope"] == ["C6595.MP4"]
    # nodi cambiati via script dopo il controllo -> il controllo non vale
    color.registra_controllo_scope("C6595.MP4", "bianchi R=G=B a 890", "picchi a 920, neri a 64", "pelle ok sulla linea", "ok")
    t.tracce["video"][0][0].grafo.etichette.append("Nuovo nodo")
    assert "nodi cambiati" in color.color_completa()["senza_controllo_scope"][0]


def test_gruppo_colore(ambiente):
    r, t = ambiente
    imp = fotografia()["impronta"]
    with pytest.raises(ErroreToolkit, match="non esiste"):
        color.assegna_gruppo_colore(imp, "Pelle", ["C6594.MP4"])
    out = color.assegna_gruppo_colore(imp, "Pelle", ["C6594.MP4", "MANCA.MP4"], crea_se_manca=True)
    assert out["assegnate"] == ["C6594.MP4"] and out["non_trovate"] == ["MANCA.MP4"]


def test_analisi_colore_dominante():
    img = np.full((100, 100, 3), 60, np.float32)
    img[:10, :10] = [200, 210, 245]  # bianchi bluastri
    m = immagini.analizza_colore(img)
    assert m["dominante_bianchi"] > 40
    neutro = immagini.analizza_colore(np.full((50, 50, 3), 128, np.float32))
    f = immagini.fuori_media({"a": m, "b": neutro, "c": neutro})
    assert any(x["clip"] == "a" for x in f)


# ---------------------------------------------------------------- grafiche

def test_fasce_libere_tolgono_visi():
    f = grafiche.fasce_libere([{"x": 300, "y": 500, "w": 400, "h": 400, "tipo": "viso"}], margine=30)
    assert f == [[250.0, 470.0], [930.0, 1470.0]]


def test_piano_sottotitoli_stile_obbligatorio_e_lato(ambiente):
    parole = [{"testo": "Ciao", "inizio_s": 0.0, "fine_s": 0.3}, {"testo": "a", "inizio_s": 0.3, "fine_s": 0.4},
              {"testo": "tutti.", "inizio_s": 0.4, "fine_s": 0.8}, {"testo": "Oggi", "inizio_s": 2.5, "fine_s": 2.8}]
    zone = {"fps": "25", "inizio_timeline": 90000, "clip": [
        {"inizio": 90000, "fine": 90050, "box": []},
        {"inizio": 90050, "fine": 90100, "box": [{"x": 650, "y": 1350, "w": 200, "h": 150, "tipo": "testo"}]}]}
    with pytest.raises(ErroreToolkit, match="stile"):
        grafiche.piano_sottotitoli(parole, {}, zone, 80)
    with pytest.raises(ErroreToolkit, match="Interlinea"):
        grafiche.piano_sottotitoli(parole, {"font": "X", "interlinea": 1.4}, zone, 80)
    out = grafiche.piano_sottotitoli(parole, {"font": "X", "interlinea": 0.85}, zone, 80)
    righe = out["righe"]
    assert righe[0]["testo"] == "Ciao a tutti." and righe[0]["allineamento"] == "centro"
    assert righe[1]["allineamento"] == "centro"  # 0.2.10: sempre centrati, mai di lato (29 nov 2026)
    assert len({r["y_centro_px"] for r in righe}) == 1  # tutti alla stessa altezza


def test_titolo_fuori_safe_zone(ambiente):
    with pytest.raises(ErroreToolkit, match="safe zone"):
        grafiche.crea_titolo_fusion(fotografia()["impronta"], 1, "X", {"font": "A"}, [540, 1700])
    out = grafiche.crea_titolo_fusion(fotografia()["impronta"], 1, "X", {"font": "A", "interlinea": 0.9}, [540, 1300])
    assert out["esito"] == "ok" and out["comp_salvata"]


# ---------------------------------------------------------------- effetti

def test_scala_massima_testa():
    viso = [{"x": 440, "y": 300, "w": 200, "h": 260}]
    s = effetti.scala_massima(viso, (540, 960), 1920, 1080, 40)
    testa = 300 - 0.35 * 260
    assert 960 + (testa - 960) * s == pytest.approx(40, abs=1)


def test_punch_in_e_divieti(ambiente):
    r, t = ambiente
    visi = [{"x": 440, "y": 300, "w": 200, "h": 260, "tipo": "viso"}]
    imp = fotografia()["impronta"]
    with pytest.raises(ErroreToolkit, match="taglia la testa"):
        effetti.applica_effetto(imp, 1, "punch_in", {"scala": 1.8, "da": 0, "a": 20}, visi=visi)
    # 0.2.19: senza visi li rileva da solo sulla clip (prima si fermava); "zoom" vale come "scala"
    auto = effetti.applica_effetto(imp, 1, "punch_in", {"zoom": 1.05, "da": 0, "a": 20})
    assert auto["dettaglio"]["visi_rilevati_auto"] is True
    imp = fotografia()["impronta"]
    out = effetti.applica_effetto(imp, 1, "punch_in", {"scala": 1.15, "da": 0, "a": 20}, visi=visi)
    assert out["esito"] == "ok" and out["comp_salvate"]
    with pytest.raises(ErroreToolkit, match="vietato"):
        effetti.applica_effetto(imp, 1, "Drop Warp", {})
    out = effetti.transizione(imp, 1, "whip", 8)
    assert out["uscita"]["clip"] == "C6594.MP4" and out["entrata"]["clip"] == "C6595.MP4"


def test_catena_fusion_non_perde_effetti(ambiente):
    r, t = ambiente
    item, comp = effetti.comp_della_clip(t, 1, 1)
    a = effetti.inserisci_prima_di_mediaout(comp, comp.AddTool("Transform"))
    comp.FindTool("MediaOut1").Input = type("I", (), {"GetConnectedOutput": lambda s: type("O", (), {"GetTool": lambda s: a})()})()
    b = effetti.inserisci_prima_di_mediaout(comp, comp.AddTool("Blur"))
    assert b.collegati["Input"] is a and comp.FindTool("MediaOut1").collegati["Input"] is b


def test_clip_orizzontali(ambiente):
    r, t = ambiente
    t.tracce["video"][0][1].mpi = FintoMPI("H.MP4", res="3840x2160")
    assert effetti.clip_orizzontali()["orizzontali"][0]["nome"] == "C6595.MP4"


# ---------------------------------------------------------------- parlato

def test_segmenti_parlato():
    sil = [{"inizio_s": 1.0, "fine_s": 1.6, "durata_s": 0.6}, {"inizio_s": 3.0, "fine_s": 3.4, "durata_s": 0.4}]
    assert montaggio.segmenti_parlato(sil, 5.0, margine_s=0.05) == [[0.0, 1.05], [1.55, 3.05], [3.35, 5.0]]


def test_monta_parlato(ambiente):
    r, t = ambiente
    out = montaggio.monta_parlato("C6594.MP4", [[0.0, 1.0], [1.6, 2.0]], "REEL 016 parlato")
    assert out["segmenti"] == 2 and out["durata_frame"] == 35
    nuova = r.p.GetCurrentTimeline()
    v = nuova.GetItemListInTrack("video", 1)
    assert [(i.GetStart(), i.GetEnd()) for i in v] == [(90000, 90025), (90025, 90035)]
    # 0.2.19: nome già usato da una timeline piena -> _v2 (non si ferma e non tocca la prima)
    di_nuovo = montaggio.monta_parlato("C6594.MP4", [[0, 1]], "REEL 016 parlato")
    assert di_nuovo["timeline"] == "REEL 016 parlato_v2"
    assert len(nuova.GetItemListInTrack("video", 1)) == 2


# ---------------------------------------------------------------- musica

def test_griglia_fase_e_frasi():
    n = 96
    battiti = np.arange(n) * 0.5
    cambio = np.array([1.0 if (i - 1) % 4 == 0 else 0.1 for i in range(n)])  # primo battito alla fase 1
    novita = np.array([1.0 if (i - 9) % 32 == 0 else 0.1 for i in range(n)])  # frasi da 9
    g = musica.griglia_da_battiti(battiti, cambio, novita)
    assert g["fase_primo_battito"] == 1 and g["indici_frasi"][:2] == [9, 41]


def _griglia():
    b = [round(i * 0.5, 3) for i in range(160)]
    return {"battiti_s": b, "battute_s": b[::4], "frasi_s": b[::32], "durata_battito_s": 0.5,
            "inizio_vero_s": 0.0, "fine_vera_s": 80.0}


def test_verifica_taglio_e_piano_base():
    g = _griglia()
    assert musica.verifica_taglio(g, 16.01)["esito"] == "ok"
    assert musica.verifica_taglio(g, 16.1)["esito"] == "fuori_tempo"
    pb = musica.piano_base(g, 30.0)
    (a0, a1), (b0, b1) = pb["tratti_s"]
    assert a0 == 0.0 and b1 == 80.0 and a1 in g["frasi_s"] and b0 in g["frasi_s"]
    assert abs(pb["durata_s"] - 30.0) <= 8


def test_piano_raffica_regole():
    g = _griglia()
    clip = [{"nome": f"B{i}", "orientamento": "verticale", "durata_s": 2} for i in range(4)]
    out = musica.piano_raffica(g, 10.0, 12.0, clip)
    assert [p["clip"] for p in out["piano"]] == ["B0", "B1", "B2", "B3"]
    with pytest.raises(ErroreToolkit, match="ripetute"):
        musica.piano_raffica(g, 10, 12, clip + [clip[0]])
    with pytest.raises(ErroreToolkit, match="orizzontali"):
        musica.piano_raffica(g, 10, 12, [{"nome": "H", "orientamento": "orizzontale"}])
    with pytest.raises(ErroreToolkit, match="diverse"):
        musica.piano_raffica(g, 10, 14, clip)


def _scrivi_wav(path, y, sr):
    import wave
    pcm = (np.clip(y, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())


def _brano_sintetico(bpm, battute=40, sr=22050, partenza_s=0.8):
    """Cassa su ogni battito, accordo che cambia a ogni battuta, timbro che cambia ogni 8 battute."""
    periodo = 60 / bpm
    durata = partenza_s + battute * 4 * periodo + 2
    t_tot = np.arange(int(durata * sr)) / sr
    y = np.zeros_like(t_tot, dtype=np.float32)
    accordi = [(220, 277, 330), (196, 247, 294), (175, 220, 262), (165, 208, 247)]
    for k in range(battute * 4):
        t0 = partenza_s + k * periodo
        i = int(t0 * sr)
        n = int(0.12 * sr)
        tt = np.arange(n) / sr
        y[i:i + n] += 0.6 * np.sin(2 * np.pi * 60 * tt) * np.exp(-tt * 30)
        if k % 4 == 0:  # nuova battuta: nuovo accordo
            n2 = int(4 * periodo * sr)
            tt2 = np.arange(n2) / sr
            acc = accordi[(k // 4) % 4]
            seg = sum(np.sin(2 * np.pi * f * tt2) for f in acc) * 0.06
            if (k // 32) % 2 == 1:  # frase B: timbro più brillante
                seg = seg + 0.05 * np.sign(np.sin(2 * np.pi * acc[0] * 4 * tt2))
            y[i:i + n2] += seg[: len(y) - i]
    return y, sr, partenza_s, periodo


@pytest.mark.parametrize("bpm", [107.67, 124.0, 93.5])
def test_analizza_brano_numpy(tmp_path, bpm):
    y, sr, partenza, periodo = _brano_sintetico(bpm)
    path = tmp_path / "brano.wav"
    _scrivi_wav(path, y, sr)
    out = musica.analizza_brano(str(path), bpm_artlist=bpm)
    assert abs(out["bpm_misurato"] - bpm) < 0.1, out["bpm_misurato"]
    assert out["confronto_bpm"].startswith("coincide")
    # le battute devono cadere sui veri primi battiti (multipli di 4 battiti dalla partenza)
    for b in out["battute_s"][:6]:
        k = (b - partenza) / periodo
        assert abs(k - round(k / 4) * 4) < 0.15, (b, k)
    # almeno una frase rilevata su un vero inizio frase (ogni 32 battiti)
    assert any(abs(((f - partenza) / periodo) % 32) < 0.2 or abs(((f - partenza) / periodo) % 32 - 32) < 0.2
               for f in out["frasi_s"]), out["frasi_s"]
    assert abs(out["inizio_vero_s"] - partenza) < 0.1


# ---------------------------------------------------------------- lavoro

def test_passaggio_novita_audio(ambiente):
    lavoro.scrivi_passaggio("montaggio", ["tagli"], ["fotogrammi ai tagli"], ["color"], ["musica"], "abc")
    assert lavoro.leggi_passaggio()["ultima"]["fase"] == "montaggio"
    lavoro.registra_stile("prato", "016", "Anton bold giallo pop", ["punch_in", "flash"], ["whip"])
    assert lavoro.controlla_novita("Anton bold giallo pop", ["punch_in", "flash"], ["whip"])["esito"] == "troppo_simile"
    assert lavoro.controlla_novita("serif corsivo bianco fade", ["glow"], ["blur"])["esito"] == "ok"
    assert lavoro.chiudi_audio({"lufs_integrati": -14.1, "true_peak_dbtp": -1.2})["esito"] == "aperto"
    lavoro.registra_misure_audio(-16.0, -22.0, -18.0, "Fairlight Absolute Scale", voce_pulita=True)
    assert lavoro.chiudi_audio({"lufs_integrati": -14.1, "true_peak_dbtp": -1.2})["esito"] == "ok"
    assert lavoro.chiudi_audio({"lufs_integrati": -11.0, "true_peak_dbtp": -0.2})["esito"] == "aperto"


def test_cestino_solo_file_del_toolkit(ambiente):
    with pytest.raises(ErroreToolkit, match="via di Diego"):
        lavoro.sposta_nel_cestino(["/x"], "")
    with pytest.raises(ErroreToolkit, match="non creato dal toolkit"):
        lavoro.sposta_nel_cestino(["/Volumes/Tokiro 01/girato.mov"], "Diego: cancella")


def test_whip_curve_e_comp_testo():
    xk, bk = effetti.chiavi_whip(50, 54, "sinistra", "uscita")
    assert xk[0] == (50, 0.5) and xk[-1][1] == pytest.approx(-0.1) and bk[0][1] == 0 and bk[-1][1] == pytest.approx(0.3)
    xk, bk = effetti.chiavi_whip(0, 4, "sinistra", "entrata")
    assert xk[0][1] == pytest.approx(1.1) and xk[-1] == (4, 0.5) and bk[-1][1] == 0
    from finto_resolve import COMP_MINIMA
    out = effetti.patch_testo_comp(COMP_MINIMA, "Whip", xk, [(0, 0.5)], blur=bk)
    # Center animato con XYPath, non BezierSpline sul Point; catena MediaIn -> Transform -> Blur -> MediaOut
    assert "Whip1Center = XYPath" in out and 'SourceOp = "Whip1Center"' in out
    assert 'Input = Input { SourceOp = "MediaIn1"' in out and 'SourceOp = "Whip1Blur", Source = "Output"' in out
    assert out.count("MediaOut1 = Saver") == 1 and "Edges = Input { Value = 3, }" in out
    # secondo whip sulla stessa clip: nomi nuovi, si aggancia al precedente
    out2 = effetti.patch_testo_comp(out, "Whip", xk, [(0, 0.5)], blur=bk)
    assert "Whip2Transform" in out2 and out2.count("MediaOut1 = Saver") == 1
    assert 'Input = Input { SourceOp = "Whip1Blur", Source = "Output", }' in out2


def test_punch_in_non_sposta_il_quadro(ambiente):
    r, t = ambiente
    visi = [{"x": 440, "y": 300, "w": 200, "h": 260, "tipo": "viso"}]
    imp = fotografia()["impronta"]
    effetti.applica_effetto(imp, 1, "punch_in", {"scala": 1.15, "da": 0, "a": 20, "centro_px": [400, 700]}, visi=visi)
    item = t.GetItemListInTrack("video", 1)[0]
    comp = item.comps[-1]
    tr = [s for s in comp.strumenti.values() if getattr(s, "tipo", "") == "Transform"][-1]
    assert tr.ingressi["Center"] == {1: 0.5, 2: 0.5} and tr.ingressi["MotionBlur"] == 1


def test_livelli_confronto_audio_identico(tmp_path):
    import wave, numpy as np
    from resolve_toolkit import audio
    def scrivi(nome, gain):
        x = (np.sin(np.arange(48000) / 48000 * 2 * np.pi * 440) * 0.3 * gain * 32767).astype(np.int16)
        w = wave.open(str(tmp_path / nome), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(x.tobytes()); w.close()
        return str(tmp_path / nome)
    a, b, c = scrivi("a.wav", 1), scrivi("b.wav", 1), scrivi("c.wav", 0.5)
    with pytest.raises(ErroreToolkit, match="stesso audio"):
        audio.livelli_nei_punti(a, [0.5], confronto=b)
    out = audio.livelli_nei_punti(a, [0.5], confronto=c)
    assert out["impronta_audio"] and out["punti"][0]["differenza_rms_dbfs"] is not None


def test_trascrizione_spazzatura_segnalata(tmp_path):
    import json
    from resolve_toolkit import montaggio
    base = str(tmp_path / "x.trascrizione")
    json.dump({"transcription": [{"text": "[_BEG_]" if i % 2 else "...", "offsets": {"from": i * 100, "to": i * 100 + 90}}
                                 for i in range(30)]}, open(base + ".json", "w"))
    assert montaggio._leggi_trascrizione(base)["esito"] == "sospetto"


# ---------------------------------------------------------------- correzioni 0.2.7 (reel Esosomi, 22 nov 2026)

def test_connessione_unica(monkeypatch):
    """scriptapp() a ogni chiamata dava oggetti di connessioni diverse che Resolve rifiutava."""
    import sys, types
    connessione.imposta_resolve(None)
    aperte = []

    class R:
        def GetVersionString(self): return "21.2"
    mod = types.ModuleType("DaVinciResolveScript")
    mod.scriptapp = lambda nome: aperte.append(R()) or aperte[-1]
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", mod)
    a, b = connessione.resolve(), connessione.resolve()
    assert a is b and len(aperte) == 1
    a.GetVersionString = lambda: (_ for _ in ()).throw(RuntimeError("caduta"))
    c = connessione.resolve()
    assert c is not a and len(aperte) == 2
    connessione.imposta_resolve(None)


def test_backup_resta_sull_originale(ambiente):
    r, t = ambiente
    out = operazioni.backup_timeline(fotografia()["impronta"])
    assert r.p.GetCurrentTimeline().GetName() == "REEL 016" and out["timeline_corrente_verificata"]


def test_backup_si_ferma_se_non_torna(ambiente, monkeypatch):
    r, t = ambiente
    monkeypatch.setattr(r.p, "SetCurrentTimeline", lambda x: False)
    monkeypatch.setattr(operazioni.time, "sleep", lambda s: None)
    with pytest.raises(ErroreToolkit, match="rimasto sulla copia"):
        operazioni.backup_timeline(fotografia()["impronta"])


def test_inserisci_su_timeline_non_corrente(ambiente):
    r, t = ambiente
    altra = r.p._aggiungi(FintaTimeline("ALTRA"))
    r.p.corrente = altra
    imp = fotografia("REEL 016")["impronta"]
    out = operazioni.inserisci_clip(imp, "Musica.wav", 0, 20, 2, 10, "video", None, "REEL 016")
    assert out["esito"] == "ok" and out["inizio_relativo"] == 10
    assert not any(altra.tracce["video"][0]) and len(t.tracce["video"]) == 2


def test_confronto_stessa_clip_due_volte(ambiente):
    """Overlay inserito su una traccia che ha già una clip con lo stesso nome: non è 'spostata'."""
    r, t = ambiente
    imp = fotografia()["impronta"]
    operazioni.inserisci_clip(imp, "Musica.wav", 0, 20, 2, 0, "video")
    imp = fotografia()["impronta"]
    out = operazioni.inserisci_clip(imp, "Musica.wav", 0, 20, 2, 60, "video")
    assert out["esito"] == "ok" and not out["confronto"]["spostate"]


def test_scope_con_parte_del_nome(ambiente):
    r, t = ambiente
    t.tracce["video"][0][1].nome = "Green_Leaf_With_Oil_uhd.mp4"
    out = color.registra_controllo_scope("green_leaf", "bianchi R=G=B a 890", "picchi a 920", "pelle sulla linea", "ok")
    assert out["clip_registrate"] == 1
    with pytest.raises(ErroreToolkit, match="Clip in timeline"):
        color.registra_controllo_scope("foglia", "bianchi R=G=B a 890", "picchi a 920", "pelle sulla linea", "ok")


def _scope_ok(*nomi, **kw):
    for n in nomi:
        color.registra_controllo_scope(n, "bianchi R=G=B a 890", "picchi a 920, neri a 64", "pelle sulla linea", "ok", **kw)


def test_color_completa_blocca_i_bruciati(ambiente):
    """22 nov 2026: 'completa' con clip sovraesposte. Ora un frame per clip viene misurato."""
    r, t = ambiente
    bruciata = np.full((64, 36, 3), 120, np.uint8)
    bruciata[:20] = 255  # ~31% di pixel a 255
    r.p.immagini = {(90050, 90100): bruciata}
    _scope_ok("C6594.MP4", "C6595.MP4")
    out = color.color_completa()
    assert out["esito"] == "aperta"
    assert any("C6595" in s["clip"] and "bruciati" in " ".join(s["motivi"]) for s in out["segnalate_dalle_misure"])
    _scope_ok("C6595.MP4", eccezione="fondo bianco voluto della grafica")
    out = color.color_completa()
    assert out["esito"] == "completa" and out["eccezioni_accettate"]


def test_color_completa_blocca_pelle_piu_chiara(ambiente):
    r, t = ambiente
    t.tracce["video"][0].append(FintoItem("C6596.MP4", 90100, 90150, 0, t.tracce["video"][0][0].mpi))

    def viso(y):  # frame quasi tutto pelle con luminanza diversa
        img = np.zeros((64, 36, 3), np.uint8)
        img[:] = [min(255, y + 40), y, max(0, y - 15)]
        return img
    r.p.immagini = {(90000, 90050): viso(110), (90050, 90100): viso(112), (90100, 90150): viso(160)}
    _scope_ok("C6594.MP4", "C6595.MP4", "C6596.MP4")
    out = color.color_completa()
    assert out["esito"] == "aperta"
    assert any("C6596" in s["clip"] and "pelle più chiara" in " ".join(s["motivi"]) for s in out["segnalate_dalle_misure"])


def test_render_di_prova_nella_cartella_progetto(ambiente, tmp_path):
    r, t = ambiente
    progetto_dir = tmp_path / "05. ESOSOMI"
    (progetto_dir / "video").mkdir(parents=True)
    t.tracce["video"][0][0].mpi = FintoMPI("C5493.MP4", path=str(progetto_dir / "video") + "/")
    assert operazioni.cartella_claude_progetto() == str(progetto_dir / "_claude")
    out = operazioni.render_di_prova(0, 50)
    assert out["file"].startswith(str(progetto_dir / "_claude"))


def test_attacchi_corretti_dopo_le_pause(monkeypatch):
    sr = 16000
    x = np.zeros(sr * 3, np.float32)
    x[int(0.2 * sr):int(1.0 * sr)] = 0.3 * np.sin(np.arange(int(0.8 * sr)) * 0.2)   # prima parola
    x[int(1.6 * sr):int(2.5 * sr)] = 0.3 * np.sin(np.arange(int(0.9 * sr)) * 0.2)   # attacco vero a 1,6 s
    x += 0.0005 * np.random.default_rng(0).standard_normal(len(x)).astype(np.float32)
    # 0.2.10: il finto deve restituire ciò che restituisce il vero (prima leggi_pcm finto dava l'array e il
    # vero la tupla (campioni, sr): il test passava e sul Mac la correzione non scattava mai)
    n = len(x) // 160
    db = 20 * np.log10(np.sqrt((x[:n * 160].astype(np.float64).reshape(n, 160) ** 2).mean(axis=1)) + 1e-9)
    monkeypatch.setattr(montaggio, "inviluppo_db", lambda path: (db, len(x) / sr))
    parole = [{"testo": "uno", "inizio_s": 0.2, "fine_s": 1.0}, {"testo": "due", "inizio_s": 1.9, "fine_s": 2.5}]
    assert montaggio.correggi_attacchi(parole, "finto.wav") == 1
    assert abs(parole[1]["inizio_s"] - 1.58) <= 0.03 and parole[1]["inizio_whisper_s"] == 1.9


def test_pelle_misurata_nei_visi_non_su_carne_e_foglie():
    """Siringa sulla carne e foglia: niente allarme pelle se in quelle clip non c'è un viso."""
    def frame(rgb):
        return np.full((60, 40, 3), rgb, np.float32)
    viso = frame([190, 140, 120]); visi = [{"x": 5, "y": 5, "w": 30, "h": 30, "tipo": "viso"}]
    m = {"parlato1": immagini.analizza_colore(viso, visi), "parlato2": immagini.analizza_colore(viso, visi),
         "carne": immagini.analizza_colore(frame([170, 60, 70])), "foglia": immagini.analizza_colore(frame([150, 140, 60]))}
    assert m["parlato1"]["pelle"]["da_viso"]
    assert not any("pelle" in " ".join(x["motivi"]) for x in immagini.fuori_media(m))


# ---------------------------------------------------------------- 0.2.8 (errori del REEL 017, 23 nov 2026)

def test_render_prova_solo_audio_non_spegne_export_video(ambiente, tmp_path):
    r, t = ambiente
    out = operazioni.render_di_prova(0, 50, solo_audio=True, cartella=str(tmp_path / "prove"))
    s = r.p.render_impostazioni
    assert s["ExportVideo"] is True and s["AudioCodec"] == "lpcm"
    assert (s["FormatWidth"], s["FormatHeight"]) == (540, 960)
    assert out["file"].startswith(str(tmp_path / "prove"))


def test_render_sicuro_va_nella_cartella_del_reel(ambiente, tmp_path):
    r, t = ambiente
    reel = tmp_path / "REEL 017"
    (reel / "video").mkdir(parents=True)
    t.tracce["video"][0][0].mpi = FintoMPI("C7452.MP4", path=str(reel / "video") + "/")
    out = operazioni.render_sicuro("", "MASTER_4K", "Diego: esporta 4K", formato="mp4", codec="H265",
                                   profilo="Main10", tag_colore="Rec.709", tag_gamma="Gamma 2.2",
                                   larghezza=2160, altezza=3840, bitrate=75000, deliver_verificato=True, fps_confermati=25)
    s = r.p.render_impostazioni
    assert out["file"] == str(reel / "MASTER_4K.mp4")
    assert s["EncodingProfile"] == "Main10" and s["ColorSpaceTag"] == "Rec.709" and s["GammaTag"] == "Gamma 2.2"
    # 0.2.19: Force sizing/debayer non sono più "a mano": scritte via preset e rilette
    assert out["deliver_verificato_via_preset"]["force_sizing"] is True
    out2 = operazioni.render_sicuro("/Users/mac/Desktop/X", "M", "Diego: esporta", formato="mp4", codec="H264", deliver_verificato=True, fps_confermati=25)
    assert "fuori dal progetto" in out2["avvisi"][0]


def test_sostituisci_clip_tiene_grade_e_trasformazioni(ambiente):
    r, t = ambiente
    for n in ("sub_v02.mov", "sub_v03.mov"):
        m = FintoMPI(n); m.props["Frames"] = "50"; r.p.radice.clip.append(m)
    operazioni.inserisci_clip(fotografia()["impronta"], "sub_v02.mov", 0, 50, 3, 20, tipo="video")
    vecchia = t.tracce["video"][2][0]
    vecchia.grafo = FintoGrafo(["CST Rec709 -> DWG"])
    vecchia.SetProperty("Tilt", -255.0)
    tracce_prima = len(t.tracce["video"])
    out = operazioni.sostituisci_clip(fotografia()["impronta"], vecchia.GetUniqueId(), "sub_v03.mov")
    nuova = t.tracce["video"][2][0]
    assert out["grade_copiata"] is True and nuova.grafo.etichette == ["CST Rec709 -> DWG"]
    assert nuova.GetProperty("Tilt") == -255.0 and "Tilt" in out["proprieta_rimesse"]
    assert len(t.tracce["video"]) == tracce_prima  # traccia d'appoggio tolta
    c = out["confronto"]  # 0.2.9: niente conteggio della copia d'appoggio
    assert c["clip_prima"] == c["clip_dopo"] and len(c["sparite"]) == 1 and len(c["nuove"]) == 1
    assert "attenzione_conteggio" not in out


def test_parole_schiacciate_ridistribuite():
    from resolve_toolkit.montaggio import ridistribuisci_schiacciate
    p = [{"testo": "Ma", "inizio_s": 4.06, "fine_s": 4.08},
         {"testo": "Eccoli", "inizio_s": 17.2, "fine_s": 17.2}, {"testo": "i", "inizio_s": 17.2, "fine_s": 17.2},
         {"testo": "nostri", "inizio_s": 17.2, "fine_s": 17.2}, {"testo": "spedini", "inizio_s": 17.2, "fine_s": 17.34},
         {"testo": "di", "inizio_s": 17.34, "fine_s": 17.7}, {"testo": "pesce.", "inizio_s": 17.7, "fine_s": 19.16}]
    assert ridistribuisci_schiacciate(p) == 6
    assert p[0] == {"testo": "Ma", "inizio_s": 4.06, "fine_s": 4.08}  # parole corte vere non si toccano
    inizi = [w["inizio_s"] for w in p[1:]]
    assert inizi == sorted(inizi) and len(set(inizi)) == 6 and p[-1]["fine_s"] == 19.16
    assert p[4]["inizio_s"] > 17.8  # "spiedini" non più a 17,2


def test_mappa_zone_parziale_e_ripresa(ambiente, monkeypatch):
    from resolve_toolkit import grafiche
    r, t = ambiente
    t.tracce["video"][0].append(FintoItem("C7002.MP4", 90050, 90100, 0))
    monkeypatch.setattr(grafiche.visione, "rileva", lambda p: {"motore": "finto", "box": []})
    monkeypatch.setattr(grafiche, "registra_file", lambda *a: None)
    monkeypatch.setattr(grafiche, "TEMPO_MAX_MAPPA_S", -1)
    out = grafiche.mappa_zone(campioni_per_clip=1)
    assert out["esito"] == "parziale" and out["continua_da"] == 1
    monkeypatch.setattr(grafiche, "TEMPO_MAX_MAPPA_S", 50)
    out = grafiche.mappa_zone(campioni_per_clip=1, da_clip=1)
    assert out["esito"] == "ok" and len(out["clip"]) == 3


def _ffmpeg_ok():
    import shutil
    return shutil.which("ffmpeg") is not None


@pytest.mark.senza_video
@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg assente")
def test_controllo_consegna_bitrate_bit_e_audio(tmp_path):
    import subprocess
    f = tmp_path / "m.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=216x384:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-shortest", str(f)], check=True)
    out = audio.controllo_consegna(str(f), 216, 384, codec_video="H265", bit_colore=10,
                                   codec_audio="aac", frequenza_audio=48000, fps=25, lufs_obiettivo=-20,
                                   tolleranza_lufs=20, true_peak_max=0)
    assert out["formato"]["bit_colore"] == 8 and out["formato"]["profilo_video"]
    assert out["controlli"]["codec_video"] is False and out["controlli"]["bit_colore"] is False
    assert out["controlli"]["codec_audio"] and out["controlli"]["frequenza_audio"] and out["controlli"]["fps"]
    assert set(out["falliti"]) == {"codec_video", "bit_colore", "tag_colore"}


@pytest.mark.skipif(not _ffmpeg_ok(), reason="ffmpeg assente")
def test_colori_overlay_segnala_arancio_diventato_giallo(tmp_path):
    import subprocess
    from resolve_toolkit import grafiche
    ov, rd = tmp_path / "ov.mov", tmp_path / "rd.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xFFAA00@1.0:s=108x192:r=25:d=1",
                    "-c:v", "qtrle", "-pix_fmt", "argb", str(ov)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xF4F23B:s=108x192:r=25:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(rd)], check=True)
    out = grafiche.colori_overlay(str(ov), str(rd), [0.5])
    assert out["esito"] == "colori_cambiati" and "CST" in out["rimedio"]


# ---------------------------------------------------------------- 0.2.9 (errori del REEL 026, 29 nov 2026)

def test_render_completato_esce_dalla_coda(ambiente, tmp_path):
    r, t = ambiente
    out = operazioni.render_di_prova(0, 50, cartella=str(tmp_path / "prove"))
    assert out["esito"] == "ok" and out["coda_svuotata"] is True
    assert r.p.jobs == []


def test_render_fallito_resta_in_coda(ambiente, tmp_path):
    r, t = ambiente
    r.p.stato_job = {"JobStatus": "Failed", "CompletionPercentage": 40}
    with pytest.raises(ErroreToolkit, match="non completato"):
        operazioni.render_di_prova(0, 50, cartella=str(tmp_path / "prove"))
    assert len(r.p.jobs) == 1


def test_frame_di_controllo_dentro_claude(tmp_path):
    reel = tmp_path / "REEL 026"
    (reel / "video").mkdir(parents=True)
    master = reel / "MASTER_4K.mp4"
    assert audio.cartella_frame_controllo(str(master)) == str(reel / "_claude" / "frame" / "MASTER_4K")
    prova = reel / "_claude" / "prova_1.mov"
    assert audio.cartella_frame_controllo(str(prova)) == str(reel / "_claude" / "frame" / "prova_1")
    altrove = tmp_path / "Desktop" / "x.mp4"
    assert "_claude" not in audio.cartella_frame_controllo(str(altrove))
    assert not str(audio.cartella_frame_controllo(str(master))).endswith("_frame")


def _reel_con_claude(tmp_path, monkeypatch, t):
    reel = tmp_path / "Progetti Video 2026" / "Nico" / "REEL 026"
    (reel / "video").mkdir(parents=True)
    (reel / "_claude" / "ov").mkdir(parents=True)
    (reel / "_claude" / "prova_1.mov").write_bytes(b"x" * 1000)
    (reel / "_claude" / "ov" / "sub_00001.png").write_bytes(b"y" * 500)
    (reel / "MASTER.mp4").write_bytes(b"m")
    t.tracce["video"][0][0].mpi = FintoMPI("C7153.MP4", path=str(reel / "video") + "/")
    monkeypatch.setattr(lavoro, "regole", lambda: {"cartella_progetti": str(tmp_path / "Progetti Video 2026")})
    return reel


def test_pulisci_progetto_solo_claude(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    reel = _reel_con_claude(tmp_path, monkeypatch, t)
    with pytest.raises(ErroreToolkit, match="via di Diego"):
        lavoro.pulisci_progetto("")
    out = lavoro.pulisci_progetto("Diego: cancella definitivamente _claude", definitivo=True)
    assert out["file"] == 2 and out["mb_liberati"] == 0.0 and not (reel / "_claude").exists()
    assert (reel / "MASTER.mp4").exists() and (reel / "video").exists()
    assert lavoro.pulisci_progetto("Diego: ok", definitivo=True)["file"] == 0


def test_pulisci_progetto_tiene_file_in_uso_e_rifiuta_fuori_progetti(ambiente, tmp_path, monkeypatch):
    """4 dic 2026 (TruccaBimbi): un file usato bloccava tutta la pulizia. Ora resta lui, il resto va via."""
    r, t = ambiente
    reel = _reel_con_claude(tmp_path, monkeypatch, t)
    t.tracce["video"][0][1].mpi = FintoMPI("sub_00001.png", path=str(reel / "_claude" / "ov") + "/")
    (reel / "_claude" / "card.comp").write_text("comp")
    out = lavoro.pulisci_progetto("Diego: ok", definitivo=True)
    assert out["file"] == 1 and out["tenuti_perche_usati"] == 2
    assert (reel / "_claude" / "ov" / "sub_00001.png").exists() and (reel / "_claude" / "card.comp").exists()
    assert not (reel / "_claude" / "prova_1.mov").exists()
    monkeypatch.setattr(lavoro, "regole", lambda: {"cartella_progetti": "/Volumes/Altro"})
    with pytest.raises(ErroreToolkit, match="non è dentro"):
        lavoro.pulisci_progetto("Diego: ok", definitivo=True)


def test_ocr_scarta_falsi_testi_di_scena():
    boxes = [{"tipo": "testo", "testo": "i)}", "x": 160, "y": 43, "w": 116, "h": 104},
             {"tipo": "testo", "testo": "I", "x": 192, "y": 304, "w": 480, "h": 1280},
             {"tipo": "testo", "testo": "4.1", "x": 529, "y": 376, "w": 15, "h": 8},
             {"tipo": "testo", "testo": "EA7", "x": 938, "y": 1537, "w": 67, "h": 31},
             {"tipo": "testo", "testo": "Buone Feste", "x": 383, "y": 1087, "w": 317, "h": 51},
             {"tipo": "viso", "testo": "", "x": 380, "y": 547, "w": 435, "h": 435}]
    tenuti = [b["testo"] or "viso" for b in grafiche.box_affidabili(boxes)]
    assert tenuti == ["EA7", "Buone Feste", "viso"]


def test_controllo_grafiche_ignora_lampade(monkeypatch, tmp_path):
    from PIL import Image
    f = tmp_path / "t.png"; Image.new("RGB", (1080, 1920)).save(f)
    monkeypatch.setattr(grafiche.visione, "rileva", lambda p: {"motore": "Apple Vision", "box": [
        {"tipo": "testo", "testo": "i)}", "x": 160, "y": 43, "w": 116, "h": 104},
        {"tipo": "testo", "testo": "apertura straordinaria", "x": 300, "y": 1400, "w": 480, "h": 50}]})
    out = grafiche.controllo_grafiche([str(f)])
    assert out["esito"] == "ok" and out["problemi"] == []


def test_uniformita_esclude_light_leak_ed_endcard(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    t.tracce["video"].append([FintoItem("NicoPierri_LightLeak_Caldo_A.mov", 90000, 90016, 0)])
    endcard = FintoItem("Fondo_Natale_v2.mov", 90150, 90200, 0,
                        mpi=FintoMPI("Fondo_Natale_v2.mov", path="/Volumes/T/REEL 026/GRAFICHE/"))
    t.tracce["video"][0].append(endcard)
    screen = FintoItem("Glow.mov", 90020, 90030, 0); screen.SetProperty("CompositeMode", 3)
    t.tracce["video"][1].append(screen)
    misurate = []
    monkeypatch.setattr(immagini, "esporta_frame", lambda tl, f, p: misurate.append(p) or p)
    monkeypatch.setattr(immagini, "carica_rgb", lambda p: None)
    monkeypatch.setattr(immagini, "analizza_colore", lambda rgb, visi=None: {"pelle": 0})
    monkeypatch.setattr(immagini, "fuori_media", lambda m: [k for k in m if "Leak" in k or "Fondo" in k])
    monkeypatch.setattr(color, "registra_file", lambda *a: None)
    out = color.uniformita(cartella=str(tmp_path))
    assert out["fuori_media"] == []
    assert len(out["grafiche_escluse"]) == 3
    assert not any("Leak" in m or "Fondo" in m or "Glow" in m for m in misurate)


def test_elenca_file_creati_solo_progetto_aperto(ambiente, tmp_path, monkeypatch):
    import json, json as _j
    r, t = ambiente
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    (tmp_path / "tk").mkdir()
    voci = []
    for prog in ("REEL 026", "REEL 017", "REEL 011"):
        d = tmp_path / prog / "_claude"; d.mkdir(parents=True); (tmp_path / prog / "video").mkdir()
        for k in range(170):
            f = d / f"prova_{k}.png"; f.write_bytes(b"x" * 1000)
            voci.append({"file": str(f), "motivo": "test", "ora": "2026-11-29 10:00"})
    (tmp_path / "tk" / "file_creati.json").write_text(json.dumps(voci))
    t.tracce["video"][0][0].mpi = FintoMPI("C7153.MP4", path=str(tmp_path / "REEL 026" / "video") + "/")
    out = lavoro.elenca_file_creati()
    assert out["totale_file"] == 170 and all("REEL 026" in e["file"] for e in out["file"])
    assert len(_j.dumps(out)) < 40000 and out["totale_mb"] == 0.2
    assert lavoro.elenca_file_creati(tutti=True)["totale_file"] == 510
    assert lavoro.elenca_file_creati(tutti=True)["troncato"] is True


def test_render_sicuro_multipass_e_verifica_sul_file(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    reel = tmp_path / "REEL 026"; (reel / "video").mkdir(parents=True)
    t.tracce["video"][0][0].mpi = FintoMPI("C7153.MP4", path=str(reel / "video") + "/")
    monkeypatch.setattr(operazioni.audio, "formato", lambda path: {
        "codec_video": "h264", "larghezza": 2160, "altezza": 3840, "profilo_video": "High",
        "bitrate_video_kbps": 119511, "bitrate_audio_kbps": 320})
    out = operazioni.render_sicuro("", "MASTER_4K", "Diego: esporta 4K", formato="mp4", codec="H264",
                                   profilo="High", larghezza=2160, altezza=3840, bitrate=60000,
                                   multipass=True, audio_kbps=320, deliver_verificato=True, fps_confermati=25)
    assert r.p.render_impostazioni.get("MultiPassEncode") is True and out["multipass_impostato"] is True
    assert out["esito"] == "da_guardare"
    assert out["diverso_dal_richiesto"] == ["video: chiesto al massimo 60000 kb/s, uscito 119511 kb/s"]
    assert any("Entropy" in x for x in out["da_spuntare_a_mano_nel_deliver"])
    assert r.p.jobs == []


def test_confronta_atteso_tutto_giusto():
    assert operazioni.confronta_atteso({"larghezza": 2160, "altezza": 3840, "profilo": "High", "audio_kbps": 320,
                                        "bitrate_kbps": 60000},
                                       {"larghezza": 2160, "altezza": 3840, "profilo_video": "High",
                                        "bitrate_audio_kbps": 319.9, "bitrate_video_kbps": 60138}) == []


def test_avvio_cartella_media_giusta_non_segnalata(ambiente, tmp_path, monkeypatch):
    r, t = ambiente
    reel = tmp_path / "REEL 026"; (reel / "video").mkdir(parents=True)
    t.tracce["video"][0][0].mpi = FintoMPI("C7153.MP4", path=str(reel / "video") + "/")
    for item in t.tracce["video"][0][1:]:
        item.mpi = None
    base = r.p.GetSetting()
    monkeypatch.setattr(r.p, "GetSetting", lambda k=None: {**base, "projectMediaLocation": str(reel)}
                        if k is None else base.get(k))
    monkeypatch.setattr(avvio.config, "leggi", lambda: {"api_disponibili": True})
    out = avvio.avvio_reel("nico-pierri")
    assert not any("Cartella media" in x for x in out["problemi"])
    monkeypatch.setattr(r.p, "GetSetting", lambda k=None: {**base, "projectMediaLocation": "/Volumes/T/Piero Angela/REEL 002"}
                        if k is None else base.get(k))
    out = avvio.avvio_reel("nico-pierri")
    assert any("ereditata" in x for x in out["problemi"])


def _sequenza(cartella, n=6, modo="RGBA", salta=None):
    from PIL import Image
    cartella.mkdir(parents=True, exist_ok=True)
    for k in range(n):
        if k == salta:
            continue
        im = Image.new(modo, (64, 112), (0, 0, 0, 0) if modo == "RGBA" else (0, 0, 0))
        if modo == "RGBA":
            im.paste((246, 239, 226, 255), (10, 80, 54, 90))
        im.save(cartella / f"sub_{k:05d}.png")


def test_overlay_rifiuta_buchi_e_senza_alfa(tmp_path):
    from resolve_toolkit import overlay
    _sequenza(tmp_path / "a", salta=3)
    with pytest.raises(ErroreToolkit, match="mancanti"):
        overlay.analizza_sequenza(str(tmp_path / "a"))
    _sequenza(tmp_path / "b", modo="RGB")
    with pytest.raises(ErroreToolkit, match="alfa"):
        overlay.analizza_sequenza(str(tmp_path / "b"))
    _sequenza(tmp_path / "c")
    assert overlay.analizza_sequenza(str(tmp_path / "c"))["frame"] == 6


@pytest.mark.senza_video
def test_overlay_codifica_in_background_e_verifica(tmp_path, monkeypatch):
    import shutil, time as _t
    from resolve_toolkit import overlay
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg non disponibile")
    monkeypatch.setattr(overlay, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(overlay.audio, "_ffmpeg", lambda nome="ffmpeg": shutil.which(nome))
    progetti = tmp_path / "Progetti Video 2026"
    monkeypatch.setattr(overlay, "regole", lambda: {"cartella_progetti": str(progetti)})
    seq = progetti / "Nico" / "REEL 026" / "_claude" / "ov" / "sub"
    _sequenza(seq, n=10)
    out = overlay.codifica_overlay(str(seq), "Sottotitoli_V3", fps=25)
    assert out["esito"] == "in_corso" and out["uscita"] == str(progetti / "Nico" / "REEL 026" / "GRAFICHE" / "Sottotitoli_V3.mov")
    for _ in range(100):
        st = overlay.stato_overlay(out["job_id"])
        if st["esito"] != "in_corso":
            break
        _t.sleep(0.2)
    assert st["esito"] == "ok", st
    assert "a" in st["formato"]["pix_fmt"].replace("yuv", "") and st["formato"]["frame_video"] == 10
    with pytest.raises(ErroreToolkit, match="esiste già"):
        overlay.codifica_overlay(str(seq), "Sottotitoli_V3", fps=25)
    with pytest.raises(ErroreToolkit, match="dentro"):
        overlay.codifica_overlay(str(seq), "X", fps=25, cartella_uscita=str(tmp_path / "Desktop"))
