"""Montaggio del parlato: segmenti senza pause dall'audio vero, timeline costruita sui file originali,
riprese alternative da far scegliere a Diego, trascrizione con whisper sul Mac."""
from __future__ import annotations

import json
import time
import os
import subprocess
import tempfile

from . import audio
from .connessione import ErroreToolkit, progetto
from .operazioni import _clip_media_pool, inserisci_clip
from .regole import regole
from .stato import fotografia

VENDOR = "/Volumes/Tokiro 01/Progetti Video 2026/vendor"
# whisper.cpp compilato da Diego il 30 nov 2026 con Metal: sulla Radeon Pro 580X il testo del campione era giusto
# (24-28 s per 11 s di audio, la preparazione della GPU solo al primo avvio). Se c'è, si usa questo con la GPU;
# se il risultato esce "sospetto" si rifà da solo su CPU (-ng), come nella versione nel vendor.
WHISPER_METAL = os.path.expanduser("~/whisper.cpp")


def segmenti_parlato(silenzi: list[dict], durata_s: float, margine_s: float | None = None,
                     min_parlato_s: float = 0.12) -> list[list[float]]:
    """Dai silenzi misurati ai tratti di parlato da tenere, con un piccolo margine (respiro naturale)."""
    m = regole()["silenzi"]["margine_s"] if margine_s is None else margine_s
    segmenti, cursore = [], 0.0
    for s in silenzi:
        fine_parlato = s["inizio_s"] + m
        if fine_parlato - cursore >= min_parlato_s:
            segmenti.append([round(max(0.0, cursore), 3), round(min(durata_s, fine_parlato), 3)])
        cursore = (s["fine_s"] if s["fine_s"] is not None else durata_s) - m
    if durata_s - cursore >= min_parlato_s:
        segmenti.append([round(max(0.0, cursore), 3), round(durata_s, 3)])
    return segmenti


def inviluppo_db(file_audio: str):
    """Livello in dB ogni 10 ms (mono 16 kHz), da qualsiasi file con audio (wav, mov, mp4)."""
    import numpy as np
    r = subprocess.run([audio._ffmpeg(), "-v", "error", "-i", file_audio, "-vn", "-ac", "1", "-ar", "16000",
                        "-f", "s16le", "-"], capture_output=True, timeout=60)
    if r.returncode != 0 or not r.stdout:
        raise ErroreToolkit(f"Non riesco a leggere l'audio di {file_audio}.")
    a = np.frombuffer(r.stdout, np.int16).astype(np.float64) / 32768
    n = len(a) // 160
    return 20 * np.log10(np.sqrt((a[:n * 160].reshape(n, 160) ** 2).mean(axis=1)) + 1e-9), len(a) / 16000


def segmenti_calibrati(db, durata_s: float, r: dict | None = None) -> list[list[float]]:
    """Tratti di parlato con attacco e CODA intera (taglio calibrato sulle correzioni di Diego, 21 nov 2026)."""
    import numpy as np
    r = r or regole()["silenzi"]
    soglia, unisci = r["soglia_db"], r.get("pausa_min_s", 0.25)
    fondo = float(np.percentile(db, 10))
    sopra = np.where(db > soglia)[0]
    if not len(sopra):
        return []
    grezzi, ini, prec = [], sopra[0], sopra[0]
    for i in sopra[1:]:
        if i - prec > 15:
            grezzi.append([ini, prec + 1]); ini = i
        prec = i
    grezzi.append([ini, prec + 1])
    grezzi = [g for g in grezzi if g[1] - g[0] >= 5]
    if not grezzi:
        return []
    uniti = [grezzi[0]]
    for a, b in grezzi[1:]:
        if (a - uniti[-1][1]) / 100 < unisci:
            uniti[-1][1] = b
        else:
            uniti.append([a, b])
    tenuta = int(round(r.get("coda_tenuta_s", 0.08) * 100))
    limite = fondo + r.get("coda_sopra_fondo_db", 18.0)
    pre = int(round(r.get("pre_s", 0.06) * 100))
    extra = int(round(r.get("coda_extra_s", 0.0) * 100))
    out = []
    for k, (a, b) in enumerate(uniti):
        prossimo = uniti[k + 1][0] if k + 1 < len(uniti) else len(db)
        j = b
        while j < prossimo - tenuta and not (db[j:j + tenuta] < limite).all():
            j += 1
        j = min(j + extra, prossimo - 4 if k + 1 < len(uniti) else len(db))
        inizio = max(0, a - pre, out[-1][1] if out else 0)
        out.append([inizio, j])
    return [[round(a / 100, 3), round(min(b / 100, durata_s), 3)] for a, b in out]


def proposta_tagli(file_audio: str, soglia_db: float | None = None, durata_min_s: float | None = None,
                   fps: float = 25.0) -> dict:
    """Tratti da tenere misurati sull'audio vero, con le code delle parole intere (21 nov 2026).
    Accetta anche i file video (mp4/mov). Restituisce secondi e frame sorgente (fine esclusa)."""
    import math
    r = dict(regole()["silenzi"])
    if soglia_db:
        r["soglia_db"] = soglia_db
    db, durata = inviluppo_db(file_audio)
    seg = segmenti_calibrati(db, durata, r)
    frame = [[math.floor(a * fps), math.ceil(b * fps)] for a, b in seg]
    tenuto = sum(b - a for a, b in seg)
    return {"esito": "ok", "segmenti_s": seg, "segmenti_frame": frame, "fps": fps,
            "durata_originale_s": round(durata, 2), "durata_montata_s": round(tenuto, 2),
            "nota": "Code delle parole intere (calibrate sulle correzioni di Diego). Con più riprese della "
                    "stessa frase NON scegliere: timeline_alternative."}


def _testo_trascrizione(c) -> str | None:
    if hasattr(c, "GetTranscription"):
        try:
            t = c.GetTranscription()
            if isinstance(t, dict):
                if t.get("text"):
                    return t["text"]
                seg = t.get("segments") or []
                if seg:
                    return " ".join(x.get("text", "").strip() for x in seg)
            elif isinstance(t, str) and t:
                return t
        except Exception:
            pass
    v = c.GetClipProperty("Transcription")
    return v or None


