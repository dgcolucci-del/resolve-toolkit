"""0.2.17 (6 dic 2026, REEL 021 Prato Pescheria): errori del Toolkit nella sessione.
- stato_render rispondeva "bloccato" (stato {}) con il render di prova finito: una chiamata interrotta dal
  ponte aveva già tolto il job dalla coda;
- avvio_reel segnalava 25p su timeline a 30 ma si poteva montare lo stesso: master a 30 fps;
- cache di render spenta, meter a -23, overlay a 1080 con master 4K: nessun avviso;
- l'overlay riscritto con lo stesso nome restava vecchio in Resolve (cache);
- dopo la pulizia restavano nel media pool clip offline;
- elenca_file_creati mostrava 17 file, la pulizia ne ha tolti 83;
- il logo ricamato sulla felpa non era visto da mappa_zone;
- i click in background sulle pagine di Resolve non funzionavano;
- dopo la compattazione molte skill non erano più caricate."""
import json

import pytest
from PIL import Image

from resolve_toolkit import (avvio, calibrazione, connessione, effetti, grafiche, immagini, lavoro, operazioni,
                             regole)
from resolve_toolkit.connessione import ErroreToolkit
from resolve_toolkit.stato import fotografia
from finto_resolve import FintaTimeline, FintoItem, FintoMPI, FintoResolve


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrazione, "FILE", str(tmp_path / "cal.json"))
    monkeypatch.setattr(lavoro, "CARTELLA", str(tmp_path / "tk"))
    monkeypatch.setattr(effetti, "CARTELLA_COMP", str(tmp_path / "comp"))
    monkeypatch.setattr(immagini, "CARTELLA_TEMP", str(tmp_path / "temp"))
    monkeypatch.setattr(operazioni, "ATTESA_PAGINA_S", 0)
    monkeypatch.setattr(operazioni, "_file_jobs", lambda: str(tmp_path / "jobs.json"))
    monkeypatch.setattr(regole, "FILE_UTENTE", str(tmp_path / "nessuno.json"))
    r = FintoResolve()
    t = r.p._aggiungi(FintaTimeline("REEL021_SONORO_v1_MasterGrade_Pro", inizio=108000, fps="30"))
    reel = tmp_path / "Progetti Video 2026" / "Prato Pescheria" / "REEL 021"
    (reel / "video").mkdir(parents=True)
    (reel / "_claude").mkdir()
    mpi = FintoMPI("C7806.MP4", path=str(reel / "video") + "/", fps="25")
    r.p.radice.clip.append(mpi)
    t.tracce["video"][0] += [FintoItem("C7806.MP4", 108000, 108071, 16, mpi)]
    connessione.imposta_resolve(r)
    yield r, t, reel
    connessione.imposta_resolve(None)


# ---------------------------------------------------------------- stato_render

def test_stato_render_ripetuto_restituisce_il_risultato(ambiente, tmp_path):
    r, t, reel = ambiente
    out = operazioni.render_di_prova(0, 60)
    assert out["esito"] == "ok"
    job = json.load(open(tmp_path / "jobs.json"))
    jid = next(iter(job))
    # Il job non è più in coda (tolto dalla chiamata precedente): Resolve risponde {}
    r.p.stato_job = {}
    r.p.GetRenderJobStatus = lambda j: {}
    di_nuovo = operazioni.stato_render(jid)
    assert di_nuovo["esito"] == "ok" and di_nuovo["file"] == out["file"] and "nota_ripetuta" in di_nuovo


def test_stato_render_job_sparito_ma_file_finito(ambiente, tmp_path, monkeypatch):
    r, t, reel = ambiente
    monkeypatch.setattr(operazioni.time, "sleep", lambda s: None)
    out = operazioni.render_di_prova(0, 60)
    jid = next(iter(json.load(open(tmp_path / "jobs.json"))))
    d = json.load(open(tmp_path / "jobs.json"))
    d[jid].pop("risultato")  # come se la chiamata che lo aveva chiuso non avesse salvato niente
    json.dump(d, open(tmp_path / "jobs.json", "w"))
    r.p.GetRenderJobStatus = lambda j: {}
    di_nuovo = operazioni.stato_render(jid)
    assert di_nuovo["esito"] == "ok" and di_nuovo["file"] == out["file"]
    assert "letto dal file" in di_nuovo["stato"]["nota"]


# ---------------------------------------------------------------- avvio e fps

