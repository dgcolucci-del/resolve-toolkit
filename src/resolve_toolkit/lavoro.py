"""Organizzazione del lavoro: file di passaggio tra chat, file creati, pulizia, archivio, stili usati, cancelli.

I "cancelli" sono le fasi che non si possono chiudere senza prove registrate (scope, misure audio).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

from .connessione import ErroreToolkit, progetto
from .regole import regole

CARTELLA = os.path.expanduser("~/Library/Application Support/ResolveToolkit")


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_") or "senza_nome"


def _json_leggi(path: str, vuoto):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return vuoto


def _json_scrivi(path: str, dati) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(dati, f, indent=2, ensure_ascii=False)


def _file_progetto(tipo: str, nome_progetto: str | None = None) -> str:
    nome = nome_progetto or progetto().GetName()
    return os.path.join(CARTELLA, tipo, _slug(nome) + ".json")


# ---------------------------------------------------------------- passaggio tra chat

def scrivi_passaggio(fase: str, fatto: list[str], verificato: list[str], non_verificato: list[str],
                     manca: list[str], impronta: str = "") -> dict:
    path = _file_progetto("passaggi")
    storia = _json_leggi(path, [])
    voce = {"ora": time.strftime("%Y-%m-%d %H:%M"), "fase": fase, "fatto": fatto, "verificato": verificato,
            "non_verificato": non_verificato, "manca": manca, "impronta_timeline": impronta}
    storia.append(voce)
    _json_scrivi(path, storia)
    return {"esito": "ok", "file": path, "voci": len(storia)}


def leggi_passaggio(nome_progetto: str | None = None) -> dict | None:
    storia = _json_leggi(_file_progetto("passaggi", nome_progetto), [])
    if not storia:
        return None
    a_mano = [v for v in storia if not v.get("automatico")]
    return {"ultima": storia[-1], "ultima_scritta_a_mano": a_mano[-1] if a_mano else None,
            "totale_voci": len(storia)}


# ---------------------------------------------------------------- file creati dal toolkit

def registra_file(path: str, motivo: str) -> None:
    f = os.path.join(CARTELLA, "file_creati.json")
    elenco = _json_leggi(f, [])
    elenco.append({"file": path, "motivo": motivo, "ora": time.strftime("%Y-%m-%d %H:%M")})
    _json_scrivi(f, elenco)


MAX_VOCI_ELENCO = 200


def elenca_file_creati(tutti: bool = False, nome_timeline: str | None = None) -> dict:
    """File creati dal toolkit ANCORA presenti, del progetto aperto (cartella del reel + temporanei del toolkit).
    29 nov 2026 (REEL 026): restituiva lo storico di tutti i progetti (565.000 caratteri), illeggibile.
    Ora: totale, MB per cartella e al massimo 200 voci; tutti=True per l'elenco di ogni progetto."""
    from collections import defaultdict
    elenco = _json_leggi(os.path.join(CARTELLA, "file_creati.json"), [])
    reel = ""
    if not tutti:
        try:
            from .operazioni import cartella_reel
            reel = cartella_reel(nome_timeline)
        except Exception:  # noqa: BLE001 - senza Resolve: niente filtro per progetto
            reel = ""
    visti, presenti = set(), []
    for e in elenco:
        f = e["file"]
        if f in visti or not os.path.exists(f):
            continue
        visti.add(f)
        if reel and not os.path.abspath(f).startswith(reel.rstrip("/") + "/"):
            continue
        presenti.append({**e, "byte": os.path.getsize(f) if os.path.isfile(f) else 0})
    per_cartella = defaultdict(lambda: {"file": 0, "mb": 0.0})
    for e in presenti:
        c = per_cartella[os.path.dirname(e["file"])]
        c["file"] += 1
        c["mb"] = round(c["mb"] + e["byte"] / 1e6, 1)
    non_usati = []
    if reel:
        try:
            non_usati = file_di_lavoro_non_usati(reel)
        except Exception:  # noqa: BLE001 - senza Resolve: solo l'elenco registrato
            non_usati = []
    anteprima = {}
    if reel:
        try:
            anteprima = anteprima_pulizia(nome_timeline)
        except Exception:  # noqa: BLE001
            anteprima = {}
    return {"esito": "ok", "progetto": reel or "tutti", "totale_file": len(presenti),
            # 0.2.17 (REEL 021): l'elenco mostrava 17 render registrati, la pulizia ne ha tolti 83
            "in_claude_da_pulire": anteprima,
            "totale_mb": round(sum(e["byte"] for e in presenti) / 1e6, 1),
            "per_cartella": dict(per_cartella), "file": presenti[:MAX_VOCI_ELENCO],
            "troncato": len(presenti) > MAX_VOCI_ELENCO,
            "non_usati_nel_reel": non_usati[:MAX_VOCI_ELENCO],
            "non_usati_mb": round(sum(e["byte"] for e in non_usati) / 1e6, 1),
            "nota": "Elenco da mostrare a Diego. Si cancella solo col suo via (pulisci_progetto o sposta_nel_cestino). "
                    "'non_usati_nel_reel': file di lavoro fuori da _claude che nessuna timeline usa (overlay vecchi, "
                    "trascrizioni accanto al girato, mix SFX superati)."}


