"""Avvio reel: i controlli che vanno fatti prima di toccare la timeline (protocollo §1)."""
from __future__ import annotations

import os

from . import config, lavoro
from .connessione import progetto, resolve
from .regole import regole

NOMI_NON_SALVATI = {"Untitled Project", "Progetto senza titolo"}


def _fps_sorgenti(t) -> dict:
    conteggio = {}
    for tipo in ("video",):
        for tr in range(1, (t.GetTrackCount(tipo) or 0) + 1):
            for item in t.GetItemListInTrack(tipo, tr) or []:
                mpi = item.GetMediaPoolItem()
                if mpi is None:
                    continue
                fps = mpi.GetClipProperty("FPS")
                if fps:
                    conteggio[str(fps)] = conteggio.get(str(fps), 0) + 1
    return conteggio


def _file_timeline(t) -> list[str]:
    out = []
    if t is None:
        return out
    for tr in range(1, (t.GetTrackCount("video") or 0) + 1):
        for item in t.GetItemListInTrack("video", tr) or []:
            mpi = item.GetMediaPoolItem()
            f = mpi.GetClipProperty("File Path") if mpi else ""
            if f:
                out.append(os.path.abspath(f))
    return out


def _file_media_pool(p) -> list[str]:
    out, pila = [], [p.GetMediaPool().GetRootFolder()]
    while pila:
        c = pila.pop()
        if c is None:
            continue
        for mpi in c.GetClipList() or []:
            try:
                f = mpi.GetClipProperty("File Path") or ""
            except Exception:  # noqa: BLE001
                f = ""
            if f and os.path.isabs(f):
                out.append(os.path.abspath(f))
        pila.extend(c.GetSubFolderList() or [])
    return out


