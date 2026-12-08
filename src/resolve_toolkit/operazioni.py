"""Comandi che modificano Resolve. Ognuno: lucchetto -> azione -> verifica -> confronto."""
from __future__ import annotations

import os
import re
import time

from . import audio, calibrazione
from .connessione import ErroreToolkit, progetto, resolve, trova_timeline
from .regole import regole
from .stato import confronta, fotografia, verifica_lucchetto

ATTESA_PAGINA_S = 2.0


# ---------------------------------------------------------------- utilità

def _clip_media_pool(nome: str, cartella: str | None = None):
    """Cerca una clip nel media pool per nome esatto. Se è ambigua si ferma."""
    radice = progetto().GetMediaPool().GetRootFolder()
    trovate = []

    def visita(folder, percorso):
        for c in folder.GetClipList() or []:
            if c.GetName() == nome:
                trovate.append((percorso, c))
        for sub in folder.GetSubFolderList() or []:
            visita(sub, f"{percorso}/{sub.GetName()}")

    visita(radice, radice.GetName())
    if not trovate and "." not in os.path.basename(nome):
        # 0.2.19 (6 dic 2026, Prato Feste): monta_sequenza con "C8099" bloccato perché la clip si chiama
        # "C8099.MP4". Senza estensione si accetta il nome con estensione, solo se il risultato è unico.
        def visita_stem(folder, percorso):
            for c in folder.GetClipList() or []:
                if os.path.splitext(c.GetName() or "")[0].lower() == nome.lower():
                    trovate.append((percorso, c))
            for sub in folder.GetSubFolderList() or []:
                visita_stem(sub, f"{percorso}/{sub.GetName()}")
        visita_stem(radice, radice.GetName())
    if cartella:
        trovate = [t for t in trovate if _cartella_corrisponde(t[0], cartella)]
    if not trovate:
        raise ErroreToolkit(f"Clip '{nome}' non trovata nel media pool" + (f" in '{cartella}'" if cartella else "") + ".")
    if len(trovate) > 1:
        raise ErroreToolkit(
            f"Ci sono {len(trovate)} clip '{nome}' in cartelle diverse: "
            + ", ".join(p for p, _ in trovate) + ". Indica la cartella (o chiedi a Diego)."
        )
    return trovate[0][1]


def _cartella_corrisponde(percorso: str, cartella: str) -> bool:
    """'Clip', 'Master/Clip' e 'master/clip' indicano lo stesso bin (6-7 dic 2026: 'Master/Clip' non trovato)."""
    a = [x.lower() for x in percorso.strip("/").split("/") if x]
    b = [x.lower() for x in cartella.strip("/").split("/") if x]
    if not b:
        return True
    if b and a and b[0] == a[0] and len(b) > 1:
        b = b[1:]
        a = a[1:]
    return a[-len(b):] == b if len(a) >= len(b) else False


def durata_clip_frame(mpi, fps_timeline: float = 0.0) -> int:
    """Durata della clip del media pool in frame (della clip; per l'audio, della timeline).
    0.2.19 (6-7 dic 2026, Prato Feste, Disneyland, REEL 028): per i WAV Resolve lascia vuota la proprietà
    "Frames" e sostituisci_clip si fermava con "Non leggo la durata": musica e SFX venivano cancellati e
    reinseriti a mano (ogni cancellazione = una timeline archiviata in più). Ora: Frames -> Duration
    (timecode) -> durata del file letta con ffprobe."""
    try:
        n = int(str(mpi.GetClipProperty("Frames") or "0").strip() or 0)
    except (ValueError, TypeError):
        n = 0
    if n:
        return n
    try:
        fps = float(str(mpi.GetClipProperty("FPS") or "0").strip() or 0)
    except (ValueError, TypeError):
        fps = 0.0
    if fps > 200:  # nei WAV "FPS" può riportare altro (es. la frequenza): si usa quello della timeline
        fps = 0.0
    if fps_timeline:  # audio: la durata in timeline si conta nei frame della timeline
        fps = float(fps_timeline)
    fps = fps or 25.0
    durata = str(mpi.GetClipProperty("Duration") or "").strip()
    m = re.match(r"^(\d+):(\d+):(\d+)[:;.](\d+)$", durata)
    if m:
        hh, mm, ss, ff = (int(x) for x in m.groups())
        n = round(((hh * 60 + mm) * 60 + ss) * fps) + ff
        if n:
            return n
    f = str(mpi.GetClipProperty("File Path") or "")
    if f and os.path.exists(f):
        try:
            sec = audio.durata_s(f)
        except Exception:  # noqa: BLE001
            sec = 0.0
        if sec:
            return int(round(sec * fps))
    return 0


ESTENSIONI_IMMAGINE = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".exr", ".dpx", ".psd", ".webp")


def _e_immagine_fissa(mpi, lunghezza: int) -> bool:
    """Clip del media pool che è un'immagine fissa (PNG della safe zone, logo, foto)."""
    try:
        tipo = str(mpi.GetClipProperty("Type") or "").lower()
    except Exception:  # noqa: BLE001
        tipo = ""
    if "still" in tipo:
        return True
    try:
        f = str(mpi.GetClipProperty("File Path") or "").lower()
    except Exception:  # noqa: BLE001
        f = ""
    return lunghezza <= 1 and f.endswith(ESTENSIONI_IMMAGINE)


def _chiave_durata_immagini(p) -> str | None:
    """Chiave delle impostazioni di progetto con la durata standard delle immagini fisse, se esiste
    (il nome cambia tra versioni di Resolve: si cerca, non si indovina)."""
    try:
        tutte = p.GetSetting() or {}
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(tutte, dict):
        return None
    for k in tutte:
        kl = str(k).lower()
        if "still" in kl and ("duration" in kl or "length" in kl):
            return k
    return None


def _imposta_durata_immagini(p, frame: int):
    """Prova a mettere la durata standard delle immagini = durata chiesta. Ritorna (chiave, valore vecchio) o None."""
    k = _chiave_durata_immagini(p)
    if not k or not hasattr(p, "SetSetting"):
        return None
    vecchio = p.GetSetting(k)
    try:
        if p.SetSetting(k, str(int(frame))):
            return (k, vecchio)
    except Exception:  # noqa: BLE001
        pass
    return None


def _ripristina_durata_immagini(p, prima) -> None:
    k, vecchio = prima
    try:
        p.SetSetting(k, vecchio)
    except Exception:  # noqa: BLE001
        pass


def frame_a_timecode(frame: int, fps: float) -> str:
    """Timecode non drop-frame. Per 29,97/59,94 drop-frame il risultato va verificato."""
    base = round(fps)
    f = frame % base
    s = frame // base
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{f:02d}"


def _apri_pagina_edit(forza: bool = False):
    """Il render e l'export dei frame falliscono se Resolve è in Color/Deliver (20 nov 2026):
    si passa sempre da Edit e si aspetta che la pagina sia davvero cambiata."""
    r = resolve()
    if forza or r.GetCurrentPage() != "edit":
        r.OpenPage("edit")
        for _ in range(10):
            time.sleep(ATTESA_PAGINA_S / 2)
            if r.GetCurrentPage() == "edit":
                break
        time.sleep(ATTESA_PAGINA_S / 2)


# ---------------------------------------------------------------- lettura

def elenca_timeline() -> list[dict]:
    p = progetto()
    out = []
    corrente = p.GetCurrentTimeline()
    for i in range(1, p.GetTimelineCount() + 1):
        t = p.GetTimelineByIndex(i)
        out.append({
            "nome": t.GetName(),
            "fps": t.GetSetting("timelineFrameRate"),
            "inizio": t.GetStartFrame(),
            "fine": t.GetEndFrame(),
            "corrente": corrente is not None and t.GetName() == corrente.GetName(),
        })
    return out


