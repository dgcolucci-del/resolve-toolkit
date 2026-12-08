"""Overlay in codice (sottotitoli, date, card) da sequenze PNG con alfa a ProRes 4444, sul Mac, in background.

29 nov 2026 (REEL 026): sottotitoli e date fatti in codice sono arrivati in Resolve dopo un archivio spezzato in
4 parti e una codifica lanciata a mano aggirando il limite di 10 s degli script. Qui la codifica parte in
background (ffmpeg ProRes 4444, yuva444p10le), si controlla con stato_overlay e si importa solo se il file ha
alfa, il numero di frame giusto e gli fps chiesti.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import uuid

from . import audio
from .connessione import ErroreToolkit
from .regole import regole

CARTELLA = os.path.expanduser("~/Library/Application Support/ResolveToolkit")


def _file_jobs() -> str:
    return os.path.join(CARTELLA, "overlay_jobs.json")


def _leggi_jobs() -> dict:
    try:
        with open(_file_jobs()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _scrivi_jobs(d: dict) -> None:
    os.makedirs(CARTELLA, exist_ok=True)
    with open(_file_jobs(), "w") as f:
        json.dump(d, f)


def analizza_sequenza(cartella_png: str) -> dict:
    """Sequenza nome_00000.png ... continua, tutte RGBA. Ritorna prefisso, cifre, primo frame e numero."""
    if not os.path.isdir(cartella_png):
        raise ErroreToolkit(f"Cartella non trovata: {cartella_png}")
    numerati = {}
    for f in os.listdir(cartella_png):
        m = re.match(r"^(.*?)(\d+)\.png$", f, re.IGNORECASE)
        if m:
            numerati.setdefault((m.group(1), len(m.group(2))), []).append(int(m.group(2)))
    if not numerati:
        raise ErroreToolkit(f"Nessun PNG numerato in {cartella_png} (atteso nome_00000.png).")
    if len(numerati) > 1:
        raise ErroreToolkit(f"Più sequenze nella stessa cartella: {sorted(k[0] for k in numerati)}. Una per cartella.")
    (prefisso, cifre), numeri = next(iter(numerati.items()))
    numeri.sort()
    buchi = [n for n in range(numeri[0], numeri[-1] + 1) if n not in set(numeri)]
    if buchi:
        raise ErroreToolkit(f"Sequenza con frame mancanti: {buchi[:10]}{'…' if len(buchi) > 10 else ''}")
    from PIL import Image
    primo = os.path.join(cartella_png, f"{prefisso}{numeri[0]:0{cifre}d}.png")
    with Image.open(primo) as im:
        if im.mode not in ("RGBA", "LA"):
            raise ErroreToolkit(f"{os.path.basename(primo)} è {im.mode}: senza canale alfa l'overlay coprirebbe il girato.")
        dimensioni = im.size
    return {"prefisso": prefisso, "cifre": cifre, "inizio": numeri[0], "frame": len(numeri),
            "dimensioni": list(dimensioni)}


def codifica_overlay(cartella_png: str, nome_file: str, fps: float = 25.0, cartella_uscita: str = "") -> dict:
    """Avvia la codifica in background e risponde subito con job_id; poi stato_overlay(job_id)."""
    seq = analizza_sequenza(cartella_png)
    radice = regole().get("cartella_progetti", "").rstrip("/") + "/"
    cartella_uscita = cartella_uscita or os.path.join(_radice_reel(cartella_png), "GRAFICHE")
    if not os.path.abspath(cartella_uscita).startswith(radice):
        raise ErroreToolkit(f"L'overlay va dentro {radice} (cartella del progetto), non in {cartella_uscita}.")
    os.makedirs(cartella_uscita, exist_ok=True)
    nome = nome_file if nome_file.lower().endswith(".mov") else nome_file + ".mov"
    uscita = os.path.join(cartella_uscita, nome)
    if os.path.exists(uscita):
        raise ErroreToolkit(f"{uscita} esiste già: scegli un nome nuovo (es. _v2), non sovrascrivo un overlay in uso.")
    job = uuid.uuid4().hex[:12]
    log = os.path.join(CARTELLA, f"overlay_{job}.log")
    fatto = os.path.join(CARTELLA, f"overlay_{job}.done")
    os.makedirs(CARTELLA, exist_ok=True)
    schema = os.path.join(cartella_png, f"{seq['prefisso']}%0{seq['cifre']}d.png")
    cmd = [audio._ffmpeg(), "-y", "-v", "error", "-framerate", str(fps), "-start_number", str(seq["inizio"]),
           "-i", schema, "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
           "-vendor", "apl0", uscita]
    shell = " ".join(_q(c) for c in cmd) + f" 2> {_q(log)}; echo $? > {_q(fatto)}"
    subprocess.Popen(["/bin/bash", "-c", shell], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    jobs = _leggi_jobs()
    jobs[job] = {"uscita": uscita, "frame": seq["frame"], "fps": fps, "dimensioni": seq["dimensioni"],
                 "log": log, "fatto": fatto, "avviato": time.time()}
    _scrivi_jobs(jobs)
    return {"esito": "in_corso", "job_id": job, "uscita": uscita, "frame": seq["frame"],
            "prossimo_passo": "stato_overlay(job_id) tra 1-3 minuti (1080x1920, circa 50 s di overlay: ~3-4 min)"}


def _radice_reel(cartella_png: str) -> str:
    """<reel> se la sequenza è dentro <reel>/_claude/..., altrimenti la cartella che contiene la sequenza."""
    parti = os.path.abspath(cartella_png).split(os.sep)
    if "_claude" in parti:
        return os.sep.join(parti[:parti.index("_claude")])
    return os.path.dirname(os.path.abspath(cartella_png))


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


def stato_overlay(job_id: str, importa: bool = False, cartella_media_pool: str = "") -> dict:
    """Codifica finita? Se sì controlla alfa, frame e fps; con importa=True la mette nel media pool."""
    info = _leggi_jobs().get(job_id)
    if not info:
        raise ErroreToolkit(f"Job overlay {job_id} non avviato dal toolkit.")
    if not os.path.exists(info["fatto"]):
        dim = os.path.getsize(info["uscita"]) if os.path.exists(info["uscita"]) else 0
        return {"esito": "in_corso", "job_id": job_id, "mb_scritti": round(dim / 1e6, 1),
                "da_s": round(time.time() - info["avviato"])}
    codice = open(info["fatto"]).read().strip()
    errori = open(info["log"]).read().strip() if os.path.exists(info["log"]) else ""
    if codice != "0" or not os.path.exists(info["uscita"]):
        raise ErroreToolkit(f"Codifica fallita (codice {codice}): {errori[:300]}")
    f = audio.formato(info["uscita"])
    problemi = []
    if "a" not in (f.get("pix_fmt") or "").replace("yuv", ""):
        problemi.append(f"niente alfa (pix_fmt {f.get('pix_fmt')})")
    if info.get("frame") and f.get("frame_video") is not None and f["frame_video"] != info["frame"]:
        problemi.append(f"frame {f['frame_video']} invece di {info['frame']}")
    if f.get("fps") and abs(f["fps"] - float(info["fps"])) > 0.01:
        problemi.append(f"fps {f['fps']} invece di {info['fps']}")
    if f.get("larghezza") and [f["larghezza"], f["altezza"]] != info["dimensioni"]:
        problemi.append(f"dimensioni {f['larghezza']}x{f['altezza']} invece di {info['dimensioni']}")
    if problemi:
        return {"esito": "da_correggere", "file": info["uscita"], "problemi": problemi, "formato": f}
    out = {"esito": "ok", "file": info["uscita"], "formato": f,
           "prossimo_passo": "inserisci_clip su una traccia sopra il girato (posizione 0 = inizio timeline)"}
    if importa:
        from .lavoro import importa_asset
        out["import"] = importa_asset([info["uscita"]], cartella_media_pool)
        sost = info.get("sostituisci")
        if sost and sost.get("id_clip") and out["import"].get("importate"):
            # 0.2.19: rigenera_overlay -> importa -> sostituisci in un passo (stessa traccia, posizione e grade)
            from .operazioni import sostituisci_clip
            from .stato import fotografia
            nt = sost.get("nome_timeline")
            out["sostituzione"] = sostituisci_clip(fotografia(nt)["impronta"], sost["id_clip"],
                                                   out["import"]["importate"][0], nome_timeline=nt)
            out["prossimo_passo"] = "render_di_prova (leggera) sul tratto e guardare il provino"
    return out