def test_avvio_blocca_fps_diversi_finche_diego_non_decide(ambiente):
    r, t, reel = ambiente
    out = avvio.avvio_reel("prato-pescheria")
    assert out["esito"] == "da_risolvere"
    assert any("REEL021_SONORO_v1_MasterGrade_Pro" in p and "25" in p for p in out["problemi"])
    with pytest.raises(ErroreToolkit, match="BLOCCATO"):
        operazioni.inserisci_clip(fotografia()["impronta"], "C7806.MP4", 0, 50, 1, 71)
    out = avvio.avvio_reel("prato-pescheria", fps_diversi_confermati="Diego: esporta a 30 fps")
    assert not any("REEL021" in p for p in out["problemi"])
    assert operazioni.inserisci_clip(fotografia()["impronta"], "C7806.MP4", 0, 50, 1, 71)["esito"] == "ok"


def test_avvio_avvisa_sulle_impostazioni_del_progetto(ambiente):
    r, t, reel = ambiente
    impost = {"timelineFrameRate": "30", "perfRenderCacheMode": "none", "limitAudioMeterLUFS": "-23",
              "timelineResolutionWidth": "1080", "timelineResolutionHeight": "1920"}
    r.p.GetSetting = lambda k=None: impost if k is None else impost.get(k)
    out = avvio.avvio_reel("prato-pescheria")
    testo = " ".join(out["avvisi_impostazioni"])
    assert "30 fps" in testo and "25" in testo
    assert "Cache di render 'none'" in testo and "-23" in testo and "2160x3840" in testo
    impost.update({"timelineFrameRate": "25", "perfRenderCacheMode": "smart", "limitAudioMeterLUFS": "-14",
                   "timelineResolutionWidth": "2160", "timelineResolutionHeight": "3840"})
    assert avvio.avvio_reel("prato-pescheria")["avvisi_impostazioni"] == []


# ---------------------------------------------------------------- media pool

def test_importa_asset_rifiuta_file_gia_nel_media_pool(ambiente, monkeypatch):
    r, t, reel = ambiente
    ov = reel / "_claude" / "REEL021_SOTTOTITOLI_C.mov"
    ov.write_bytes(b"x")
    monkeypatch.setattr(lavoro, "regole", lambda: {"archivio_asset": "/Volumes/Tokiro 01/SFX",
                                                   "cartella_progetti": str(reel.parents[1])})
    r.p.mp.ImportMedia = lambda percorsi: [FintoMPI(p.split("/")[-1], path=p.rsplit("/", 1)[0] + "/")
                                           for p in percorsi]
    r.p.radice.clip.append(FintoMPI("REEL021_SOTTOTITOLI_C.mov", path=str(reel / "_claude") + "/"))
    with pytest.raises(ErroreToolkit, match="nome nuovo"):
        lavoro.importa_asset([str(ov)])
    nuovo = reel / "_claude" / "REEL021_SOTTOTITOLI_C2.mov"
    nuovo.write_bytes(b"y")
    assert lavoro.importa_asset([str(nuovo)])["esito"] == "ok"


def test_pulizia_toglie_dal_media_pool_le_clip_dei_file_spostati(ambiente, monkeypatch):
    r, t, reel = ambiente
    monkeypatch.setattr(lavoro, "regole", lambda: {"cartella_progetti": str(reel.parents[1])})
    vecchio = reel / "_claude" / "REEL021_SOTTOTITOLI_C.mov"
    vecchio.write_bytes(b"x" * 10)
    usato = reel / "_claude" / "REEL021_SOTTOTITOLI_C2.mov"
    usato.write_bytes(b"y" * 10)
    m_vecchio = FintoMPI(vecchio.name, path=str(vecchio.parent) + "/")
    m_usato = FintoMPI(usato.name, path=str(usato.parent) + "/")
    r.p.radice.clip += [m_vecchio, m_usato]
    t.tracce["video"].append([FintoItem(usato.name, 108000, 109246, 0, m_usato)])
    tolte = []

    def cancella(items):
        tolte.extend(items)
        for i in items:
            r.p.radice.clip.remove(i)
        return True
    r.p.mp.DeleteClips = cancella
    anteprima = lavoro.elenca_file_creati()["in_claude_da_pulire"]
    assert anteprima["file"] == 1 and anteprima["esempi"] == [vecchio.name]
    out = lavoro.pulisci_progetto("Diego: elimina tutto ciò che non ci servirà più", definitivo=True)
    assert out["file"] == 1 and out["clip_tolte_dal_media_pool"] == [vecchio.name]
    assert tolte == [m_vecchio] and m_usato in r.p.radice.clip and usato.exists()


# ---------------------------------------------------------------- pagine, skill