# ---------------------------------------------------------------- inserisci clip

def inserisci_clip(impronta: str, nome_clip: str, inizio_sorgente: int, fine_sorgente: int,
                   traccia: int, posizione: int, tipo: str = "video",
                   cartella: str | None = None, nome_timeline: str | None = None) -> dict:
    """posizione = frame RELATIVI dall'inizio della timeline (0 = primo frame).
    fine_sorgente = escluso (durata = fine - inizio). tipo: video | audio | entrambi."""
    if fine_sorgente <= inizio_sorgente:
        raise ErroreToolkit("fine_sorgente deve essere maggiore di inizio_sorgente.")
    if posizione < 0:
        raise ErroreToolkit("posizione è relativa all'inizio della timeline: non può essere negativa.")
    prima = verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    # AppendToTimeline scrive SEMPRE nella timeline corrente: con nome_timeline diverso dalla corrente la clip
    # finirebbe altrove. Si rende corrente la timeline giusta e si verifica (22 nov 2026).
    p_ = progetto()
    cor = p_.GetCurrentTimeline()
    if cor is None or cor.GetName() != t.GetName():
        p_.SetCurrentTimeline(t)
        cor = p_.GetCurrentTimeline()
        if cor is None or cor.GetName() != t.GetName():
            raise ErroreToolkit(f"Non riesco a rendere corrente '{t.GetName()}': niente inserito.")
    mp = p_.GetMediaPool()
    mpi = _clip_media_pool(nome_clip, cartella)
    try:
        lunghezza = int(str(mpi.GetClipProperty("Frames") or "0").strip() or 0)
    except (ValueError, TypeError):
        lunghezza = 0
    # 0.2.16 (6 dic 2026, Palazzo41 REEL 004): la safe zone PNG su V7 per tutta la timeline era bloccata con
    # "durata 150 invece di 1". Un'immagine fissa ha 1 frame di sorgente: la fine veniva tagliata a 1 e Resolve
    # la metteva comunque con la durata standard delle immagini (150 frame). Per le immagini fisse la durata
    # chiesta resta quella chiesta.
    fissa = _e_immagine_fissa(mpi, lunghezza)
    if lunghezza and fine_sorgente > lunghezza and not fissa:
        fine_sorgente = lunghezza  # 20 nov 2026: overlay da 1007 frame rifiutato con fine oltre la clip
    if fine_sorgente <= inizio_sorgente:
        raise ErroreToolkit(f"La clip dura {lunghezza} frame: inizio_sorgente {inizio_sorgente} è oltre la fine.")
    inizio_tl = t.GetStartFrame()
    atteso_inizio = inizio_tl + posizione
    attesa_durata = fine_sorgente - inizio_sorgente
    # 4 dic 2026 (Tessa Chiesa degli Angeli): timeline a 30 fps con girato a 25p. La durata in timeline è
    # quella sorgente riscalata; con fps diversi lo scarto di 1 frame è arrotondamento, MAI calibrazione.
    fps_diversi = False
    try:
        fps_tl = float(t.GetSetting("timelineFrameRate") or 0)
        fps_clip = float(str(mpi.GetClipProperty("FPS") or "0").strip() or 0)
    except (ValueError, TypeError):
        fps_tl = fps_clip = 0.0
    if fps_tl and fps_clip and abs(fps_tl - fps_clip) > 0.01:
        fps_diversi = True
        attesa_durata = round((fine_sorgente - inizio_sorgente) * fps_tl / fps_clip)
        # 0.2.17 (6 dic 2026, REEL 021): avvio_reel segnalava 25p su timeline a 30, ma si è montato lo stesso e
        # il master è uscito a 30 fps con un frame doppio ogni 5. Ora si blocca finché Diego non decide.
        from .avvio import fps_diverso_confermato
        if not fissa and tipo != "audio" and not fps_diverso_confermato(t):
            raise ErroreToolkit(f"BLOCCATO: '{nome_clip}' è a {fps_clip:g} fps e la timeline '{t.GetName()}' a "
                                f"{fps_tl:g}. Chiedi a Diego: timeline nuova agli fps del girato, oppure "
                                "avvio_reel(fps_diversi_confermati=<sue parole>). Niente inserito.")
    media_type = {"video": 1, "audio": 2}.get(tipo)
    # 4 dic 2026 (TruccaBimbi): overlay su V4 con solo 3 tracce video -> Resolve ha restituito un item vuoto e
    # il comando è morto con un TypeError. Le tracce mancanti si aggiungono vuote prima di inserire.
    tracce_aggiunte = []
    for tipo_tr in (["video", "audio"] if tipo == "entrambi" else [tipo]):
        while (t.GetTrackCount(tipo_tr) or 0) < traccia:
            aggiunta = t.AddTrack(tipo_tr) if tipo_tr == "video" else t.AddTrack(tipo_tr, "stereo")
            if not aggiunta:
                raise ErroreToolkit(f"Traccia {tipo_tr} {traccia} inesistente e non riesco ad aggiungerla. "
                                    "Niente inserito.")
            tracce_aggiunte.append(f"{tipo_tr} {t.GetTrackCount(tipo_tr)}")

    def prova(conv):
        info = {
            "mediaPoolItem": mpi,
            "startFrame": inizio_sorgente,
            "endFrame": fine_sorgente if conv["end_frame_escluso"] else fine_sorgente - 1,
            "trackIndex": traccia,
            "recordFrame": atteso_inizio if conv["record_frame_assoluto"] else posizione,
        }
        if media_type:
            info["mediaType"] = media_type
        return mp.AppendToTimeline([info]) or []

    conv = calibrazione.leggi()
    rifiuto_superato = None
    _apri_pagina_edit()
    durata_fissa_prima = _imposta_durata_immagini(p_, attesa_durata) if fissa else None
    try:
        nuovi = prova(conv)
    finally:
        if durata_fissa_prima is not None:
            _ripristina_durata_immagini(p_, durata_fissa_prima)
    if not nuovi:
        # 20 nov 2026: rifiuto con endFrame = lunghezza clip e recordFrame assoluto. Si provano le altre
        # convenzioni una alla volta; la posizione viene comunque verificata subito dopo.
        for alt in ({"end_frame_escluso": not conv["end_frame_escluso"]},
                    {"record_frame_assoluto": not conv["record_frame_assoluto"]},
                    {"end_frame_escluso": not conv["end_frame_escluso"],
                     "record_frame_assoluto": not conv["record_frame_assoluto"]}):
            nuovi = prova({**conv, **alt})
            if nuovi:
                conv = {**conv, **alt}
                rifiuto_superato = alt
                break
    if not nuovi:
        raise ErroreToolkit("Resolve ha rifiutato l'inserimento con tutte le convenzioni (nessuna clip creata). "
                            "Controlla che la traccia esista e non sia bloccata. Niente è cambiato.")

    def misura(items):
        it = items[0]
        return it.GetStart(), it.GetDuration()

    inizio_reale, durata_reale = misura(nuovi)
    if inizio_reale is None or durata_reale is None:
        validi = [x for x in nuovi if x and x.GetStart() is not None]
        if validi:
            t.DeleteClips(validi, False)
        raise ErroreToolkit("Resolve ha restituito una clip vuota (traccia bloccata o occupata?): niente "
                            "inserito. Controlla la traccia e riprova.")
    if fissa and inizio_reale == atteso_inizio and durata_reale != attesa_durata:
        # Immagine fissa nel posto giusto ma con la durata standard di Resolve: l'API non sa allungarla.
        # Si tiene (niente da annullare) e si dice esattamente come allungarla dalla pagina Edit.
        dopo = fotografia(nome_timeline)
        diff = confronta(prima, dopo)
        if diff["sparite"] or diff["spostate"]:
            t.DeleteClips(nuovi, False)
            raise ErroreToolkit(f"ATTENZIONE: l'inserimento ha toccato altre clip: {diff}. Annullato, avvisa Diego.")
        fps = float(t.GetSetting("timelineFrameRate") or 25)
        return {
            "esito": "da_allungare",
            "inizio": inizio_reale,
            "inizio_relativo": inizio_reale - inizio_tl,
            "durata": durata_reale,
            "durata_chiesta": attesa_durata,
            "id_clip": nuovi[0].GetUniqueId(),
            "tracce_aggiunte": tracce_aggiunte or None,
            "come_finire": (f"Pagina Edit: trascinare il bordo destro della clip su {tipo} {traccia} fino a "
                            f"{frame_a_timecode(inizio_reale + attesa_durata, fps)} (con lo snap si aggancia alla "
                            "fine delle altre clip), poi rileggere con stato_timeline: la durata deve essere "
                            f"{attesa_durata}. L'API di Resolve non cambia la durata di un'immagine fissa."),
            "impronta_nuova": dopo["impronta"],
        }
    correzioni = {}
    if inizio_reale != atteso_inizio and abs(inizio_reale - atteso_inizio) == inizio_tl:
        correzioni["record_frame_assoluto"] = not conv["record_frame_assoluto"]
    if fps_diversi and abs(durata_reale - attesa_durata) <= 1:
        attesa_durata = durata_reale  # arrotondamento del cambio di fps, non un errore di convenzione
    if durata_reale != attesa_durata and abs(durata_reale - attesa_durata) == 1 and not fissa:
        correzioni["end_frame_escluso"] = not conv["end_frame_escluso"]

    if (inizio_reale, durata_reale) != (atteso_inizio, attesa_durata):
        t.DeleteClips(nuovi, False)
        if not correzioni:
            raise ErroreToolkit(
                f"Clip finita nel posto sbagliato (inizio {inizio_reale} invece di {atteso_inizio}, "
                f"durata {durata_reale} invece di {attesa_durata}) e scarto non riconosciuto: "
                "inserimento annullato."
            )
        conv.update(correzioni)
        nuovi = prova(conv)
        if not nuovi:
            raise ErroreToolkit("Secondo tentativo rifiutato da Resolve. Inserimento annullato.")
        inizio_reale, durata_reale = misura(nuovi)
        if (inizio_reale, durata_reale) != (atteso_inizio, attesa_durata):
            t.DeleteClips(nuovi, False)
            raise ErroreToolkit(
                f"Anche dopo la correzione la clip non è giusta (inizio {inizio_reale}, durata {durata_reale}). "
                "Annullato, timeline come prima."
            )
        for k, v in correzioni.items():
            calibrazione.salva(k, v)
    elif rifiuto_superato:
        for k, v in rifiuto_superato.items():
            calibrazione.salva(k, v)
        correzioni = rifiuto_superato

    dopo = fotografia(nome_timeline)
    diff = confronta(prima, dopo)
    if diff["sparite"] or diff["spostate"]:
        raise ErroreToolkit(f"ATTENZIONE: l'inserimento ha toccato altre clip: {diff}. Fermati e avvisa Diego.")
    return {
        "esito": "ok",
        "inizio": inizio_reale,
        "inizio_relativo": inizio_reale - inizio_tl,
        "durata": durata_reale,
        "clip_create": len(nuovi),
        "calibrazione_corretta": correzioni or None,
        "confronto": diff,
        "tracce_aggiunte": tracce_aggiunte or None,
        "impronta_nuova": dopo["impronta"],
    }