SORGENTI_GRAFICHE = (".comp", ".setting", ".drfx")
# 0.2.19 (7 dic 2026, REEL 028): pulisci_progetto aveva messo nel Cestino anche le trascrizioni e i sorgenti
# delle grafiche (script e testi): per correggere i sottotitoli dopo andava rifatto tutto da capo.
CARTELLE_DA_TENERE = {"trascrizioni", "sorgenti"}
FILE_DA_TENERE = (".trascrizione.json", ".py", ".srt", "_parole.json", "_testo.json")


def _da_tenere_sempre(pf: str, cartella_claude: str) -> bool:
    rel = os.path.relpath(pf, cartella_claude).split(os.sep)
    return any(x.lower() in CARTELLE_DA_TENERE for x in rel[:-1]) or pf.lower().endswith(FILE_DA_TENERE)


CARTELLE_GRAFICHE = {"grafica", "grafiche", "graphics", "grafiche_reel"}
ESTENSIONI_GRAFICHE = (".mov", ".mp4", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".psd")


def _cartella_master(reel: str, f: str) -> bool:
    """Il master finale sta nella radice del reel: mai toccarlo."""
    return os.path.dirname(os.path.abspath(f)) == os.path.abspath(reel) and f.lower().endswith((".mp4", ".mov"))


def file_di_lavoro_non_usati(reel: str) -> list[dict]:
    """29 nov 2026 (REEL 019): elenca_file_creati vedeva solo 4 render di prova; restavano fuori gli overlay
    vecchi caricati in GRAFICHE, i .trascrizione accanto al girato e "SFX/CLAUDE mix v1". Qui si cercano nel
    reel i file di lavoro che NESSUNA timeline del progetto usa:
    - GRAFICHE/* non usati in timeline;
    - *.trascrizione.json / .stato ovunque nel reel;
    - SFX/CLAUDE mix v*/ non usati.
    Mai il girato, la musica in AUDIO, gli SFX originali o il master nella radice."""
    usati = _file_usati_dal_progetto()
    trovati = []

    def aggiungi(f, motivo):
        if os.path.abspath(f) in usati or _cartella_master(reel, f):
            return
        trovati.append({"file": f, "motivo": motivo, "byte": os.path.getsize(f) if os.path.isfile(f) else 0})

    # 0.2.15 (5 dic 2026, REEL 005 Piero Angela): la cartella si chiamava GRAFICA e i file non usati
    # (safe zone) venivano rifiutati da sposta_nel_cestino. Ora qualsiasi cartella GRAFICA/GRAFICHE/GRAPHICS.
    for nome_cart in sorted(os.listdir(reel)) if os.path.isdir(reel) else []:
        graf = os.path.join(reel, nome_cart)
        if not (os.path.isdir(graf) and nome_cart.lower() in CARTELLE_GRAFICHE):
            continue
        for nome in sorted(os.listdir(graf)):
            f = os.path.join(graf, nome)
            if os.path.isfile(f) and nome.lower().endswith(ESTENSIONI_GRAFICHE):
                aggiungi(f, f"grafica in {nome_cart} non usata da nessuna timeline")
    for r, dirs, files in os.walk(reel):
        if os.path.basename(r) == "_claude":
            dirs[:] = []  # _claude si pulisce con pulisci_progetto
            continue
        for nome in files:
            if ".trascrizione." in nome:
                aggiungi(os.path.join(r, nome), "trascrizione accanto al girato (dalla 0.2.10 vanno in _claude)")
    sfx = os.path.join(reel, "SFX")
    if os.path.isdir(sfx):
        for nome in sorted(os.listdir(sfx)):
            d = os.path.join(sfx, nome)
            if os.path.isdir(d) and nome.upper().startswith("CLAUDE MIX"):
                dentro = [os.path.abspath(os.path.join(d, x)) for x in os.listdir(d)]
                if not any(x in usati for x in dentro):
                    trovati.append({"file": d, "motivo": "mix SFX di Claude superato (nessuna clip in timeline)",
                                    "byte": sum(os.path.getsize(x) for x in dentro if os.path.isfile(x))})
    return trovati