def test_apri_pagina(ambiente):
    r, t, reel = ambiente
    assert operazioni.apri_pagina("Deliver") == {"esito": "ok", "prima": "color", "pagina": "deliver"}
    with pytest.raises(ErroreToolkit, match="sconosciuta"):
        operazioni.apri_pagina("audio")
    r.OpenPage = lambda p: True  # Resolve dice sì ma resta dov'è
    with pytest.raises(ErroreToolkit, match="Resolve è su"):
        operazioni.apri_pagina("color")


def test_skill_caricate_e_mancanti(ambiente):
    out = lavoro.registra_skill_caricate(["anthropic-skills:colorist-davinci-master", "protocollo-reel-diego"])
    assert out["esito"] == "incompleto" and "deny-king" in out["mancanti"]
    assert "colorist-davinci-master" not in out["mancanti"]
    tutte = regole.PREDEFINITE["skill_avvio"]
    assert lavoro.registra_skill_caricate(tutte)["mancanti"] == []
    assert lavoro.skill_mancanti() == []


# ---------------------------------------------------------------- loghi ricamati

def test_scritte_non_lette_contano_come_ostacolo():
    boxes = [{"tipo": "viso", "testo": "", "x": 300, "y": 300, "w": 400, "h": 400},
             {"tipo": "testo", "testo": "PESCHERIA", "x": 330, "y": 1003, "w": 418, "h": 56}]
    scritte = [{"tipo": "scritta", "testo": "", "x": 760, "y": 1290, "w": 150, "h": 60},   # logo PRATO
               {"tipo": "scritta", "testo": "", "x": 340, "y": 1005, "w": 400, "h": 50},   # già letto
               {"tipo": "scritta", "testo": "", "x": 10, "y": 10, "w": 8, "h": 5}]         # rumore
    tenuti = grafiche.box_affidabili(grafiche.unisci_scritte(boxes, scritte))
    scr = [b for b in tenuti if b["tipo"] == "scritta"]
    assert len(scr) == 1 and scr[0]["x"] == 760
    libere = grafiche.fasce_libere(tenuti)
    assert not any(s < 1320 < e for s, e in libere)  # la riga a 1355 sopra il logo non è più "libera"


def test_foglio_fascia(tmp_path):
    frame = []
    for k in range(7):
        p = tmp_path / f"{k}.png"
        Image.new("RGB", (540, 960), (0, 0, 200)).save(p)
        frame.append((k * 30, str(p)))
    out = grafiche.foglio_fascia(frame, 1080, 1920, 1200, 1500, str(tmp_path / "foglio.png"))
    im = Image.open(out)
    assert im.size[0] == 6 * 270 and im.size[1] == 2 * (int(300 * 270 / 1080) + 18)


def test_mappa_zone_usa_le_zone_di_testo_e_produce_il_foglio(ambiente, monkeypatch):
    r, t, reel = ambiente
    monkeypatch.setattr(grafiche.visione, "rileva", lambda p: {"motore": "Apple Vision", "box": [],
                                                               "testo_rilevato": True})
    # sul fotogramma esportato (36x64 nel finto) il logo sta a 2/3 dell'altezza, a destra
    monkeypatch.setattr(grafiche.visione, "scritte_nella_fascia",
                        lambda p, y0, y1: [{"tipo": "scritta", "testo": "", "x": 25, "y": 43, "w": 8, "h": 3}])
    out = grafiche.mappa_zone(campioni_per_clip=2)
    clip = out["clip"][0]
    assert any(b["tipo"] == "scritta" for b in clip["box"])
    assert "Apple Vision zone di testo" in out["motore"]
    assert out["foglio_fascia"] and Image.open(out["foglio_fascia"]).size[0] > 0


def test_conferma_fps_vale_per_le_timeline_nuove_del_progetto(ambiente):
    """0.2.18: progetto nuovo, Diego sceglie 30 fps prima che esista una timeline."""
    r, t, reel = ambiente
    r.p.timeline.clear(); r.p.corrente = None
    avvio.avvio_reel("mister-holiday", fps_diversi_confermati="Diego: 30 fps come il prompt")
    nuova = r.p.mp.CreateEmptyTimeline("DISNEY_RIPRESE")
    nuova.fps = "30"
    r.p.corrente = nuova
    out = operazioni.inserisci_clip(fotografia("DISNEY_RIPRESE")["impronta"], "C7806.MP4", 0, 50, 1, 0,
                                    nome_timeline="DISNEY_RIPRESE")
    assert out["esito"] == "ok"