def sostituisci_clip(impronta: str, id_clip: str, nome_clip_nuova: str, cartella: str | None = None,
                     nome_timeline: str | None = None) -> dict:
    """Sostituisce una clip (es. overlay sottotitoli v02 → v03) nella STESSA traccia e posizione.
    Durata: quella della clip nuova, ma mai oltre la vecchia se dopo c'è un'altra clip sulla traccia."""
    t = trova_timeline(nome_timeline)
    verifica_lucchetto(impronta, nome_timeline)
    trovata = None
    for tipo in ("video", "audio"):
        for tr in range(1, (t.GetTrackCount(tipo) or 0) + 1):
            items = t.GetItemListInTrack(tipo, tr) or []
            for k, it in enumerate(items):
                if it.GetUniqueId() == id_clip:
                    successiva = items[k + 1].GetStart() if k + 1 < len(items) else None
                    trovata = (tipo, tr, it, successiva)
    if not trovata:
        raise ErroreToolkit(f"Clip con id {id_clip} non trovata nella timeline.")
    tipo, tr, vecchia, successiva = trovata
    foto_prima = fotografia(nome_timeline)
    nome_vecchia, inizio = vecchia.GetName(), vecchia.GetStart()
    posizione = inizio - t.GetStartFrame()
    mpi = _clip_media_pool(nome_clip_nuova, cartella)
    try:
        fps_tl = float(t.GetSetting("timelineFrameRate") or 0)
    except (ValueError, TypeError):
        fps_tl = 0.0
    lunghezza = durata_clip_frame(mpi, fps_tl if tipo == "audio" else 0)
    if not lunghezza:
        raise ErroreToolkit(f"Non leggo la durata di '{nome_clip_nuova}' (né Frames, né Duration, né dal file).")
    if successiva is not None:
        lunghezza = min(lunghezza, successiva - inizio)
    # 23 nov 2026 (REEL 017): la clip nuova arrivava SENZA il nodo CST della vecchia (sottotitoli diventati
    # gialli) e senza trasformazioni. Si salvano le proprietà e, per il video, si copia la grade su una copia
    # d'appoggio in una traccia temporanea prima di togliere la vecchia.
    proprieta = _leggi_proprieta(vecchia) if tipo == "video" else {}
    appoggio, traccia_tmp, grade = None, None, {"copiata": False, "motivo": ""}
    if tipo == "video":
        appoggio, traccia_tmp, grade = _grade_su_appoggio(t, vecchia, mpi, inizio)
    if not t.DeleteClips([vecchia], False):
        _togli_appoggio(t, appoggio, traccia_tmp)
        raise ErroreToolkit("Resolve non ha tolto la clip vecchia: niente è cambiato.")
    dopo_delete = fotografia(nome_timeline)["impronta"]
    try:
        r = inserisci_clip(dopo_delete, nome_clip_nuova, 0, lunghezza, tr, posizione,
                           tipo="video" if tipo == "video" else "audio", cartella=cartella,
                           nome_timeline=nome_timeline)
    except ErroreToolkit as e:
        raise ErroreToolkit(f"Clip vecchia '{nome_vecchia}' TOLTA ma la nuova non è entrata: {e}. "
                            f"Rimettila con inserisci_clip in traccia {tr}, posizione {posizione}. Avvisa Diego.")
    nuova = next((it for it in t.GetItemListInTrack(tipo, tr) or []
                  if it.GetStart() == inizio and it.GetName() == nome_clip_nuova), None)
    rimesse = _scrivi_proprieta(nuova, proprieta) if nuova is not None and proprieta else []
    if appoggio is not None and nuova is not None and grade["copiata"]:
        try:
            grade["copiata"] = bool(appoggio.CopyGrades([nuova]))
        except Exception as e:  # noqa: BLE001
            grade.update({"copiata": False, "motivo": f"CopyGrades sulla nuova fallito: {e}"})
    _togli_appoggio(t, appoggio, traccia_tmp)
    # 29 nov 2026 (REEL 026): il confronto di inserisci_clip contava anche la copia d'appoggio (50 -> 51 clip).
    # Il confronto vero è tra la timeline di prima e quella finale, appoggio tolto.
    foto_dopo = fotografia(nome_timeline)
    r["confronto"] = confronta(foto_prima, foto_dopo)
    r["impronta_nuova"] = foto_dopo["impronta"]
    if r["confronto"]["clip_dopo"] != r["confronto"]["clip_prima"]:
        r["attenzione_conteggio"] = (f"Clip prima {r['confronto']['clip_prima']}, dopo {r['confronto']['clip_dopo']}: "
                                     "una sostituzione non deve cambiare il numero. Rileggi la timeline.")
    r.update({"sostituita": nome_vecchia, "con": nome_clip_nuova, "traccia": tr,
              "grade_copiata": grade["copiata"], "proprieta_rimesse": rimesse,
              "nota": "La clip vecchia resta nel media pool: si cancella solo col via di Diego."})
    if tipo == "video" and not grade["copiata"]:
        r["attenzione"] = ("Grade NON copiata (" + (grade["motivo"] or "motivo sconosciuto") + "): rimetti i nodi "
                           "della vecchia (es. CST) sulla nuova nella pagina Color, poi render di prova.")
    return r