def sposta_nel_cestino(file: list[str], conferma_diego: str) -> dict:
    """Cestino del Finder (recuperabile), mai rm. Solo file creati dal toolkit, solo col via di Diego."""
    if not conferma_diego.strip():
        raise ErroreToolkit("Serve il via di Diego: riporta le sue parole in conferma_diego.")
    noti = {e["file"] for e in _json_leggi(os.path.join(CARTELLA, "file_creati.json"), [])}
    estranei = [f for f in file if f not in noti]
    if estranei:
        # 0.2.10: anche i file di lavoro del reel che nessuna timeline usa (stesso elenco di elenca_file_creati)
        try:
            from .operazioni import cartella_reel
            reel = cartella_reel(None)
            ammessi = {e["file"] for e in file_di_lavoro_non_usati(reel)} if reel else set()
            usati = _file_usati_dal_progetto()
        except Exception:  # noqa: BLE001
            ammessi, reel, usati = set(), "", set()
        # 4 dic 2026: gli overlay e i file di prova scritti da Claude in _claude (non registrati) venivano rifiutati
        claude = os.path.join(reel, "_claude") + "/" if reel else None
        estranei = [f for f in estranei if f not in ammessi and not (
            claude and os.path.abspath(f).startswith(claude) and os.path.abspath(f) not in usati)]
    if estranei:
        # 0.2.15: dire PERCHÉ ogni file è bloccato (quale timeline lo usa), invece di un elenco generico
        try:
            dove = _timeline_che_usano(estranei)
        except Exception:  # noqa: BLE001
            dove = {}
        dettaglio = {f: (f"usato in: {', '.join(dove[f])}" if dove.get(f) else
                         "non creato dal toolkit e fuori da _claude/GRAFICA: lo sposta Diego dal Finder")
                     for f in estranei}
        raise ErroreToolkit(f"File bloccati (non li sposto): {dettaglio}")
    spostati = []
    for f in file:
        script = f'tell application "Finder" to delete POSIX file "{f}"'
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode != 0:
            raise ErroreToolkit(f"Cestino fallito per {f}: {r.stderr.strip()}")
        spostati.append(f)
    return {"esito": "ok", "spostati_nel_cestino": spostati}


def _timeline_che_usano(file: list[str]) -> dict[str, list[str]]:
    """Per ogni file, i nomi delle timeline del progetto aperto che lo usano."""
    cerca = {os.path.abspath(f): f for f in file}
    dove: dict[str, list[str]] = {f: [] for f in file}
    p = progetto()
    for i in range(1, (p.GetTimelineCount() or 0) + 1):
        t = p.GetTimelineByIndex(i)
        for tipo in ("video", "audio"):
            for tr in range(1, (t.GetTrackCount(tipo) or 0) + 1):
                for it in t.GetItemListInTrack(tipo, tr) or []:
                    mpi = it.GetMediaPoolItem()
                    f = os.path.abspath(mpi.GetClipProperty("File Path")) if mpi and mpi.GetClipProperty("File Path") else ""
                    if f in cerca and t.GetName() not in dove[cerca[f]]:
                        dove[cerca[f]].append(t.GetName())
    return dove


def _file_usati_dal_progetto() -> set[str]:
    """Percorsi di tutti i file usati nelle timeline del progetto aperto (per non pulire ciò che serve)."""
    usati = set()
    p = progetto()
    for i in range(1, (p.GetTimelineCount() or 0) + 1):
        t = p.GetTimelineByIndex(i)
        for tipo in ("video", "audio"):
            for tr in range(1, (t.GetTrackCount(tipo) or 0) + 1):
                for it in t.GetItemListInTrack(tipo, tr) or []:
                    mpi = it.GetMediaPoolItem()
                    f = mpi.GetClipProperty("File Path") if mpi else ""
                    if f:
                        usati.add(os.path.abspath(f))
    return usati