def _uguali(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 0.01
    except (TypeError, ValueError):
        return False


FILE_FPS = "fps_confermati.json"


def fps_confermati() -> dict:
    return lavoro._json_leggi(os.path.join(lavoro.CARTELLA, FILE_FPS), {})


def fps_diverso_confermato(t) -> bool:
    """Diego ha accettato fps diversi per questa timeline o per tutto il progetto (0.2.18: anche per le
    timeline ancora da creare, es. timeline_alternative e monta_sequenza su un progetto nuovo)."""
    conf = fps_confermati()
    if t is not None and t.GetName() in conf:
        return True
    try:
        return f"progetto:{progetto().GetName()}" in conf
    except Exception:  # noqa: BLE001
        return False


def timeline_fps_ok(t) -> tuple[bool, list[str]]:
    """True se il girato video della timeline ha gli stessi fps della timeline, oppure se Diego ha confermato
    di lavorare così (avvio_reel con fps_diversi_confermati). Restituisce anche gli fps diversi."""
    diversi = [f for f in _fps_sorgenti(t) if not _uguali(f, t.GetSetting("timelineFrameRate"))]
    if not diversi:
        return True, []
    return fps_diverso_confermato(t), diversi


def _controlla_impostazioni(p, corrente) -> tuple[dict, list[str]]:
    """0.2.17 (6 dic 2026, REEL 021): impostazioni che hanno fatto perdere tempo o qualità. Solo avvisi da
    riportare a Diego: si cambiano solo col suo via."""
    att = regole().get("impostazioni_progetto", {})
    lette, avvisi = {}, []

    def leggi(k):
        try:
            v = p.GetSetting(k)
        except Exception:  # noqa: BLE001
            v = None
        lette[k] = v
        return v

    fps_tl = leggi("timelineFrameRate")
    if att.get("fps_standard") and fps_tl not in (None, "") and not _uguali(fps_tl, att["fps_standard"]):
        avvisi.append(f"Timeline del progetto a {fps_tl} fps: lo standard di export di Diego è "
                      f"{att['fps_standard']:g} fps. Resolve esporta solo agli fps della timeline: deciderlo ORA.")
    cache = leggi("perfRenderCacheMode")
    if att.get("render_cache") and cache not in (None, "") and str(cache).lower() != att["render_cache"]:
        avvisi.append(f"Cache di render '{cache}': con Fusion e Film Look Creator conviene '{att['render_cache']}'.")
    meter = leggi("limitAudioMeterLUFS")
    if att.get("lufs_meter") is not None and meter not in (None, "") and not _uguali(meter, att["lufs_meter"]):
        avvisi.append(f"Loudness meter tarato su {meter} LUFS: il target di Diego è {att['lufs_meter']:g}.")
    w, h = leggi("timelineResolutionWidth"), leggi("timelineResolutionHeight")
    rm = att.get("risoluzione_master")
    if rm and w and h and (int(float(w)), int(float(h))) != tuple(rm):
        avvisi.append(f"Timeline {w}x{h}, master {rm[0]}x{rm[1]}: il girato viene ricalcolato, ma comp Fusion e "
                      f"overlay fatti a {w}x{h} vengono ingranditi. Overlay in codice da preparare a {rm[0]}x{rm[1]}.")
    return lette, avvisi


def avvio_reel(cliente: str = "", fps_diversi_confermati: str = "") -> dict:
    """fps_diversi_confermati: parole di Diego che accettano di montare con girato e timeline a fps diversi.
    Senza, inserisci_clip e monta_sequenza si bloccano su quelle timeline (6 dic 2026, REEL 021)."""
    p = progetto()
    problemi, controlli = [], {}

    nome = p.GetName()
    if fps_diversi_confermati.strip():
        # 0.2.18 (6 dic 2026, Mister Holiday): progetto nuovo senza timeline, Diego ha scelto 30 fps con girato
        # a 25p; la conferma valeva solo per timeline già esistenti e timeline_alternative restava bloccato.
        conf = fps_confermati()
        conf[f"progetto:{nome}"] = {"parole_diego": fps_diversi_confermati.strip(),
                                    "fps_progetto": (p.GetSetting("timelineFrameRate") if hasattr(p, "GetSetting")
                                                     else None)}
        lavoro._json_scrivi(os.path.join(lavoro.CARTELLA, FILE_FPS), conf)
    controlli["progetto"] = nome
    if nome in NOMI_NON_SALVATI:
        problemi.append("Progetto mai salvato: nome e cartella li decide Diego prima di salvare.")

    impostazioni = p.GetSetting() or {}
    cartelle = {k: v for k, v in impostazioni.items() if "media" in k.lower() and ("location" in k.lower() or "path" in k.lower())}
    controlli["cartelle_media"] = cartelle or "NON CONFERMATO (chiave non trovata nelle impostazioni)"
    # 29 nov 2026 (REEL 026): l'avviso usciva sempre, anche con la cartella giusta. Ora solo se la cartella media
    # non contiene i file della timeline corrente (= ereditata da un altro progetto, come il 13 nov).
    piene = {k: v for k, v in cartelle.items() if str(v).strip()}
    if piene:
        file_tl = _file_timeline(p.GetCurrentTimeline())
        if not file_tl:
            # 0.2.19: con la timeline vuota (progetto appena aperto) l'avviso "non verificabile" usciva a OGNI
            # avvio (9 volte su 8 reel). Si verifica sui file del media pool.
            file_tl = _file_media_pool(p)
        for k, v in piene.items():
            base = os.path.abspath(str(v)).rstrip("/") + "/"
            if file_tl and not any(f.startswith(base) for f in file_tl):
                problemi.append(f"Cartella media '{v}' ({k}) non contiene i file della timeline: probabilmente "
                                "ereditata dall'ultimo progetto (13 nov). Decidila con Diego.")
            elif not file_tl:
                controlli["cartella_media_nota"] = f"'{v}': media pool vuoto, niente da confrontare (non è un problema)."

    timeline = []
    for i in range(1, p.GetTimelineCount() + 1):
        t = p.GetTimelineByIndex(i)
        fps_tl = t.GetSetting("timelineFrameRate")
        sorgenti = _fps_sorgenti(t)
        diversi = [f for f in sorgenti if not _uguali(f, fps_tl)]
        timeline.append({"nome": t.GetName(), "fps": fps_tl, "fps_sorgenti": sorgenti, "fps_diversi": diversi})
        if diversi:
            if fps_diversi_confermati.strip():
                conf = fps_confermati()
                conf[t.GetName()] = {"parole_diego": fps_diversi_confermati.strip(), "fps_timeline": fps_tl,
                                     "fps_girato": diversi}
                lavoro._json_scrivi(os.path.join(lavoro.CARTELLA, FILE_FPS), conf)
            if not fps_diverso_confermato(t):
                problemi.append(f"Timeline '{t.GetName()}' a {fps_tl} fps con girato a {diversi} fps: frame doppi o "
                                "frame persi e master agli fps sbagliati (13 nov, REEL 021). Chiedi a Diego: o timeline "
                                "nuova agli fps del girato, o avvio_reel con fps_diversi_confermati = sue parole. "
                                "Finché non decide, inserisci_clip e monta_sequenza sono bloccati qui.")
    controlli["timeline"] = timeline
    corrente = p.GetCurrentTimeline()
    controlli["timeline_corrente"] = corrente.GetName() if corrente else None
    controlli["pagina"] = resolve().GetCurrentPage()
    controlli["impostazioni"], avvisi = _controlla_impostazioni(p, corrente)

    sondato = config.leggi().get("api_disponibili")
    if not sondato:
        problemi.append("API non ancora sondata su questo Mac: esegui sondaggio_api.")

    passaggio = lavoro.leggi_passaggio(nome)
    return {
        "esito": "ok" if not problemi else "da_risolvere",
        "problemi": problemi,
        "avvisi_impostazioni": avvisi,
        "controlli": controlli,
        "skill_da_caricare": regole()["skill_avvio"],
        "dopo_aver_caricato_le_skill": "registra_skill_caricate(elenco delle skill caricate davvero)",
        "file_cliente": f"/areas/{cliente}.md" if cliente else "identificare il cliente dal progetto e leggere /areas/<cliente>.md",
        "da_fare_a_schermo": ["scope agganciati nella pagina Color sul PHL (mai flottanti)",
                              "partire dalla timeline già montata da Diego, non dal girato completo"],
        "passaggio_precedente": passaggio,
    }