PROPRIETA_DA_TENERE = ("Pan", "Tilt", "ZoomX", "ZoomY", "ZoomGang", "RotationAngle", "AnchorPointX",
                       "AnchorPointY", "Pitch", "Yaw", "FlipX", "FlipY", "CropLeft", "CropRight", "CropTop",
                       "CropBottom", "CropSoftness", "CropRetain", "Opacity", "CompositeMode")


def _leggi_proprieta(item) -> dict:
    out = {}
    for k in PROPRIETA_DA_TENERE:
        try:
            v = item.GetProperty(k)
        except Exception:  # noqa: BLE001
            v = None
        if v is not None:
            out[k] = v
    return out


def _scrivi_proprieta(item, proprieta: dict) -> list[str]:
    rimesse = []
    for k, v in proprieta.items():
        try:
            if item.SetProperty(k, v):
                rimesse.append(k)
        except Exception:  # noqa: BLE001
            pass
    return rimesse


def _grade_su_appoggio(t, vecchia, mpi, inizio):
    """Copia la grade della clip vecchia su un'istanza d'appoggio della clip nuova in una traccia temporanea."""
    if not hasattr(t, "AddTrack") or not hasattr(vecchia, "CopyGrades"):
        return None, None, {"copiata": False, "motivo": "API senza AddTrack/CopyGrades"}
    try:
        if not t.AddTrack("video"):
            return None, None, {"copiata": False, "motivo": "traccia temporanea rifiutata"}
        traccia_tmp = t.GetTrackCount("video")
        progetto().SetCurrentTimeline(t)  # AppendToTimeline scrive sempre nella corrente
        conv = calibrazione.leggi()
        info = {"mediaPoolItem": mpi, "startFrame": 0, "endFrame": 2, "trackIndex": traccia_tmp,
                "recordFrame": inizio if conv["record_frame_assoluto"] else inizio - t.GetStartFrame(),
                "mediaType": 1}
        items = progetto().GetMediaPool().AppendToTimeline([info]) or []
        appoggio = next((x for x in items if x is not None), None)
        if appoggio is None:
            return None, traccia_tmp, {"copiata": False, "motivo": "copia d'appoggio non inserita"}
        ok = bool(vecchia.CopyGrades([appoggio]))
        return appoggio, traccia_tmp, {"copiata": ok, "motivo": "" if ok else "CopyGrades ha risposto False"}
    except Exception as e:  # noqa: BLE001
        return None, None, {"copiata": False, "motivo": str(e)}


def _togli_appoggio(t, appoggio, traccia_tmp):
    try:
        if appoggio is not None:
            t.DeleteClips([appoggio], False)
        if traccia_tmp and hasattr(t, "DeleteTrack") and not (t.GetItemListInTrack("video", traccia_tmp) or []):
            t.DeleteTrack("video", traccia_tmp)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- backup

def backup_timeline(impronta: str, nome_timeline: str | None = None) -> dict:
    """Duplica la timeline come backup. Si continua a lavorare sull'ORIGINALE:
    sulle copie via API le comp Fusion non sono modificabili (16 nov 2026)."""
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    esistenti = {x["nome"] for x in elenca_timeline()}
    n = 1
    while f"BACKUP {n:02d} - {t.GetName()}" in esistenti:
        n += 1
    nome = f"BACKUP {n:02d} - {t.GetName()}"
    originale = t.GetName()
    copia = t.DuplicateTimeline(nome)
    if copia is None:
        raise ErroreToolkit("Duplicazione rifiutata da Resolve.")
    # DuplicateTimeline sposta la timeline corrente sulla copia senza dirlo (22 nov 2026, Esosomi: la traccia
    # nuova è finita nel BACKUP). Si torna sull'originale e si VERIFICA, altrimenti ci si ferma.
    p = progetto()
    for _ in range(3):
        p.SetCurrentTimeline(trova_timeline(originale))
        corrente = p.GetCurrentTimeline()
        if corrente is not None and corrente.GetName() == originale:
            break
        time.sleep(0.5)
    else:
        raise ErroreToolkit(f"Backup '{nome}' creato, ma Resolve è rimasto sulla copia: torna su '{originale}' "
                            "prima di qualsiasi modifica (set_current) e avvisa Diego.")
    return {"esito": "ok", "backup": nome, "timeline_di_lavoro": originale, "timeline_corrente_verificata": True}


# ---------------------------------------------------------------- Fusion

def salva_fusion(impronta: str, cartella_comp: str, traccia: int = 1,
                 nome_timeline: str | None = None) -> dict:
    """Le modifiche Fusion fatte via API non vengono renderizzate finché non si fa
    export + import della comp per ogni clip (16 nov 2026)."""
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    os.makedirs(cartella_comp, exist_ok=True)
    fatte, errori = [], []
    for i, item in enumerate(t.GetItemListInTrack("video", traccia) or [], start=1):
        n = item.GetFusionCompCount() or 0
        for c in range(1, n + 1):
            path = os.path.join(cartella_comp, f"V{traccia}_{i:03d}_{c}_{item.GetName()}.comp")
            if not item.ExportFusionComp(path, c):
                errori.append(f"export {item.GetName()} comp {c}")
                continue
            if not item.ImportFusionComp(path):
                errori.append(f"import {item.GetName()} comp {c}")
                continue
            fatte.append(f"{item.GetName()} comp {c}")
    return {
        "esito": "ok" if not errori else "errori",
        "comp_salvate": fatte,
        "errori": errori,
        "prossimo_passo": "render di prova breve (render_sicuro con mark_in/mark_out) e controllo dei frame",
    }


# ---------------------------------------------------------------- audio in timeline

def isolamento_voce(impronta: str, traccia: int, attivo: bool = True, quantita: int = 100,
                    nome_timeline: str | None = None) -> dict:
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    ok = t.SetVoiceIsolationState(traccia, {"isEnabled": attivo, "amount": quantita})
    letto = t.GetVoiceIsolationState(traccia) if hasattr(t, "GetVoiceIsolationState") else None
    if not ok:
        raise ErroreToolkit("Resolve ha rifiutato l'isolamento voce.")
    return {"esito": "ok", "traccia_audio": traccia, "stato_riletto": letto}


# ---------------------------------------------------------------- fotogrammi ai tagli