def clip_media_pool_per_percorso() -> dict:
    """{percorso assoluto: [MediaPoolItem, ...]} di tutto il media pool (cartelle comprese)."""
    out = {}
    pila = [progetto().GetMediaPool().GetRootFolder()]
    while pila:
        c = pila.pop()
        if c is None:
            continue
        for mpi in c.GetClipList() or []:
            try:
                f = mpi.GetClipProperty("File Path") or ""
            except Exception:  # noqa: BLE001
                f = ""
            if f:
                out.setdefault(os.path.abspath(f), []).append(mpi)
        pila.extend(c.GetSubFolderList() or [])
    return out


def _togli_dal_media_pool(percorsi: list[str]) -> list[str]:
    """0.2.17 (6 dic 2026, REEL 021): dopo la pulizia nel media pool restavano le clip dei file spostati nel
    Cestino (overlay vecchi, logo v1), offline, da togliere a mano. Si tolgono quelle che nessuna timeline usa."""
    tolte = []
    try:
        per_percorso = clip_media_pool_per_percorso()
        items = [m for f in percorsi for m in per_percorso.get(os.path.abspath(f), [])]
        nomi = [m.GetName() for m in items]  # 0.2.19: letti PRIMA (dopo DeleteClips davano [null, null])
        if items and progetto().GetMediaPool().DeleteClips(items):
            tolte = nomi
    except Exception:  # noqa: BLE001 - la pulizia dei file resta valida anche se questo passo fallisce
        pass
    return tolte


def anteprima_pulizia(nome_timeline: str | None = None) -> dict:
    """Cosa toglierebbe pulisci_progetto, senza toccare niente (per l'elenco da mostrare a Diego)."""
    from .operazioni import cartella_claude_progetto
    c = cartella_claude_progetto(nome_timeline)
    if not c or not os.path.isdir(c):
        return {"cartella": c, "file": 0, "mb": 0.0, "esempi": []}
    usati = _file_usati_dal_progetto()
    via, byte = [], 0
    for r, _, files in os.walk(c):
        for f in files:
            pf = os.path.abspath(os.path.join(r, f))
            if pf in usati or pf.lower().endswith(SORGENTI_GRAFICHE) or _da_tenere_sempre(pf, c):
                continue
            via.append(os.path.relpath(pf, c))
            byte += os.path.getsize(pf) if os.path.isfile(pf) else 0
    return {"cartella": c, "file": len(via), "mb": round(byte / 1e6, 1), "esempi": sorted(via)[:40]}