def analizza_parlato(cartella_media_pool: str, cartella_wav: str = "", trascrivi: bool = True,
                     attesa_s: int = 50) -> dict:
    """UN comando per tutto il girato di un bin: tagli calibrati di ogni clip (secondi e frame) e testo
    dalla trascrizione AI di Resolve (21 nov 2026: tutto il bin in meno di 45 s, e ha sentito anche
    "per info www.simelgroup.it" che whisper aveva perso). I tempi delle parole di Resolve NON servono per
    tagliare (sbagliano di 5-20 frame): i tagli vengono dall'audio. Se la trascrizione non è pronta entro
    attesa_s risponde "in_corso": richiamare. cartella_wav (facoltativa) salva un wav unico per altri usi."""
    import numpy as np
    bin_ = trova_bin(cartella_media_pool)
    clip = sorted(bin_.GetClipList() or [], key=lambda c: c.GetName())
    testi, in_corso = {}, False
    if trascrivi:
        if any(_testo_trascrizione(c) is None for c in clip):
            if hasattr(bin_, "TranscribeAudio"):
                bin_.TranscribeAudio()
            t0 = time.time()
            while time.time() - t0 < attesa_s and any(_testo_trascrizione(c) is None for c in clip):
                time.sleep(3)
        testi = {c.GetName(): _testo_trascrizione(c) for c in clip}
        in_corso = any(v is None for v in testi.values())
    risultati, pezzi, mappa, cursore = [], [], [], 0.0
    for c in clip:
        path = c.GetClipProperty("File Path")
        if not path or not os.path.exists(path):
            risultati.append({"clip": c.GetName(), "errore": "file non trovato"})
            continue
        fps = float(c.GetClipProperty("FPS") or 25)
        r = proposta_tagli(path, fps=fps)
        risultati.append({"clip": c.GetName(), "durata_s": r["durata_originale_s"], "fps": fps,
                          "testo": testi.get(c.GetName()),
                          "segmenti_frame": r["segmenti_frame"], "segmenti_s": r["segmenti_s"]})
        if cartella_wav:
            g = subprocess.run([audio._ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000",
                                "-f", "s16le", "-"], capture_output=True, timeout=60).stdout
            a = np.frombuffer(g, np.int16)
            mappa.append({"clip": c.GetName(), "inizio_s": round(cursore, 3), "durata_s": round(len(a) / 16000, 3)})
            pezzi += [a, np.zeros(16000, np.int16)]
            cursore += len(a) / 16000 + 1.0
    out = {"esito": "in_corso" if in_corso else "ok", "clip": risultati,
           "prossimo_passo": ("trascrizione di Resolve ancora in corso: richiama tra 30 s" if in_corso else
                              "ordine delle frasi; riprese doppie in timeline_alternative (sceglie Diego); "
                              "poi monta_sequenza e fotogrammi_ai_tagli")}
    if cartella_wav and pezzi:
        import wave
        os.makedirs(cartella_wav, exist_ok=True)
        wav = os.path.join(cartella_wav, f"{cartella_media_pool}_tutte_16k.wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes(np.concatenate(pezzi).tobytes())
        with open(wav.replace(".wav", "_mappa.json"), "w") as f:
            json.dump(mappa, f, indent=1)
        out.update({"wav_unico": wav, "mappa": mappa})
    return out


def _tutti_i_bin(folder, percorso=""):
    percorso = f"{percorso}/{folder.GetName()}" if percorso else folder.GetName()
    yield percorso, folder
    for sub in folder.GetSubFolderList() or []:
        yield from _tutti_i_bin(sub, percorso)


def trova_bin(percorso: str):
    """Bin del media pool da 'Clip', 'Master/Clip', 'master/clip' o '' (= radice).
    0.2.19 (6-7 dic 2026, Prato Feste e REEL 028): analizza_parlato con 'Master/Clip' si fermava con
    "Bin non trovato" perché cercava una cartella che si chiamasse proprio 'Master/Clip'."""
    radice = progetto().GetMediaPool().GetRootFolder()
    pezzi = [x for x in (percorso or "").strip("/").split("/") if x]
    if not pezzi:
        return radice
    tutti = list(_tutti_i_bin(radice))
    chiave = [x.lower() for x in pezzi]
    for perc, f in tutti:
        parti = [x.lower() for x in perc.split("/")]
        if parti[-len(chiave):] == chiave or parti[1:] == chiave:
            return f
    stessi = [f for perc, f in tutti if perc.split("/")[-1].lower() == chiave[-1]]
    if len(stessi) == 1:
        return stessi[0]
    raise ErroreToolkit(f"Bin '{percorso}' non trovato nel media pool. Bin presenti: "
                        + ", ".join(perc for perc, _ in tutti))


def _timeline_libera(nome: str):
    """(nome da usare, timeline vuota già esistente da riusare o None).
    0.2.19 (4-7 dic 2026): un primo tentativo fallito lasciava una timeline vuota col nome scelto e il secondo
    si fermava con "Esiste già una timeline" / "Resolve non ha creato la timeline" (3 reel su 3)."""
    p = progetto()
    per_nome = {p.GetTimelineByIndex(i).GetName(): p.GetTimelineByIndex(i) for i in range(1, p.GetTimelineCount() + 1)}
    if nome not in per_nome:
        return nome, None
    t = per_nome[nome]
    vuota = all(not (t.GetItemListInTrack(tipo, n) or [])
                for tipo in ("video", "audio") for n in range(1, (t.GetTrackCount(tipo) or 0) + 1))
    if vuota:
        return nome, t
    k = 2
    while f"{nome}_v{k}" in per_nome:
        k += 1
    return f"{nome}_v{k}", None


def _crea_timeline(nome: str):
    nome, esistente = _timeline_libera(nome)
    p = progetto()
    t = esistente or p.GetMediaPool().CreateEmptyTimeline(nome)
    if t is None:
        raise ErroreToolkit(f"Resolve non ha creato la timeline '{nome}'.")
    p.SetCurrentTimeline(t)
    return nome, t


def normalizza_ripresa(r: dict, fps_clip: float) -> dict:
    """Accetta le forme usate davvero: {"nome_clip"|"clip"|"nome", "inizio_s","fine_s"} oppure
    {"segmenti_s": [[a,b],...]} (uscita di analizza_parlato) oppure {"inizio","fine"} in frame; senza tempi =
    clip intera. Etichetta da "etichetta"|"battuta"|"nota". (0.2.19: KeyError 'nome_clip' in 3 reel su 3.)"""
    nome = r.get("nome_clip") or r.get("clip") or r.get("nome")
    if not nome:
        raise ErroreToolkit(f"Ripresa senza nome della clip: {r}")
    etichetta = r.get("etichetta") or r.get("battuta") or r.get("nota") or nome
    if "inizio_s" in r and "fine_s" in r:
        seg = [[float(r["inizio_s"]), float(r["fine_s"])]]
    elif r.get("segmenti_s"):
        segs = [[float(a), float(b)] for a, b in r["segmenti_s"]]
        seg = [[segs[0][0], segs[-1][1]]]  # la ripresa intera, dal primo all'ultimo tratto parlato
    elif "inizio" in r and "fine" in r:
        seg = [[int(r["inizio"]) / fps_clip, int(r["fine"]) / fps_clip]]
    elif r.get("segmenti_frame"):
        segs = r["segmenti_frame"]
        seg = [[segs[0][0] / fps_clip, segs[-1][1] / fps_clip]]
    else:
        seg = None
    return {"nome_clip": nome, "etichetta": f"{etichetta} - {nome}" if etichetta != nome else nome,
            "cartella": r.get("cartella"), "segmento_s": seg[0] if seg else None}


def monta_sequenza(sequenza: list[dict], nome_nuova_timeline: str, cartella: str = "") -> dict:
    """Timeline NUOVA con più clip in fila: sequenza = [{"nome_clip", "segmenti_frame": [[da, a], ...]}].
    Inserimenti verificati uno per uno (video+audio). Nome della clip anche senza estensione ("C8099").
    0.2.19: se il nome esiste già (timeline piena) si usa <nome>_v2; una timeline vuota con quel nome si riusa."""
    for voce in sequenza:  # controllo PRIMA di creare la timeline: niente timeline vuote lasciate in giro
        if not (voce.get("nome_clip") or voce.get("clip")):
            raise ErroreToolkit(f"Voce senza nome della clip: {voce}")
        voce["nome_clip"] = voce.get("nome_clip") or voce.get("clip")
        _clip_media_pool(voce["nome_clip"], voce.get("cartella") or cartella or None)
    nome_nuova_timeline, t = _crea_timeline(nome_nuova_timeline)
    posizione, inseriti = 0, []
    for voce in sequenza:
        for da, fino in voce["segmenti_frame"]:
            if fino <= da:
                continue
            imp = fotografia(nome_nuova_timeline)["impronta"]
            r = inserisci_clip(imp, voce["nome_clip"], int(da), int(fino), 1, posizione, "entrambi",
                               voce.get("cartella") or cartella or None, nome_nuova_timeline)
            inseriti.append({"clip": voce["nome_clip"], "sorgente": [da, fino], "posizione": posizione})
            posizione += r["durata"]
    return {"esito": "ok", "timeline": nome_nuova_timeline, "segmenti": len(inseriti), "durata_frame": posizione,
            "inseriti": inseriti, "prossimo_passo": "fotogrammi_ai_tagli, poi far vedere a Diego"}


def monta_parlato(nome_clip: str, segmenti_s: list[list[float]], nome_nuova_timeline: str,
                  traccia: int = 1, cartella: str = "") -> dict:
    """Crea una timeline NUOVA con i soli tratti parlati, sui file originali, verificando ogni inserimento."""
    mpi = _clip_media_pool(nome_clip, cartella or None)
    fps = float(mpi.GetClipProperty("FPS") or 0)
    if not fps:
        raise ErroreToolkit("FPS della clip non leggibile.")
    nome_nuova_timeline, t = _crea_timeline(nome_nuova_timeline)
    fps_tl = float(t.GetSetting("timelineFrameRate"))
    if abs(fps_tl - fps) > 0.01:
        raise ErroreToolkit(f"La timeline nuova è a {fps_tl} fps e la clip a {fps}: impostare gli fps del progetto come il girato.")
    posizione, inseriti = 0, []
    for a, b in segmenti_s:
        da, fino = round(a * fps), round(b * fps)
        if fino <= da:
            continue
        imp = fotografia(nome_nuova_timeline)["impronta"]
        r = inserisci_clip(imp, nome_clip, da, fino, traccia, posizione, "entrambi", cartella or None, nome_nuova_timeline)
        inseriti.append({"sorgente": [da, fino], "posizione": posizione, "durata": r["durata"]})
        posizione += r["durata"]
    return {"esito": "ok", "timeline": nome_nuova_timeline, "segmenti": len(inseriti), "durata_frame": posizione,
            "inseriti": inseriti, "prossimo_passo": "fotogrammi_ai_tagli + ascolto dei tagli"}


def timeline_alternative(riprese: list[dict], nome_timeline: str, pausa_s: float = 1.0) -> dict:
    """Riprese in fila con un secondo di vuoto e un marker per ognuna: Diego guarda e sceglie (15 nov 2026).
    riprese: anche direttamente le voci di analizza_parlato ({"clip","segmenti_s","testo"}) con "battuta";
    senza tempi = clip intera. Tutto si controlla PRIMA di creare la timeline."""
    pronte = []
    for r in riprese:  # 0.2.19: controlli prima, così un errore non lascia una timeline vuota
        nome = r.get("nome_clip") or r.get("clip") or r.get("nome")
        mpi = _clip_media_pool(nome, r.get("cartella")) if nome else None
        try:
            f_clip = float(mpi.GetClipProperty("FPS") or 0) if mpi else 0.0
        except (TypeError, ValueError):
            f_clip = 0.0
        n = normalizza_ripresa(r, f_clip or 25.0)
        from .operazioni import durata_clip_frame
        totale = durata_clip_frame(mpi)
        pronte.append((n, mpi, f_clip, totale))
    nome_timeline, t = _crea_timeline(nome_timeline)
    fps = float(t.GetSetting("timelineFrameRate"))
    posizione, fatte = 0, []
    for n, mpi, f_clip, totale in pronte:
        f_clip = f_clip or fps
        if n["segmento_s"]:
            da, fino = round(n["segmento_s"][0] * f_clip), round(n["segmento_s"][1] * f_clip)
        else:
            da, fino = 0, totale
        if fino <= da:
            raise ErroreToolkit(f"Ripresa {n['etichetta']}: durata non leggibile o tempi vuoti.")
        imp = fotografia(nome_timeline)["impronta"]
        out = inserisci_clip(imp, n["nome_clip"], da, fino, 1, posizione, "entrambi", n["cartella"], nome_timeline)
        t.AddMarker(posizione, "Yellow", n["etichetta"], n["nome_clip"], 1)
        fatte.append({"etichetta": n["etichetta"], "posizione": posizione, "sorgente": [da, fino]})
        posizione += out["durata"] + round(pausa_s * fps)
    return {"esito": "ok", "timeline": nome_timeline, "riprese": fatte, "nota": "Far scegliere a Diego."}


def _db_10ms(file_audio: str):
    """Livello ogni 10 ms. None se l'audio non si legge (si tengono i tempi di whisper)."""
    try:
        db, _ = inviluppo_db(file_audio)
        return db if len(db) >= 2 else None
    except Exception:  # noqa: BLE001
        return None


def correggi_attacchi(parole: list[dict], file_audio: str, pausa_min_s: float = 0.2, db=None) -> int:
    """whisper mette in ritardo (fino a 0,3 s) la prima parola dopo una pausa (22 nov 2026, Esosomi).
    Dopo ogni pausa si cerca l'attacco vero sull'audio: primo punto dopo il minimo della pausa in cui il
    livello sale di 12 dB. Si sposta solo in anticipo e al massimo di 0,4 s. Restituisce quante parole.
    29 nov 2026 (REEL 019): leggi_pcm restituisce (campioni, sr) e qui si usava la tupla come campioni:
    la correzione non è MAI scattata ("attacchi_corretti_sull_audio: 0" su ogni clip). Ora inviluppo_db."""
    import numpy as np
    db = _db_10ms(file_audio) if db is None else db
    if db is None:
        return 0
    n = len(db)
    corrette = 0
    for k in range(1, len(parole)):
        prima, w = parole[k - 1], parole[k]
        if w["inizio_s"] - prima["fine_s"] < pausa_min_s:
            continue
        a, b = int(prima["fine_s"] * 100), min(n, int(w["inizio_s"] * 100) + 25)
        if b - a < 5:
            continue
        seg = db[a:b]
        m = int(np.argmin(seg))
        for q in range(m, len(seg)):
            if seg[q] > seg[m] + 12:
                attacco = (a + q) / 100 - 0.02
                if 0.04 < w["inizio_s"] - attacco <= 0.4:
                    w["inizio_whisper_s"] = w["inizio_s"]
                    w["inizio_s"] = round(attacco, 2)
                    corrette += 1
                break
    return corrette


def attacco_voce_s(db, da_s: float = 0.0, sopra_fondo_db: float = 15.0, tenuta_s: float = 0.05) -> float | None:
    """Primo istante dopo da_s in cui la voce supera il fondo stanza di 15 dB per almeno 50 ms."""
    import numpy as np
    fondo = float(np.percentile(db, 10))
    tenuta = max(1, int(tenuta_s * 100))
    for i in range(int(da_s * 100), len(db) - tenuta):
        if (db[i:i + tenuta] > fondo + sopra_fondo_db).all():
            return round(i / 100, 2)
    return None


def fine_voce_s(db, sopra_fondo_db: float = 15.0) -> float | None:
    import numpy as np
    fondo = float(np.percentile(db, 10))
    sopra = np.where(db > fondo + sopra_fondo_db)[0]
    return round((sopra[-1] + 1) / 100, 2) if len(sopra) else None


def chiudi_ultima_parola(parole: list[dict], db) -> int:
    """whisper allunga l'ultima parola fino alla fine del file (C7602: "dell'anno" fino a 5,76 s, voce finita a
    4,5 s): la fine si riporta a 0,1 s dopo l'ultima voce vera."""
    if not parole or db is None:
        return 0
    fine = fine_voce_s(db)
    w = parole[-1]
    if fine is None or w["fine_s"] <= fine + 0.1 or fine + 0.1 <= w["inizio_s"] + 0.1:
        return 0
    w["fine_whisper_s"] = w["fine_s"]
    w["fine_s"] = round(fine + 0.1, 2)
    return 1


def allinea_inizio_frase(parole: list[dict], file_audio: str = "", pausa_min_s: float = 0.2, db=None) -> int:
    """29 nov 2026 (REEL 019, C7614 e C7602): whisper mette la prima parola del file a 0,0 s anche se la voce
    parte a 0,6 s, e schiaccia la prima frase nel silenzio iniziale: i sottotitoli uscivano fino a mezzo
    secondo prima della voce. La prima frase (fino alla prima pausa) si riporta sull'attacco vero, in
    proporzione: le parole restano in ordine e la fine della frase resta dove l'ha messa whisper.
    Restituisce quante parole sono state spostate."""
    if not parole:
        return 0
    db = _db_10ms(file_audio) if db is None else db
    if db is None:
        return 0
    attacco = attacco_voce_s(db)
    if attacco is None:
        return 0
    fine_frase = len(parole) - 1
    for k in range(1, len(parole)):
        if parole[k]["inizio_s"] - parole[k - 1]["fine_s"] >= pausa_min_s:
            fine_frase = k - 1
            break
    a0, z = parole[0]["inizio_s"], parole[fine_frase]["fine_s"]
    if attacco - a0 <= 0.08 or attacco >= z - 0.05 * (fine_frase + 1):
        return 0  # whisper è già sull'attacco, oppure la frase finirebbe troppo stretta: non si tocca
    scala = (z - attacco) / max(1e-6, z - a0)
    for w in parole[:fine_frase + 1]:
        w.setdefault("inizio_whisper_s", w["inizio_s"])
        w["inizio_s"] = round(attacco + (w["inizio_s"] - a0) * scala, 3)
        w["fine_s"] = round(attacco + (w["fine_s"] - a0) * scala, 3)
    return fine_frase + 1


def ridistribuisci_schiacciate(parole: list[dict], durata_min_s: float = 0.01) -> int:
    """23 nov 2026 (REEL 017): whisper ha messo "Eccoli i nostri" tutte a 17,20 s con durata zero e "spiedini"
    di 0,14 s: i sottotitoli sarebbero usciti tutti insieme. Le parole schiacciate (durata zero) e quelle
    sbagliate subito dopo si ridistribuiscono sul loro tratto (almeno 50 ms a lettera) in proporzione alle lettere.
    Restituisce quante parole sono state spostate."""
    spostate, i, n = 0, 0, len(parole)
    while i < n:
        if parole[i]["fine_s"] - parole[i]["inizio_s"] >= durata_min_s:
            i += 1
            continue
        j = i
        while j < n and parole[j]["fine_s"] - parole[j]["inizio_s"] < durata_min_s:
            j += 1
        k = min(j, n - 1)  # la prima parola normale dopo il gruppo assorbe il tratto

        def lettere(ws):
            return max(1, sum(sum(c.isalpha() for c in w["testo"]) for w in ws))
        # whisper sbaglia anche le parole subito dopo (REEL 017: "di" 17,34-17,70 dentro un tratto di 2 s):
        # si allarga il gruppo finché il tratto dà almeno 50 ms a lettera (parlato italiano ~60-80 ms)
        while k + 1 < n and (max(w["fine_s"] for w in parole[i:k + 1]) - parole[i]["inizio_s"]) \
                / lettere(parole[i:k + 1]) < 0.05:
            k += 1
        gruppo = parole[i:k + 1]
        a, b = gruppo[0]["inizio_s"], max(w["fine_s"] for w in gruppo)
        if (b - a) / lettere(gruppo) < 0.05:
            b = a + 0.06 * lettere(gruppo)  # in fondo alla trascrizione: stima 60 ms a lettera
        pesi = [max(1, sum(c.isalpha() for c in w["testo"])) for w in gruppo]
        tot, t = sum(pesi), a
        for w, p_ in zip(gruppo, pesi):
            d = (b - a) * p_ / tot
            w["inizio_s"], w["fine_s"] = round(t, 3), round(t + d, 3)
            t += d
        spostate += len(gruppo)
        i = k + 1
    return spostate


def aggancia_alle_pause(parole: list[dict], file_audio: str = "", finestra_s: float = 0.1,
                        stacco_db: float = 6.0, db=None) -> int:
    """Dentro il parlato continuo whisper sbaglia gli stacchi di ±0,1-0,2 s (29 nov 2026, REEL 019): ogni inizio
    parola si aggancia al punto più basso dell'audio entro ±0,1 s, se lì c'è davvero uno stacco (almeno 6 dB
    sotto il massimo della finestra). Le parole restano in ordine e lunghe almeno 40 ms."""
    import numpy as np
    db = _db_10ms(file_audio) if db is None else db
    if db is None or len(parole) < 2:
        return 0
    f = int(finestra_s * 100)
    agganciate = 0
    for k in range(1, len(parole)):
        prima, w = parole[k - 1], parole[k]
        c = int(round(w["inizio_s"] * 100))
        a, b = max(0, c - f), min(len(db), c + f + 1)
        if b - a < 3:
            continue
        seg = db[a:b]
        m = int(np.argmin(seg))
        nuovo = (a + m) / 100
        if seg.max() - seg[m] < stacco_db or abs(nuovo - w["inizio_s"]) < 0.02:
            continue
        if nuovo - prima["inizio_s"] < 0.04 or w["fine_s"] - nuovo < 0.04:
            continue
        w.setdefault("inizio_whisper_s", w["inizio_s"])
        w["inizio_s"] = round(nuovo, 2)
        if prima["fine_s"] > nuovo or nuovo - prima["fine_s"] < 0.05:
            prima["fine_s"] = round(nuovo, 2)
        agganciate += 1
    return agganciate


def _leggi_trascrizione(base, file_audio: str = ""):
    with open(base + ".json") as f:
        dati = json.load(f)
    parole = []
    for s in dati.get("transcription", []):
        testo = s.get("text", "").strip()
        if testo:
            parole.append({"testo": testo, "inizio_s": s["offsets"]["from"] / 1000, "fine_s": s["offsets"]["to"] / 1000})
    db = _db_10ms(file_audio) if file_audio else None
    schiacciate = ridistribuisci_schiacciate(parole)
    inizio = allinea_inizio_frase(parole, db=db) if db is not None else 0
    corrette = correggi_attacchi(parole, file_audio, db=db) if db is not None else 0
    agganciate = aggancia_alle_pause(parole, db=db) if db is not None else 0
    chiusa = chiudi_ultima_parola(parole, db)
    esito, motivo = "ok", ""
    testi = [p["testo"].lower().strip(".,!?;:") for p in parole]
    if not testi:
        esito, motivo = "sospetto", "nessuna parola"
    else:
        lettere = sum(1 for w in testi if any(c.isalpha() for c in w)) / len(testi)
        diverse = len(set(testi)) / len(testi)
        if lettere < 0.8 or (len(testi) > 20 and diverse < 0.3):
            esito, motivo = "sospetto", f"parole con lettere {lettere:.0%}, parole diverse {diverse:.0%}"
    return {"esito": esito, "motivo": motivo, "parole": parole, "testo": " ".join(p["testo"] for p in parole),
            "json": base + ".json",
            "audio_letto": db is not None,
            "prima_frase_sull_attacco_vero": inizio,
            "attacchi_corretti_sull_audio": corrette,
            "stacchi_agganciati_alle_pause": agganciate,
            "parole_schiacciate_ridistribuite": schiacciate,
            "ultima_parola_chiusa_sulla_voce": bool(chiusa),
            "nota": "Tempi agganciati all'audio vero (attacco della prima frase, attacchi dopo le pause, stacchi "
                    "dentro il parlato): restano possibili errori di qualche centesimo. Il testo va fatto "
                    "rileggere a Diego."}


def cartella_trascrizioni(file_audio: str) -> str:
    """29 nov 2026 (REEL 019): i .trascrizione.json/.stato finivano accanto al girato (video/, anche REEL 014)
    e la pulizia di _claude non li trovava. Ora in <reel>/_claude/trascrizioni (reel = cartella sopra video/)."""
    from .operazioni import radice_reel_da_file
    return os.path.join(radice_reel_da_file(file_audio), "_claude", "trascrizioni")


def _base_trascrizione(file_audio: str) -> str:
    nome = os.path.splitext(os.path.basename(file_audio))[0]
    return os.path.join(cartella_trascrizioni(file_audio), nome + ".trascrizione")


def _file_coda() -> str:
    from .lavoro import CARTELLA
    return os.path.join(CARTELLA, "trascrizioni_coda.json")


def _leggi_coda() -> list[dict]:
    try:
        with open(_file_coda()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _scrivi_coda(coda: list[dict]) -> None:
    os.makedirs(os.path.dirname(_file_coda()), exist_ok=True)
    with open(_file_coda(), "w") as f:
        json.dump(coda, f)


def _file_log(nome: str) -> str:
    from .lavoro import CARTELLA
    os.makedirs(CARTELLA, exist_ok=True)
    return os.path.join(CARTELLA, nome)


def _annota_scartate(voci: list[str]) -> None:
    with open(_file_log("trascrizioni_scartate.log"), "a") as f:
        for v in voci:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {v}\n")


def _annota_gpu_sospetta(file_audio: str, motivo: str, testo: str) -> None:
    """0.2.12: perché il testo della GPU (whisper.cpp con Metal sulla Radeon) viene scartato e rifatto su CPU."""
    with open(_file_log("whisper_gpu_sospette.log"), "a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {file_audio}\n  motivo: {motivo}\n"
                f"  inizio testo: {testo[:200]!r}\n")


def ultime_scartate(n: int = 20) -> list[str]:
    try:
        with open(_file_log("trascrizioni_scartate.log")) as f:
            return [r.rstrip("\n") for r in f.readlines()[-n:]]
    except OSError:
        return []


def stato_trascrizioni() -> dict:
    """Coda delle trascrizioni com'è adesso (dopo aver tolto finite, vecchie e bloccate)."""
    coda = _avanza_coda()
    corrente = _in_esecuzione(coda)
    return {"esito": "ok",
            "in_corso": ({"file": corrente["file"], "trascorsi_s": round(time.time() - corrente.get("avvio", time.time())),
                          "gpu": corrente.get("gpu")} if corrente else None),
            "in_attesa": [x["file"] for x in coda if not x.get("pid")],
            "con_errore": [x["file"] for x in coda if x.get("errore")],
            "scartate_di_recente": ultime_scartate(10)}


def annulla_trascrizioni(solo_cartella: str = "") -> dict:
    """Ferma la trascrizione in corso e svuota la coda (o solo le voci di file sotto solo_cartella).
    Non cancella nessun file: i .trascrizione.json già scritti restano dove sono."""
    coda = _leggi_coda()
    via, resta = [], []
    for v in coda:
        if solo_cartella and not os.path.abspath(v["file"]).startswith(os.path.abspath(solo_cartella)):
            resta.append(v)
            continue
        if v.get("pid") and _vivo(v["pid"]):
            _ferma(v["pid"])
        if v.get("pid") and os.path.exists(v["base"] + ".gpu") and not os.path.exists(v["base"] + ".json"):
            try:
                os.remove(v["base"] + ".gpu")
            except OSError:
                pass
        via.append(os.path.basename(v["file"]))
    _scrivi_coda(resta)
    if via:
        _annota_scartate([f"{x} (annullata)" for x in via])
    return {"esito": "ok", "annullate": via, "rimaste": [x["file"] for x in resta]}


def _vivo(pid) -> bool:
    """0.2.12 (2 dic 2026): whisper finito restava "zombie" (figlio del server mai raccolto) e os.kill(pid, 0)
    lo dava per vivo: la coda è rimasta ferma su C7618 di Anna Lanzo con 6 trascrizioni dietro. Ora il figlio
    finito viene raccolto con waitpid; se non è nostro figlio (server riavviato) si guarda lo stato con ps."""
    if not pid:
        return False
    try:
        finito, _ = os.waitpid(pid, os.WNOHANG)
        return finito == 0
    except ChildProcessError:
        pass  # non è figlio di questo server
    except OSError:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        stato = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True,
                               timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(stato) and not stato.startswith("Z")


SCADENZA_ATTESA_S = 6 * 3600   # una trascrizione in attesa da più di 6 ore è di una sessione vecchia
MINIMO_CORSA_S = 30 * 60       # una che gira da più di max(30 min, 5 × stima) è bloccata


def _ferma(pid) -> None:
    if not pid or pid == os.getpid():
        return  # mai fermare il server stesso
    try:
        if os.getpgid(pid) == os.getpgid(0):
            os.kill(pid, 15)
            return
    except OSError:
        return
    try:
        os.killpg(pid, 15)
    except OSError:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    try:
        os.waitpid(pid, os.WNOHANG)
    except OSError:
        pass


def _in_esecuzione(coda: list[dict]) -> dict | None:
    for v in coda:
        if v.get("pid") and _vivo(v["pid"]):
            return v
    return None


def scegli_whisper(forza_cpu: bool = False, modello: str = "") -> tuple[str, str, bool]:
    """(whisper-cli, modello, usa_gpu). Prima il whisper.cpp con Metal in ~/whisper.cpp, poi quello nel vendor (CPU)."""
    cli_m = os.path.join(WHISPER_METAL, "build/bin/whisper-cli")
    mod_m = os.path.join(WHISPER_METAL, "models/ggml-large-v3.bin")
    if not forza_cpu and os.path.exists(cli_m) and (modello or os.path.exists(mod_m)):
        return cli_m, modello or mod_m, True
    return (os.path.join(VENDOR, "whisper.cpp/build/bin/whisper-cli"),
            modello or os.path.join(VENDOR, "whisper.cpp/models/ggml-large-v3.bin"), False)


def _avvia_whisper(voce: dict, lingua: str, modello: str) -> dict:
    cli, modello, gpu = scegli_whisper(voce.get("forza_cpu", False), modello)
    for p_ in (cli, modello):
        if not os.path.exists(p_):
            raise ErroreToolkit(f"Non trovo {p_}.")
    os.makedirs(os.path.dirname(voce["base"]), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="trascrizione_")
    wav = os.path.join(tmp, "audio16k.wav")
    subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-i", voce["file"], "-vn", "-ac", "1", "-ar", "16000", wav],
                   check=True, timeout=60)
    durata = os.path.getsize(wav) / 32000  # 16 kHz mono 16 bit
    log = os.path.join(tmp, "whisper.log")
    cmd = [cli, "-m", modello, "-f", wav, "-l", voce.get("lingua", lingua), "-ml", "1", "-sow", "-ojf", "-of", voce["base"]]
    if not gpu:
        # -ng: col whisper.cpp vecchio del vendor Metal dava testo spazzatura (SIMEL 005, 21 nov 2026)
        cmd.insert(-4, "-ng")
    with open(log, "w") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
    if gpu:
        open(voce["base"] + ".gpu", "w").close()  # per rifarla su CPU se esce sospetta
    voce.update({"pid": proc.pid, "avvio": time.time(), "log": log, "gpu": gpu,
                 "stima_s": round(durata * (3 if gpu else 6)), "durata_audio_s": round(durata, 1)})
    return voce


def _avanza_coda(lingua: str = "it", modello: str = "") -> list[dict]:
    """Toglie dalla coda le trascrizioni finite o morte e, se nessuna gira, avvia la prossima.
    29 nov 2026 (REEL 019): 7 trascrizioni lanciate insieme giravano tutte insieme su CPU; una stimata 23 s
    ci ha messo più di 4 minuti senza dire che era in coda. Ora ne gira UNA alla volta."""
    coda = _leggi_coda()
    tenute, scartate = [], []
    ora = time.time()
    for v in coda:
        vivo = bool(v.get("pid")) and _vivo(v["pid"])
        js = v["base"] + ".json"
        scritto_dopo_avvio = os.path.exists(js) and os.path.getmtime(js) >= v.get("avvio", 0) - 1
        if os.path.exists(js) and (not v.get("pid") or not vivo or scritto_dopo_avvio):
            if vivo:
                _ferma(v["pid"])
            continue
        if not v.get("pid") and ora - v.get("messa_in_coda", ora) > SCADENZA_ATTESA_S:
            scartate.append(os.path.basename(v["file"]) + " (in attesa da una sessione vecchia)")
            continue
        if vivo and v.get("avvio") and ora - v["avvio"] > max(MINIMO_CORSA_S, 5 * (v.get("stima_s") or 0)):
            _ferma(v["pid"])
            scartate.append(os.path.basename(v["file"]) + " (bloccata, fermata)")
            continue
        if v.get("pid") and not vivo:
            v["errore"] = True
        tenute.append(v)
    coda = tenute
    if scartate:
        _annota_scartate(scartate)
    if not _in_esecuzione(coda):
        for v in coda:
            if not v.get("pid") and not v.get("errore"):
                _avvia_whisper(v, lingua, modello)
                break
    _scrivi_coda(coda)
    return coda


def _assicura_avanzamento() -> None:
    """0.2.19: la coda avanza da sola (coda_lavoro), non più solo quando si richiama trascrivi."""
    if os.environ.get("RESOLVE_TOOLKIT_SENZA_CODA_LAVORO"):
        return
    try:
        from . import coda_lavoro
        if any(not x.get("pid") for x in _leggi_coda()):
            coda_lavoro.assicura()
    except Exception:  # noqa: BLE001 - se non parte, la coda avanza comunque a ogni richiamo
        pass


def trascrivi(file_audio: str, lingua: str = "it", modello: str = "") -> dict:
    """whisper.cpp sul Mac, IN BACKGROUND e IN CODA (una trascrizione alla volta).
    Prima chiamata: mette in coda e risponde "in_corso" o "in_coda" con la posizione. Richiamala con lo stesso
    file: risponde col testo quando ha finito. Accetta wav, mov, mp4. Il risultato va in
    <reel>/_claude/trascrizioni/<nome>.trascrizione.json (mai accanto al girato)."""
    if not os.path.exists(file_audio):
        raise ErroreToolkit(f"Non trovo {file_audio}.")
    base = _base_trascrizione(file_audio)
    vecchia = os.path.splitext(file_audio)[0] + ".trascrizione"  # 0.2.9 e prima: accanto al girato
    for b in (base, vecchia):
        if os.path.exists(b + ".json") and os.path.getmtime(b + ".json") >= os.path.getmtime(file_audio):
            coda = _leggi_coda()
            v = next((x for x in coda if x["base"] == b), None)
            if not v or not v.get("pid") or not _vivo(v["pid"]):
                _avanza_coda(lingua, modello)
                r = _leggi_trascrizione(b, file_audio)
                if r["esito"] == "sospetto" and os.path.exists(b + ".gpu"):
                    # uscita strana con la GPU: si rifà su CPU, la vecchia resta come .gpu_sospetta.json
                    _annota_gpu_sospetta(file_audio, r.get("motivo", ""), r.get("testo", ""))
                    os.replace(b + ".json", b + ".gpu_sospetta.json")
                    os.remove(b + ".gpu")
                    coda = _leggi_coda()
                    coda.append({"file": os.path.abspath(file_audio), "base": b, "lingua": lingua,
                                 "messa_in_coda": time.time(), "forza_cpu": True})
                    _scrivi_coda(coda)
                    _avanza_coda(lingua, modello)
                    return {"esito": "in_corso", "motivo": "con la GPU è uscito un testo sospetto: la rifaccio su CPU",
                            "perche_sospetto": r.get("motivo", ""),
                            "log": _file_log("whisper_gpu_sospette.log"),
                            "prossimo_passo": "richiama trascrivi con lo stesso file tra 30-60 s"}
                if os.path.exists(b + ".gpu"):
                    os.remove(b + ".gpu")
                return r
    coda = _leggi_coda()
    v = next((x for x in coda if x["base"] == base), None)
    if v and v.get("errore"):
        log = v.get("log", "")
        ultime = open(log).read()[-500:] if log and os.path.exists(log) else ""
        _scrivi_coda([x for x in coda if x["base"] != base])
        raise ErroreToolkit(f"whisper si è fermato senza risultato. Ultime righe: {ultime}")
    if not v:
        coda.append({"file": os.path.abspath(file_audio), "base": base, "lingua": lingua, "messa_in_coda": time.time()})
        _scrivi_coda(coda)
    coda = _avanza_coda(lingua, modello)
    _assicura_avanzamento()
    v = next((x for x in coda if x["base"] == base), None)
    if v is None and os.path.exists(base + ".json"):
        return _leggi_trascrizione(base, file_audio)
    if v and v.get("errore"):
        return trascrivi(file_audio, lingua, modello)
    if v and v.get("pid"):
        return {"esito": "in_corso", "trascorsi_s": round(time.time() - v["avvio"]),
                "durata_audio_s": v.get("durata_audio_s"), "stima_totale_s": v.get("stima_s"),
                "in_coda_dopo": sum(1 for x in coda if not x.get("pid")),
                "prossimo_passo": "richiama trascrivi con lo stesso file tra 30-60 s"}
    attesa = [x for x in coda if not x.get("pid")]
    pos = next((i for i, x in enumerate(attesa, start=1) if x["base"] == base), len(attesa))
    corrente = _in_esecuzione(coda)
    return {"esito": "in_coda", "posizione": pos,
            "in_corso_ora": os.path.basename(corrente["file"]) if corrente else None,
            "davanti": [os.path.basename(x["file"]) for x in attesa[:max(0, pos - 1)]],
            "prossimo_passo": "le trascrizioni girano una alla volta: richiama trascrivi con lo stesso file tra 30-60 s. "
                              "Se davanti ci sono file di altri reel: stato_trascrizioni / annulla_trascrizioni."}


# ---------------------------------------------------------------- tempi parola da WhisperX (cloud)
def tempi_parole_allineati(file_json: str, file_audio: str = "", fps: float = 25.0, confronta_con: str = "",
                           soglia_frame: int = 2) -> dict:
    """Legge il risultato di cloud/allinea_parole.py (WhisperX, allineamento forzato wav2vec2 fatto nel cloud).
    Formato d'uscita uguale a trascrivi: [{"testo","inizio_s","fine_s"}], più i frame. Con file_audio chiude
    l'ultima parola sulla voce vera (WhisperX la allunga fino alla fine del segmento). Con confronta_con (un
    .trascrizione.json di whisper.cpp o del Toolkit) dice parola per parola di quanti frame differiscono.
    30 nov 2026, Piero Angela C6995: whisper metteva "Oggi" a 0,00 s, WhisperX a 1,20 s, voce vera da 1,17 s."""
    with open(file_json) as f:
        d = json.load(f)
    if d.get("metodo") != "whisperx_wav2vec2":
        raise ErroreToolkit(f"{file_json} non è un risultato di cloud/allinea_parole.py.")
    parole = [{"testo": p["testo"], "inizio_s": p["inizio_s"], "fine_s": p["fine_s"],
               "affidabilita": p.get("affidabilita")} for p in d.get("parole", [])]
    if not parole:
        raise ErroreToolkit("Nessuna parola nell'allineamento.")
    chiusa = 0
    if file_audio:
        chiusa = chiudi_ultima_parola(parole, _db_10ms(file_audio))
    for p in parole:
        p["inizio_s"], p["fine_s"] = float(p["inizio_s"]), float(p["fine_s"])  # niente numpy nel JSON di risposta
        p.pop("fine_whisper_s", None)
        p["inizio_frame"] = int(round(p["inizio_s"] * fps))
        p["fine_frame"] = int(round(p["fine_s"] * fps))
    out = {"esito": "ok", "metodo": "whisperx_wav2vec2", "parole": parole,
           "testo": " ".join(p["testo"] for p in parole),
           "parole_interpolate": d.get("parole_interpolate", []), "parole_deboli": d.get("parole_deboli", []),
           "ultima_parola_chiusa_sulla_voce": bool(chiusa)}
    if confronta_con:
        with open(confronta_con) as f:
            altra = json.load(f)
        if "transcription" in altra:
            altre = [(s["text"].strip(), s["offsets"]["from"] / 1000) for s in altra["transcription"] if s["text"].strip()]
        else:
            altre = [(p["testo"], p["inizio_s"]) for p in altra.get("parole", [])]
        diverse = []
        for (t, ini), p in zip(altre, parole):
            df = int(round((ini - p["inizio_s"]) * fps))
            if abs(df) > soglia_frame:
                diverse.append({"parola": p["testo"], "whisperx_s": p["inizio_s"], "altra_s": round(ini, 3),
                                "differenza_frame": df})
        out["confronto"] = {"parole_confrontate": min(len(altre), len(parole)),
                            "testi_uguali": [a[0] for a in altre] == [p["testo"] for p in parole],
                            "oltre_soglia": diverse, "soglia_frame": soglia_frame}
        if diverse:
            out["esito"] = "tempi_diversi"
    if out["parole_interpolate"] or out["parole_deboli"]:
        out["nota"] = "Parole interpolate o deboli: controllare quei punti all'ascolto prima di tagliare lì."
    return out