def fotogrammi_ai_tagli(cartella_uscita: str, traccia: int = 1, nome_timeline: str | None = None) -> dict:
    """Esporta l'ultimo frame prima e il primo dopo ogni taglio (regola 16 nov 2026)."""
    _apri_pagina_edit()
    t = trova_timeline(nome_timeline)
    p = progetto()
    p.SetCurrentTimeline(t)
    fps = float(t.GetSetting("timelineFrameRate"))
    os.makedirs(cartella_uscita, exist_ok=True)
    items = t.GetItemListInTrack("video", traccia) or []
    file = []
    for a, b in zip(items, items[1:]):
        for etichetta, frame in (("prima", a.GetEnd() - 1), ("dopo", b.GetStart())):
            tc = frame_a_timecode(frame, fps)
            if not t.SetCurrentTimecode(tc):
                raise ErroreToolkit(f"Non riesco a portare la testina a {tc}.")
            path = os.path.join(cartella_uscita, f"taglio_{len(file)//2 + 1:02d}_{etichetta}_{frame}.png")
            if not p.ExportCurrentFrameAsStill(path):
                raise ErroreToolkit(f"Export del frame {tc} fallito.")
            file.append(path)
    return {"esito": "ok", "tagli": len(items) - 1 if items else 0, "file": file,
            "da_fare": "guardare TUTTE le immagini prima di dire che i tagli sono a posto"}


# ---------------------------------------------------------------- render

ATTESA_IN_CHIAMATA_S = 55  # il ponte col Mac chiude a 80 s: oltre si torna "in_corso" e si usa stato_render


def render_sicuro(cartella: str, nome_file: str, conferma_diego: str, preset: str = "",
                  bitrate: int = 100000, mark_in: int | None = None, mark_out: int | None = None,
                  solo_audio: bool = False, formato: str = "", codec: str = "",
                  larghezza: int = 0, altezza: int = 0, nome_timeline: str | None = None,
                  profilo: str = "", tag_colore: str = "", tag_gamma: str = "",
                  multipass: bool = False, audio_kbps: int = 0, deliver_verificato: bool = False,
                  fps_confermati: float = 0) -> dict:
    """Export solo su richiesta esplicita di Diego: conferma_diego = le sue parole.
    cartella vuota = RADICE DEL REEL (es. .../REEL 017): il master va sempre lì, anche se un prompt dice Desktop
    (23 nov 2026). formato/codec (mp4 + H264 o H265), profilo (es. Main10 per H.265 10 bit),
    tag_colore/tag_gamma (vuoti = Rec.709 / Rec.709, file bt709 come vuole Diego), larghezza/altezza (2160x3840 per il 4K verticale).
    preset vuoto = non si carica nessun preset (un preset rimette a posto spunte che l'API non sa toccare).
    Se il render dura più di ~55 s risponde "in_corso": poi stato_render(job_id)."""
    if not conferma_diego or not conferma_diego.strip():
        raise ErroreToolkit("Export solo su richiesta esplicita di Diego: riporta le sue parole in conferma_diego.")
    # 0.2.19 (7-8 dic 2026, REEL 028 e TruccaBimbi): render_sicuro pretendeva il controllo a vista del Deliver
    # (deliver_verificato) e senza controllo dello schermo l'export restava bloccato: i due master sono usciti
    # fuori dal Toolkit. Ora le impostazioni si scrivono via API e il FILE si controlla da solo a fine render
    # (controllo_consegna con lo standard di Diego). Le spunte che l'API non legge restano in un avviso.
    avvisi = []
    if not solo_audio:
        fps_tl = None
        try:
            fps_tl = float(trova_timeline(nome_timeline).GetSetting("timelineFrameRate"))
        except Exception:  # noqa: BLE001
            pass
        if not fps_confermati:
            fps_confermati = fps_tl or 0  # preferenza di Diego: fps del master = fps della timeline
        if fps_tl and abs(float(fps_confermati) - fps_tl) > 0.01:
            raise ErroreToolkit(f"Diego vuole {fps_confermati} fps ma la timeline è a {fps_tl}: il render via API "
                                "esce agli fps della timeline. Diglielo prima di esportare.")
        std = regole().get("master", {})
        if not preset and not (formato or codec):
            formato, codec = std.get("formato", "mp4"), std.get("codec", "H264")
            profilo = profilo or std.get("profilo", "")
            if not (larghezza and altezza):
                larghezza, altezza = std.get("larghezza", 2160), std.get("altezza", 3840)
            audio_kbps = audio_kbps or std.get("audio_kbps", 0)
            if bitrate == 100000:
                bitrate = std.get("bitrate_kbps", 120000)
        if (formato or "mp4").lower() in ("mp4", "mov"):
            tag_colore = tag_colore or "Rec.709"
            tag_gamma = tag_gamma or "Rec.709"
        try:
            t_ = trova_timeline(nome_timeline)
            w_tl = int(float(t_.GetSetting("timelineResolutionWidth") or 0))
            h_tl = int(float(t_.GetSetting("timelineResolutionHeight") or 0))
        except Exception:  # noqa: BLE001
            w_tl = h_tl = 0
        _ = (w_tl, h_tl)  # Force sizing/debayer: scritte e rilette via preset in _render (deliver.py)
    radice = cartella_reel(nome_timeline)
    if not cartella:
        if not radice:
            raise ErroreToolkit("Non ricavo la cartella del reel dai file della timeline: indicala in 'cartella'.")
        cartella = radice
    elif radice and not os.path.abspath(cartella).startswith(os.path.dirname(radice)):
        avvisi.append(f"La cartella {cartella} è fuori dal progetto: il master di regola va in {radice}.")
    r = _render(cartella, nome_file, preset, bitrate, mark_in, mark_out, solo_audio, nome_timeline,
                formato=formato, codec=codec, larghezza=larghezza, altezza=altezza,
                profilo=profilo, tag_colore=tag_colore, tag_gamma=tag_gamma,
                multipass=multipass, audio_kbps=audio_kbps,
                controllo={"larghezza": larghezza or 0, "altezza": altezza or 0,
                           "fps": float(fps_confermati or 0), "codec_video": codec or "",
                           "audio_kbps": audio_kbps or 0} if not solo_audio else None)
    manuali = []
    if not solo_audio:
        manuali = ["Key Frames ogni N frame (se richiesto)", "Entropy Mode (CABAC per H.264 High, se richiesto)"]
        if multipass and not r.get("multipass_impostato"):
            manuali.append("Multi-pass encode (l'API l'ha rifiutato)")
        r["deliver_verificato_via_preset"] = r.get("spunte_deliver")
    r["da_spuntare_a_mano_nel_deliver"] = manuali  # avvisi, NON bloccano
    if avvisi:
        r["avvisi"] = avvisi
    return r


CARTELLA_PROVE = os.path.expanduser("~/Library/Application Support/ResolveToolkit/temp/render_prova")


CARTELLE_MEDIA = {"video", "girato", "raw", "clip", "b-roll", "broll", "audio", "footage"}
# 0.2.12 (2 dic 2026, REEL 020 Prato Pescheria): la timeline finale usava SHOT/REEL020_PINGPONG_SHOT_v2.mov,
# "shot" non era tra le cartelle media e il master è finito in REEL 020/SHOT invece che in REEL 020.
CARTELLE_LAVORO = CARTELLE_MEDIA | {"shot", "shots", "grafiche", "export", "render", "sfx", "musica", "_claude"}
_RE_REEL = re.compile(r"^reel[\s_-]*\d", re.IGNORECASE)


def radice_reel_da_file(percorso: str) -> str:
    """Cartella del reel che contiene il file: la prima cartella antenata che si chiama "REEL ..." (max 4 livelli);
    altrimenti la cartella del file, risalendo di uno se è una cartella di lavoro (video, SHOT, GRAFICHE, ...)."""
    cartella = os.path.dirname(os.path.abspath(percorso))
    # 0.2.19 (7 dic 2026, Disneyland): l'audio del montato in _claude/trascrizioni/ ha prodotto
    # _claude/trascrizioni/_claude/trascrizioni/. Un file dentro _claude appartiene al reel che contiene _claude.
    parti = cartella.split(os.sep)
    if "_claude" in parti:
        return os.sep.join(parti[:parti.index("_claude")]) or os.sep
    c = cartella
    for _ in range(4):
        if _RE_REEL.match(os.path.basename(c)):
            return c
        su = os.path.dirname(c)
        if su == c:
            break
        c = su
    while os.path.basename(cartella).lower() in CARTELLE_LAVORO:
        cartella = os.path.dirname(cartella)
    return cartella