def pulisci_progetto(conferma_diego: str, definitivo: bool = False, nome_timeline: str | None = None) -> dict:
    """Pulizia della SOLA cartella <reel>/_claude del progetto aperto (render di prova, frame, sequenze, log).
    29 nov 2026 (REEL 026): sposta_nel_cestino rifiutava i file non registrati (immagini di misura, sequenze PNG
    degli overlay) e la pulizia si faceva a mano dal terminale. Qui: niente fuori da _claude, mai master,
    GRAFICHE, girato o AUDIO, niente file usati in una timeline. Cestino del Finder (recuperabile) di default;
    cancellazione definitiva solo se Diego la chiede (definitivo=True)."""
    import shutil
    from .operazioni import cartella_claude_progetto
    if not conferma_diego.strip():
        raise ErroreToolkit("Serve il via di Diego: riporta le sue parole in conferma_diego.")
    c = cartella_claude_progetto(nome_timeline)
    if not c or os.path.basename(c) != "_claude":
        raise ErroreToolkit("Non trovo la cartella _claude del progetto aperto: non pulisco niente.")
    radice = regole().get("cartella_progetti", "").rstrip("/") + "/"
    if not os.path.abspath(c).startswith(radice):
        raise ErroreToolkit(f"{c} non è dentro {radice}: non pulisco niente.")
    if not os.path.isdir(c):
        return {"esito": "ok", "cartella": c, "file": 0, "mb_liberati": 0.0, "nota": "Già pulita: _claude non c'è."}
    usati = _file_usati_dal_progetto()
    da_togliere, tenuti, byte = [], [], 0
    for r, _, files in os.walk(c):
        for f in files:
            pf = os.path.abspath(os.path.join(r, f))
            # 4 dic 2026 (TruccaBimbi): un solo file usato (logo, raffica, overlay) bloccava TUTTA la pulizia e
            # Diego ha dovuto aspettare la pulizia a mano. Ora i file usati e i sorgenti delle grafiche
            # (.comp/.setting/.drfx) restano, il resto va via.
            if pf in usati or pf.lower().endswith(SORGENTI_GRAFICHE) or _da_tenere_sempre(pf, c):
                tenuti.append(pf)
                continue
            da_togliere.append(pf)
            byte += os.path.getsize(pf) if os.path.isfile(pf) else 0
    if not da_togliere:
        return {"esito": "ok", "cartella": c, "file": 0, "mb_liberati": 0.0, "tenuti_perche_usati": len(tenuti),
                "nota": "Niente da togliere: in _claude restano solo file usati dalle timeline."}
    if definitivo:
        for f in da_togliere:
            os.remove(f)
        modo = "cancellati definitivamente"
    else:
        for i in range(0, len(da_togliere), 200):
            blocco = da_togliere[i:i + 200]
            elenco = ", ".join(f'POSIX file "{f}"' for f in blocco)
            r = subprocess.run(["osascript", "-e", f'tell application "Finder" to delete {{{elenco}}}'],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise ErroreToolkit(f"Cestino fallito: {r.stderr.strip()}")
        modo = "spostati nel Cestino (recuperabili finché non lo svuoti)"
    rimasti = [f for f in da_togliere if os.path.exists(f)]
    for r, dirs, files in os.walk(c, topdown=False):  # cartelle rimaste vuote (anche _claude se vuota)
        if not os.listdir(r):
            os.rmdir(r)
    mancano_usati = [f for f in tenuti if f in usati and not os.path.exists(f)]
    if rimasti or mancano_usati:
        raise ErroreToolkit(f"Pulizia incompleta: ancora presenti {rimasti[:5]}, usati spariti {mancano_usati[:5]}.")
    tolte_media_pool = _togli_dal_media_pool(da_togliere)
    return {"esito": "ok", "cartella": c, "modo": modo, "file": len(da_togliere),
            "mb_liberati": round(byte / 1e6, 1), "tenuti_perche_usati": len(tenuti),
            "tenuti": [os.path.relpath(f, c) for f in tenuti][:50],
            "clip_tolte_dal_media_pool": tolte_media_pool}


# ---------------------------------------------------------------- archivio asset e salvataggio

def importa_asset(percorsi: list[str], cartella_media_pool: str = "") -> dict:
    ammesse = [regole()["archivio_asset"], regole().get("cartella_progetti", "")]
    ammesse = [a.rstrip("/") + "/" for a in ammesse if a]
    fuori = [p for p in percorsi if not any(os.path.abspath(p).startswith(a) for a in ammesse)]
    if fuori:
        raise ErroreToolkit(f"Si importa solo da {ammesse} (archivio asset o cartelle dei progetti). Fuori: {fuori}")
    mancanti = [p for p in percorsi if not os.path.exists(p)]
    if mancanti:
        raise ErroreToolkit(f"File non trovati (Diego li ha già scaricati?): {mancanti}")
    # 0.2.17 (6 dic 2026, REEL 021): l'overlay dei sottotitoli corretto, riscritto con lo STESSO nome, in
    # Resolve mostrava ancora la versione vecchia (cache). Un file già nel media pool non si reimporta: la
    # nuova versione va salvata con un nome nuovo (_v2, _C2) e messa in timeline con sostituisci_clip.
    gia = [p_ for p_ in percorsi if os.path.abspath(p_) in clip_media_pool_per_percorso()]
    if gia:
        raise ErroreToolkit(f"Già nel media pool: {gia}. Se il file è stato riscritto, Resolve mostra la versione "
                            "vecchia: salva la nuova con un nome nuovo (es. _v2) e usa sostituisci_clip.")
    percorsi, convertiti = prepara_per_resolve(percorsi)
    gia = [p_ for p_ in percorsi if os.path.abspath(p_) in clip_media_pool_per_percorso()]
    if gia:
        raise ErroreToolkit(f"Già nel media pool: {gia}. Salva la nuova versione con un nome nuovo e usa sostituisci_clip.")
    mp = progetto().GetMediaPool()
    if cartella_media_pool:
        radice = mp.GetRootFolder()
        dest = next((f for f in radice.GetSubFolderList() or [] if f.GetName() == cartella_media_pool), None)
        dest = dest or mp.AddSubFolder(radice, cartella_media_pool)
        mp.SetCurrentFolder(dest)
    clip = mp.ImportMedia(percorsi) or []
    out = {"esito": "ok" if len(clip) == len(percorsi) else "parziale",
           "importate": [c.GetName() for c in clip], "richieste": len(percorsi)}
    if convertiti:
        out["convertiti_in_prores"] = convertiti
    return out


CODEC_VIDEO_OK = {"h264", "hevc", "prores", "dnxhd", "mjpeg"}
ESTENSIONI_VIDEO = (".mov", ".mp4", ".m4v", ".mxf", ".avi", ".mkv", ".webm")


def prepara_per_resolve(percorsi: list[str]) -> tuple[list[str], list[dict]]:
    """0.2.19 (7 dic 2026, Disneyland): il render si è fermato due volte con "Error decoding full resolution
    media for MG_logo_natale_A_v1.mov". Prima di importare, ogni video corto (overlay, logo, grafica) si decodifica
    per intero; se il codec non è tra quelli che Resolve legge bene o la decodifica dà errori, si converte in
    ProRes (4444 con alfa se c'è trasparenza, altrimenti 422 HQ) accanto all'originale e si importa quello."""
    from . import audio
    pronti, convertiti = [], []
    for p_ in percorsi:
        if not p_.lower().endswith(ESTENSIONI_VIDEO):
            pronti.append(p_)
            continue
        try:
            f = audio.formato(p_)
        except Exception:  # noqa: BLE001
            f = {}
        codec = (f.get("codec_video") or "").lower()
        if not codec:
            pronti.append(p_)
            continue
        errori = ""
        if (f.get("durata_s") or 0) <= 60:
            r = subprocess.run([audio._ffmpeg(), "-v", "error", "-xerror", "-i", p_, "-map", "0:v:0", "-f", "null", "-"],
                               capture_output=True, text=True, timeout=600)
            errori = (r.stderr or "").strip() if r.returncode != 0 or r.stderr.strip() else ""
        if codec in CODEC_VIDEO_OK and not errori:
            pronti.append(p_)
            continue
        alfa = any(x in (f.get("pix_fmt") or "") for x in ("rgba", "argb", "bgra", "yuva", "gbrap", "ya"))
        uscita = os.path.splitext(p_)[0] + "_prores.mov"
        if os.path.exists(uscita):
            raise ErroreToolkit(f"{os.path.basename(p_)} va convertito ma {os.path.basename(uscita)} esiste già: "
                                "usare quello o un nome nuovo.")
        cmd = [audio._ffmpeg(), "-y", "-v", "error", "-i", p_, "-c:v", "prores_ks",
               "-profile:v", "4444" if alfa else "3", "-pix_fmt", "yuva444p10le" if alfa else "yuv422p10le",
               "-c:a", "pcm_s24le", uscita]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0 or not os.path.exists(uscita):
            raise ErroreToolkit(f"{os.path.basename(p_)} non si legge bene ({codec}; {errori[:200]}) e la conversione "
                                f"in ProRes è fallita: {r.stderr[-300:]}")
        registra_file(uscita, "overlay convertito in ProRes per Resolve")
        convertiti.append({"originale": p_, "importato": uscita, "codec_originale": codec,
                           "motivo": errori[:200] or f"codec {codec} non affidabile in Resolve", "alfa": alfa})
        pronti.append(uscita)
    return pronti, convertiti


def salva_progetto(nome_deciso_da_diego: str) -> dict:
    p = progetto()
    if p.GetName() in ("Untitled Project", "Progetto senza titolo"):
        raise ErroreToolkit("Progetto mai salvato: il primo salvataggio con nome e cartella lo fa Diego in Resolve.")
    if nome_deciso_da_diego != p.GetName():
        raise ErroreToolkit(f"Il progetto aperto è '{p.GetName()}', non '{nome_deciso_da_diego}'. Non salvo.")
    from .connessione import resolve
    ok = resolve().GetProjectManager().SaveProject()
    out = {"esito": "ok" if ok else "bloccato", "progetto": p.GetName()}
    if ok:
        out["passaggio_automatico"] = _passaggio_automatico()
    return out


def _passaggio_automatico() -> str:
    """29 nov 2026 (REEL 019): leggi_passaggio era vuoto perché nessuno aveva chiamato scrivi_passaggio. A ogni
    salvataggio si aggiunge una voce automatica (timeline corrente, impronta, cancelli color/audio). Le voci
    scritte a mano con scrivi_passaggio restano quelle importanti."""
    try:
        from .stato import fotografia
        foto = fotografia(None)
        audio_reg = stato_audio()
        voce = {"ora": time.strftime("%Y-%m-%d %H:%M"), "fase": "salvataggio automatico",
                "fatto": [f"progetto salvato, timeline {foto['timeline']} con {foto['numero_clip']} clip"],
                "verificato": [], "non_verificato": [],
                "manca": [] if audio_reg else ["misure audio per traccia non registrate (misura_tracce_audio)"],
                "impronta_timeline": foto["impronta"], "automatico": True}
        path = _file_progetto("passaggi")
        storia = _json_leggi(path, [])
        storia.append(voce)
        _json_scrivi(path, storia[-100:])
        return path
    except Exception as e:  # noqa: BLE001 - il salvataggio vale comunque
        return f"non scritto: {e}"


MARCHI_COPIA = ("BACKUP ", "_archived_v", "_MISURA_AUDIO_")


def elimina_timeline_copie(nomi: list[str], conferma_diego: str) -> dict:
    """29 nov 2026 (REEL 019): le copie create dai comandi (BACKUP nn, *_archived_vNN, copie di misura) restavano
    nel progetto e per cancellarle serviva l'MCP generico con conferme di sicurezza. Qui si cancellano SOLO
    timeline con quei nomi, mai la timeline corrente, solo col via di Diego. È definitivo (in Resolve si
    annulla solo con cmd+Z subito dopo)."""
    if not conferma_diego.strip():
        raise ErroreToolkit("Serve il via di Diego: riporta le sue parole in conferma_diego.")
    p = progetto()
    corrente = p.GetCurrentTimeline()
    nome_corrente = corrente.GetName() if corrente else ""
    rifiutate = [n for n in nomi if not any(m in n for m in MARCHI_COPIA)]
    if rifiutate:
        raise ErroreToolkit(f"Cancello solo copie (BACKUP, _archived_v, _MISURA_AUDIO_). Non sono copie: {rifiutate}")
    if nome_corrente in nomi:
        raise ErroreToolkit(f"'{nome_corrente}' è la timeline corrente: non la cancello.")
    trovate, mancanti = [], []
    tutte = [p.GetTimelineByIndex(i) for i in range(1, (p.GetTimelineCount() or 0) + 1)]
    for n in nomi:
        t = [x for x in tutte if x and x.GetName() == n]
        if len(t) != 1:
            mancanti.append(n)
        else:
            trovate.append(t[0])
    if mancanti:
        raise ErroreToolkit(f"Timeline non trovate (o con nome doppio): {mancanti}. Usa elenca_timeline.")
    prima = p.GetTimelineCount()
    if not p.GetMediaPool().DeleteTimelines(trovate):
        raise ErroreToolkit("Resolve ha rifiutato la cancellazione delle timeline.")
    dopo = p.GetTimelineCount()
    if prima - dopo != len(trovate):
        raise ErroreToolkit(f"Cancellate {prima - dopo} timeline su {len(trovate)}: controllare in Resolve.")
    return {"esito": "ok", "cancellate": nomi, "timeline_rimaste": dopo, "corrente": nome_corrente}


# ---------------------------------------------------------------- stili usati ("ogni reel è nuovo")

def registra_stile(cliente: str, reel: str, sottotitoli: str, effetti: list[str], transizioni: list[str]) -> dict:
    path = os.path.join(CARTELLA, "stili_usati.json")
    elenco = _json_leggi(path, [])
    elenco.append({"ora": time.strftime("%Y-%m-%d"), "cliente": cliente, "reel": reel,
                   "sottotitoli": sottotitoli, "effetti": effetti, "transizioni": transizioni})
    _json_scrivi(path, elenco)
    return {"esito": "ok", "reel_registrati": len(elenco)}


def _parole(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-zà-ù0-9]+", s.lower()) if len(w) > 2}


def controlla_novita(sottotitoli: str, effetti: list[str], transizioni: list[str], soglia: float = 0.6) -> dict:
    """Avvisa se la proposta somiglia troppo a un reel già fatto (stesso stile riciclato)."""
    proposta = _parole(sottotitoli) | {e.lower() for e in effetti + transizioni}
    simili = []
    for r in _json_leggi(os.path.join(CARTELLA, "stili_usati.json"), []):
        passato = _parole(r["sottotitoli"]) | {e.lower() for e in r["effetti"] + r["transizioni"]}
        if not proposta or not passato:
            continue
        j = len(proposta & passato) / len(proposta | passato)
        if j >= soglia:
            simili.append({"reel": r["reel"], "cliente": r["cliente"], "somiglianza": round(j, 2)})
    return {"esito": "ok" if not simili else "troppo_simile", "simili": simili,
            "regola": "ogni reel è un lavoro nuovo: grafiche, animazioni, transizioni e sottotitoli pensati da zero"}


# ---------------------------------------------------------------- cancello audio

def registra_misure_audio(voce_lufs: float, musica_lufs: float | None, sfx_lufs: float | None,
                          fonte: str, voce_pulita: bool) -> dict:
    """Numeri letti sul Loudness Meter Fairlight (Absolute Scale), traccia per traccia in solo."""
    path = _file_progetto("audio")
    dati = {"ora": time.strftime("%Y-%m-%d %H:%M"), "voce_lufs": voce_lufs, "musica_lufs": musica_lufs,
            "sfx_lufs": sfx_lufs, "fonte": fonte, "voce_pulita": voce_pulita}
    _json_scrivi(path, dati)
    return {"esito": "ok", **dati}


def stato_audio() -> dict:
    return _json_leggi(_file_progetto("audio"), {})


def chiudi_audio(misura_mix_file: dict) -> dict:
    """misura_mix_file = risultato di misura_loudness sul render audio della timeline attuale."""
    a = regole()["audio"]
    tracce = stato_audio()
    problemi = []
    if not tracce:
        problemi.append("Mancano le misure traccia per traccia dal Loudness Meter Fairlight.")
    elif not tracce.get("voce_pulita"):
        problemi.append("Voce non ancora pulita (Voice Isolation / Audio Assistant) prima della base.")
    l, tp = misura_mix_file.get("lufs_integrati"), misura_mix_file.get("true_peak_dbtp")
    if l is None or abs(l - a["lufs_obiettivo"]) > a["tolleranza_lufs"]:
        problemi.append(f"Mix a {l} LUFS, obiettivo {a['lufs_obiettivo']} ±{a['tolleranza_lufs']}.")
    if tp is None or tp > a["true_peak_max"]:
        problemi.append(f"True peak {tp} dBTP, massimo {a['true_peak_max']}.")
    out = {"esito": "ok" if not problemi else "aperto", "problemi": problemi, "tracce": tracce, "mix": misura_mix_file}
    if not tracce:
        out["come_chiudere"] = ("misura_tracce_audio({'voce': [1], 'musica': [2], 'sfx': [3, 4]}) misura e registra "
                                "da sola voce, musica e SFX su copie della timeline (niente lettura a mano in Fairlight)")
    if l is not None and (abs(l - a["lufs_obiettivo"]) > a["tolleranza_lufs"] or (tp is not None and tp > a["true_peak_max"])):
        from .misure_audio import suggerisci_limiter
        out["suggerimento_master"] = suggerisci_limiter(misura_mix_file)
    return out


# ---------------------------------------------------------------- skill caricate (protocollo §1)

FILE_SKILL = "skill_caricate.json"


def registra_skill_caricate(skill: list[str]) -> dict:
    """0.2.17 (6 dic 2026, REEL 021: "verifica che stiamo usando tutti i plugin e le metodologie"): dopo la
    compattazione della chat molte skill del protocollo non erano più caricate e nessuno se ne accorgeva.
    Si registra cosa è stato caricato davvero; render_sicuro e controllo_consegna riportano le mancanti."""
    try:
        nome = progetto().GetName()
    except Exception:  # noqa: BLE001
        nome = "senza_progetto"
    norm = sorted({x.split(":")[-1].strip() for x in skill if x.strip()})
    d = _json_leggi(os.path.join(CARTELLA, FILE_SKILL), {})
    d[nome] = {"ora": time.strftime("%Y-%m-%d %H:%M"), "skill": norm}
    _json_scrivi(os.path.join(CARTELLA, FILE_SKILL), d)
    mancanti = skill_mancanti(nome)
    return {"esito": "ok" if not mancanti else "incompleto", "progetto": nome, "registrate": norm,
            "mancanti": mancanti}


def skill_mancanti(nome_progetto: str | None = None) -> list[str]:
    if nome_progetto is None:
        try:
            nome_progetto = progetto().GetName()
        except Exception:  # noqa: BLE001
            return []
    reg = _json_leggi(os.path.join(CARTELLA, FILE_SKILL), {}).get(nome_progetto, {}).get("skill", [])
    return [x for x in regole()["skill_avvio"] if x not in reg]