def cartella_claude_progetto(nome_timeline: str | None = None) -> str:
    """<cartella del reel>/_claude, ricavata dal primo file video della timeline
    (es. .../05. ESOSOMI/video/C5493.MP4 -> .../05. ESOSOMI/_claude,
    .../REEL 020/SHOT/REEL020_PINGPONG_SHOT_v2.mov -> .../REEL 020/_claude). Vuota se non si ricava."""
    t = trova_timeline(nome_timeline)
    for tr in range(1, (t.GetTrackCount("video") or 0) + 1):
        for it in t.GetItemListInTrack("video", tr) or []:
            mpi = it.GetMediaPoolItem()
            f = mpi.GetClipProperty("File Path") if mpi else ""
            if f and os.path.isabs(f):
                return os.path.join(radice_reel_da_file(f), "_claude")
    return ""


def cartella_reel(nome_timeline: str | None = None) -> str:
    """Radice del reel (la cartella che contiene video/ e _claude/): lì va il master finale."""
    c = cartella_claude_progetto(nome_timeline)
    return os.path.dirname(c) if c else ""


QUALITA_PROVA = {
    # 0.2.19 (4-7 dic 2026): 143 prove in 4 giorni, 60 dell'intero montato a 1080x1920 e 40 Mbit/s: 9,85 GB e
    # 96 min di solo render. Per guardare tagli, grafiche e audio basta la prova leggera (circa 10 volte più
    # piccola); la piena serve solo per giudicare color e nitidezza.
    "leggera": {"larghezza": 540, "altezza": 960, "bitrate": 4000},
    "piena": {"larghezza": 1080, "altezza": 1920, "bitrate": 20000},
}


def render_di_prova(mark_in: int, mark_out: int, solo_audio: bool = False, nome_timeline: str | None = None,
                    cartella: str = "", qualita: str = "leggera", provino: bool = True,
                    fotogrammi_provino: int = 12) -> dict:
    """Render di CONTROLLO (non una consegna) in <reel>/_claude/prove.
    qualita: "leggera" (540x960, 4 Mbit/s: tagli, grafiche, audio) o "piena" (1080x1920: color, nitidezza).
    provino=True: a fine render un foglio unico con fotogrammi_provino fotogrammi (provino.jpg) + i loro numeri.
    0.2.19: niente più preset "H.264 Master" (sul Mac di Diego non c'è: 4 prove bloccate il 5-6 dic)."""
    if mark_out <= mark_in:
        raise ErroreToolkit("mark_out deve essere dopo mark_in.")
    if qualita not in QUALITA_PROVA:
        raise ErroreToolkit(f"qualita '{qualita}' sconosciuta: {sorted(QUALITA_PROVA)}.")
    base = cartella or cartella_claude_progetto(nome_timeline) or CARTELLA_PROVE
    cartella = base if cartella else os.path.join(base, "prove")
    os.makedirs(cartella, exist_ok=True)
    nome = f"prova_{time.strftime('%Y%m%d-%H%M%S')}"
    if solo_audio:
        # 23 nov 2026: spegnere "Export Video" lo lascia spento nel Deliver e il render video successivo esce senza
        # immagine (l'API non riesce a rimetterlo). Anche il "solo audio" è un render video leggero (540x960)
        # con audio PCM: la spunta non viene mai toccata e l'audio si misura uguale.
        r = _render(cartella, nome, "", 3000, mark_in, mark_out, False, nome_timeline,
                    formato="mov", codec="H264", larghezza=540, altezza=960, audio_pcm=True)
        r["nota"] = "solo audio: video leggero 540x960 + audio PCM, da misurare con misura_loudness"
    else:
        q = QUALITA_PROVA[qualita]
        r = _render(cartella, nome, "", q["bitrate"], mark_in, mark_out, False, nome_timeline,
                    formato="mp4", codec="H264", larghezza=q["larghezza"], altezza=q["altezza"],
                    provino=fotogrammi_provino if provino else 0)
        r["qualita"] = qualita
    if r.get("file"):
        from .lavoro import registra_file
        registra_file(r["file"], "render di prova")
    return r


def fai_provino(file: str, n: int = 12) -> dict:
    """Foglio unico con n fotogrammi del render (4 per riga, tempo scritto sotto) + i numeri di ognuno.
    0.2.19: i fotogrammi delle prove venivano estratti a mano con ffmpeg a ogni giro."""
    import subprocess
    sec = audio.durata_s(file)
    if not sec:
        raise ErroreToolkit(f"Durata di {file} non leggibile.")
    n = max(1, min(int(n), 40))
    tempi = [round(sec * (k + 0.5) / n, 3) for k in range(n)]
    uscita = os.path.splitext(file)[0] + "_provino.jpg"
    righe = (n + 3) // 4
    filtro = (f"fps={n}/{sec:.3f},scale=270:-2,drawtext=text='%{{pts\\:hms}}':x=6:y=h-24:fontsize=18:"
              f"fontcolor=white:box=1:boxcolor=black@0.6,tile=4x{righe}:padding=6:color=black")
    r = subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-i", file, "-vf", filtro, "-frames:v", "1",
                        "-q:v", "3", uscita], capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not os.path.exists(uscita):
        filtro = f"fps={n}/{sec:.3f},scale=270:-2,tile=4x{righe}:padding=6:color=black"
        subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-i", file, "-vf", filtro, "-frames:v", "1",
                        "-q:v", "3", uscita], check=True, timeout=120)
    from .lavoro import registra_file
    registra_file(uscita, "provino del render di prova")
    try:
        v = audio.verifica_render_prova(file, tempi_s=tempi)
        numeri = {"problemi": v.get("problemi", []), "numeri_frame": v.get("numeri_frame", [])}
    except Exception as e:  # noqa: BLE001
        numeri = {"errore_misure": str(e)}
    return {"provino": uscita, "tempi_s": tempi, **numeri,
            "da_fare": "guardare il provino (Read) prima di dire che il montaggio è a posto"}


def _avvia(p):
    job = p.AddRenderJob()
    return job, bool(job) and p.StartRendering([job])


def _render(cartella, nome_file, preset, bitrate, mark_in, mark_out, solo_audio, nome_timeline,
            formato="", codec="", larghezza=0, altezza=0, profilo="", tag_colore="", tag_gamma="",
            audio_pcm=False, multipass=False, audio_kbps=0, provino=0, controllo=None):
    p = progetto()
    t = trova_timeline(nome_timeline)
    # 0.2.16 (6 dic 2026, Palazzo41 REEL 004): dopo il render Resolve restava sulla pagina Deliver e i click
    # successivi pensati per la pagina Color sono finiti nelle impostazioni di render. Si ricorda la pagina di
    # partenza e a render finito si torna lì (stato_render).
    try:
        pagina_prima = resolve().GetCurrentPage()
    except Exception:  # noqa: BLE001
        pagina_prima = None
    p.SetCurrentTimeline(t)
    _apri_pagina_edit(forza=True)
    p.DeleteAllRenderJobs()
    if preset and not p.LoadRenderPreset(preset):
        raise ErroreToolkit(f"Preset '{preset}' non trovato.")
    cartella_render = cartella
    if solo_audio:
        # Consegna solo audio: render video leggero in una cartella temporanea, poi l'audio si estrae in WAV
        # nella cartella giusta. "Export Video" non si spegne mai (23 nov 2026).
        cartella_render = os.path.join(CARTELLA_PROVE, "audio")
        os.makedirs(cartella_render, exist_ok=True)
        formato, codec, larghezza, altezza, bitrate, audio_pcm = "mov", "H264", 540, 960, 3000, True
    if formato or codec:
        if not p.SetCurrentRenderFormatAndCodec(formato or "mp4", codec or "H264"):
            raise ErroreToolkit(f"Formato/codec rifiutati: {formato or 'mp4'} / {codec or 'H264'}.")
    # Sempre esplicito: il Deliver ricorda "Export Video" spento da un vecchio render audio (20 nov 2026)
    impostazioni = {"TargetDir": cartella_render, "CustomName": nome_file, "SelectAllFrames": True,
                    "ExportVideo": True, "ExportAudio": True,
                    "VideoQuality": int(bitrate)}  # "Best" viene rifiutato (15 nov 2026)
    if audio_pcm:
        impostazioni["AudioCodec"] = "lpcm"
    elif (formato or "").lower() == "mp4":
        impostazioni.update({"AudioCodec": "aac", "AudioSampleRate": 48000})
    if profilo:
        impostazioni["EncodingProfile"] = profilo
    if tag_colore:
        impostazioni["ColorSpaceTag"] = tag_colore
    if tag_gamma:
        impostazioni["GammaTag"] = tag_gamma
    if larghezza and altezza:
        impostazioni.update({"FormatWidth": int(larghezza), "FormatHeight": int(altezza)})
    if mark_in is not None and mark_out is not None:
        inizio = t.GetStartFrame()
        impostazioni.update({"SelectAllFrames": False, "MarkIn": inizio + mark_in, "MarkOut": inizio + mark_out})
    if not p.SetRenderSettings(impostazioni):
        raise ErroreToolkit(f"Impostazioni di render rifiutate: {impostazioni}")
    # 29 nov 2026 (REEL 026): Multi-pass messo a mano prendendo lo schermo di Diego. Chiave separata: se la
    # versione di Resolve non la conosce, il render parte lo stesso e la spunta finisce tra i controlli manuali.
    multipass_ok = bool(multipass) and bool(p.SetRenderSettings({"MultiPassEncode": True}))
    spunte = None
    if controllo:
        # 0.2.19: Force sizing / Force debayer / bitrate audio scritti con un preset importato e RILETTI dal
        # preset esportato (deliver.py). Se la lettura non conferma, il master non parte.
        from . import deliver

        def riapplica():
            if formato or codec:
                p.SetCurrentRenderFormatAndCodec(formato or "mp4", codec or "H264")
            if not p.SetRenderSettings(impostazioni):
                raise ErroreToolkit(f"Impostazioni di render rifiutate dopo il preset: {impostazioni}")
            if multipass:
                p.SetRenderSettings({"MultiPassEncode": True})
        spunte = deliver.assicura_spunte_master(p, riapplica, audio_kbps)

    t_avvio = time.time()
    job, partito = _avvia(p)
    tentativi = 1
    if not partito:
        # 20 nov 2026: dopo la pagina Color il primo StartRendering fallisce; Edit di nuovo + job nuovo
        p.DeleteAllRenderJobs()
        _apri_pagina_edit(forza=True)
        time.sleep(1.5)
        job, partito = _avvia(p)
        tentativi = 2
    if not partito:
        raise ErroreToolkit("Il render non parte nemmeno con un job nuovo. Non premere Render nella coda: avvisa Diego.")

    lavoro_info = {"job_id": job, "cartella": cartella_render, "nome_file": nome_file, "solo_audio": solo_audio,
                   "avviato": t_avvio,
                   "pagina_prima": pagina_prima,
                   "estrai_audio_in": cartella if solo_audio else None,
                   "provino": int(provino or 0), "controllo": controllo, "spunte_deliver": spunte,
                   "atteso": {"larghezza": larghezza or None, "altezza": altezza or None,
                              "profilo": profilo or None, "audio_kbps": audio_kbps or None,
                              "transfer": "bt709" if (tag_gamma or "").replace(" ", "").lower() in
                                          ("rec.709", "rec709") else None,
                              "bitrate_kbps": int(bitrate) if (formato or codec) and not solo_audio else None}}
    _salva_job(lavoro_info)
    t0 = time.time()
    while p.IsRenderingInProgress():
        if time.time() - t0 > ATTESA_IN_CHIAMATA_S:
            st = p.GetRenderJobStatus(job) or {}
            return {"esito": "in_corso", "job_id": job, "tentativi": tentativi, "multipass_impostato": multipass_ok,
                    "spunte_deliver": spunte,
                    "percentuale": st.get("CompletionPercentage"),
                    "mancano_s": round((st.get("EstimatedTimeRemainingInMs") or 0) / 1000),
                    "prossimo_passo": "stato_render(job_id) tra qualche minuto; non avviare un altro render"}
        time.sleep(2)
    out = stato_render(job, tentativi)
    out["multipass_impostato"] = multipass_ok
    if spunte:
        out["spunte_deliver"] = spunte
    return out


def _file_jobs():
    return os.path.expanduser("~/Library/Application Support/ResolveToolkit/render_jobs.json")


def _salva_job(info):
    import json
    try:
        with open(_file_jobs()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d[info["job_id"]] = info
    os.makedirs(os.path.dirname(_file_jobs()), exist_ok=True)
    with open(_file_jobs(), "w") as f:
        json.dump(d, f)


def confronta_atteso(atteso: dict, fmt: dict) -> list[str]:
    """Il file uscito rispetta ciò che si è chiesto? Solo le voci note da entrambe le parti."""
    diffs = []
    coppie = [("larghezza", "larghezza"), ("altezza", "altezza")]
    for a, f in coppie:
        if atteso.get(a) and fmt.get(f) and int(atteso[a]) != int(fmt[f]):
            diffs.append(f"{a}: chiesto {atteso[a]}, uscito {fmt[f]}")
    if atteso.get("profilo") and fmt.get("profilo_video") and \
            atteso["profilo"].lower().replace(" ", "") not in str(fmt["profilo_video"]).lower().replace(" ", ""):
        diffs.append(f"profilo: chiesto {atteso['profilo']}, uscito {fmt['profilo_video']}")
    if atteso.get("audio_kbps") and fmt.get("bitrate_audio_kbps") and \
            abs(fmt["bitrate_audio_kbps"] - atteso["audio_kbps"]) > 0.1 * atteso["audio_kbps"]:
        diffs.append(f"audio: chiesto {atteso['audio_kbps']} kb/s, uscito {fmt['bitrate_audio_kbps']} kb/s")
    if atteso.get("transfer") and fmt.get("codec_video") and "colore_transfer" in fmt \
            and fmt.get("colore_transfer") != atteso["transfer"]:
        diffs.append(f"tag transfer: chiesto {atteso['transfer']}, uscito {fmt.get('colore_transfer')} "
                     "(il GammaTag scelto non scrive bt709: rifare con un altro valore)")
    if atteso.get("bitrate_kbps") and fmt.get("bitrate_video_kbps") and \
            fmt["bitrate_video_kbps"] > 1.25 * atteso["bitrate_kbps"]:
        diffs.append(f"video: chiesto al massimo {atteso['bitrate_kbps']} kb/s, uscito {fmt['bitrate_video_kbps']} kb/s")
    return diffs


def _togli_dalla_coda(p, job_id) -> bool:
    """29 nov 2026 (REEL 026): il job completato restava nella coda del Deliver; un "Render All" premuto dopo
    rifaceva l'export sopra il master (il 4K è passato da 409 a 811 MB senza un nostro render). A render finito
    e verificato il job si toglie dalla coda; se il render fallisce resta per la diagnosi."""
    try:
        return bool(p.DeleteRenderJob(job_id))
    except Exception:  # noqa: BLE001
        return False


def _torna_alla_pagina(pagina: str | None) -> str | None:
    """A render finito riporta Resolve sulla pagina da cui era partito; ritorna la pagina attuale (da dire a Claude:
    prima di cliccare si controlla comunque lo schermo)."""
    r = resolve()
    try:
        if pagina and r.GetCurrentPage() != pagina:
            r.OpenPage(pagina)
            for _ in range(10):
                if r.GetCurrentPage() == pagina:
                    break
                time.sleep(ATTESA_PAGINA_S / 2)
        return r.GetCurrentPage()
    except Exception:  # noqa: BLE001
        return None


def stato_render(job_id: str, tentativi: int | None = None) -> dict:
    """Stato di un render avviato da render_sicuro/render_di_prova; a fine render trova il file."""
    import json
    p = progetto()
    try:
        with open(_file_jobs()) as f:
            info = json.load(f).get(job_id)
    except (OSError, ValueError):
        info = None
    if not info:
        raise ErroreToolkit(f"Job {job_id} non avviato dal toolkit.")
    # 0.2.17 (6 dic 2026, REEL 021): una chiamata a stato_render interrotta dal ponte era arrivata in fondo
    # (file trovato, job tolto dalla coda); la chiamata dopo trovava lo stato {} e rispondeva "bloccato" con il
    # file finito lì. Il risultato si salva nel registro dei job e si restituisce di nuovo.
    if info.get("risultato"):
        return {**info["risultato"], "nota_ripetuta": "risultato già registrato: render concluso prima"}
    st = p.GetRenderJobStatus(job_id) or {}
    if st.get("JobStatus") in ("Rendering", "Ready") or p.IsRenderingInProgress():
        return {"esito": "in_corso", "job_id": job_id, "percentuale": st.get("CompletionPercentage"),
                "mancano_s": round((st.get("EstimatedTimeRemainingInMs") or 0) / 1000)}
    pagina = _torna_alla_pagina(info.get("pagina_prima"))
    cartella, nome_file = info["cartella"], info["nome_file"]
    candidati = [f for f in os.listdir(cartella) if f.startswith(nome_file)] if os.path.isdir(cartella) else []
    if not st and candidati and _file_render_finito(os.path.join(cartella, candidati[-1]), info):
        # job sparito dalla coda (tolto da una chiamata precedente o da Diego) ma file finito dopo l'avvio
        st = {"JobStatus": "Complete", "nota": "job non più in coda: completamento letto dal file"}
    if st.get("JobStatus") != "Complete" or not candidati:
        raise ErroreToolkit(f"Render non completato: stato {st}, file trovati {candidati}.")
    file = os.path.join(cartella, sorted(candidati, key=lambda f: os.path.getmtime(os.path.join(cartella, f)))[-1])
    if info.get("estrai_audio_in"):
        os.makedirs(info["estrai_audio_in"], exist_ok=True)
        wav = os.path.join(info["estrai_audio_in"], nome_file + ".wav")
        import subprocess
        subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-i", file, "-vn", "-c:a", "pcm_s24le", wav],
                       check=True, timeout=120)
        out = {"esito": "ok", "file": wav, "byte": os.path.getsize(wav), "stato": st,
               "nota": f"audio estratto in WAV dal render leggero {file} (Export Video mai spento)",
               "prossimo_passo": "misura_loudness / controllo_consegna sul WAV"}
        if tentativi:
            out["tentativi"] = tentativi
        out["coda_svuotata"] = _togli_dalla_coda(p, job_id)
        out["pagina_resolve"] = pagina
        _salva_job({**info, "risultato": out})
        return out
    fmt = {}
    if not info.get("solo_audio"):
        # 21 nov 2026: un render "Complete" uscito SOLO AUDIO (Export Video rimasto spento nel Deliver)
        try:
            fmt = audio.formato(file)
        except Exception:  # noqa: BLE001
            fmt = {}
        if not fmt.get("codec_video"):
            raise ErroreToolkit(f"Render finito ma {os.path.basename(file)} NON ha la traccia video: nel Deliver "
                                "'Export Video' è rimasto spento. Spuntarlo (pagina Deliver) e rifare il render.")
    out = {"esito": "ok", "file": file, "byte": os.path.getsize(file), "stato": st,
           "nota": "",
           "prossimo_passo": "controllo_consegna sul file (numeri veri, non le impostazioni)"}
    diffs = confronta_atteso(info.get("atteso") or {}, fmt)
    if diffs:
        out["esito"] = "da_guardare"
        out["diverso_dal_richiesto"] = diffs
    if info.get("provino"):
        try:
            out["provino"] = fai_provino(file, info["provino"])
            out["prossimo_passo"] = "guardare il provino (Read sul jpg) e i numeri dei fotogrammi"
        except Exception as e:  # noqa: BLE001
            out["provino_non_riuscito"] = str(e)
    if info.get("controllo"):
        # 0.2.19: il master si controlla da solo (prima serviva il controllo a vista del Deliver)
        c, a = info["controllo"], regole()["audio"]
        try:
            cc = audio.controllo_consegna(file, c.get("larghezza") or 1080, c.get("altezza") or 1920,
                                          a["lufs_obiettivo"], 0.5, a["true_peak_max"], c.get("codec_video", ""),
                                          0, 0, 0, "aac", c.get("audio_kbps") or 0, 48000, c.get("fps") or 0,
                                          "bt709")
            out["controllo_automatico"] = {"tutto_ok": cc["tutto_ok"], "falliti": cc["falliti"],
                                           "loudness": cc["loudness"], "formato": cc["formato"]}
            if not cc["tutto_ok"]:
                out["esito"] = "da_correggere"
            out["prossimo_passo"] = ("riferire a Diego i numeri di controllo_automatico (LUFS, true peak, "
                                     "risoluzione, fps, tag colore); se falliti, correggere prima di dire finito")
        except Exception as e:  # noqa: BLE001
            out["controllo_automatico"] = {"errore": str(e), "da_fare": "controllo_consegna a mano sul file"}
    if tentativi:
        out["tentativi"] = tentativi
    out["coda_svuotata"] = _togli_dalla_coda(p, job_id)
    out["pagina_resolve"] = pagina
    if not out["coda_svuotata"]:
        out["nota"] = "Il job è rimasto nella coda del Deliver: non premere Render All (rifarebbe l'export)."
    _salva_job({**info, "risultato": out})
    return out


def _file_render_finito(path: str, info: dict) -> bool:
    """Il file è stato scritto DOPO l'avvio del job e non cresce più (due letture a 1 s)."""
    try:
        if info.get("avviato") and os.path.getmtime(path) < info["avviato"] - 1:
            return False
        a = os.path.getsize(path)
        time.sleep(1)
        return a > 0 and os.path.getsize(path) == a
    except OSError:
        return False


PAGINE = ("media", "cut", "edit", "fusion", "color", "fairlight", "deliver")


def apri_pagina(pagina: str) -> dict:
    """0.2.17 (6 dic 2026, REEL 021): il click in background sul pulsante Deliver e sulla scheda Audio non
    faceva niente; si cambia pagina via API e si rilegge."""
    pagina = pagina.strip().lower()
    if pagina not in PAGINE:
        raise ErroreToolkit(f"Pagina '{pagina}' sconosciuta: {PAGINE}.")
    r = resolve()
    prima = r.GetCurrentPage()
    if prima != pagina:
        if not r.OpenPage(pagina):
            raise ErroreToolkit(f"Resolve ha rifiutato il cambio pagina verso '{pagina}'.")
        time.sleep(ATTESA_PAGINA_S)
    dopo = r.GetCurrentPage()
    if dopo != pagina:
        raise ErroreToolkit(f"Chiesta la pagina '{pagina}', Resolve è su '{dopo}'.")
    return {"esito": "ok", "prima": prima, "pagina": dopo}
