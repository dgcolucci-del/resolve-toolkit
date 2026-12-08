"""Voce dalla timeline, testo corretto e grafiche rigenerate sul Mac (0.2.19).

Dai registri del 4-8 dic 2026:
- 14 trascrizioni sono passate da un render fatto a mano + audio estratto a mano (circa 50 min di attese);
- correggere i sottotitoli voleva dire modificare a mano lo script e rigenerare l'overlay nel cloud (i
  processi lunghi su device_bash muoiono), poi passare un file grande verso il Mac con un ripiego;
- 11 grafiche (sottotitoli e loghi) rifatte e reimportate in 4 giorni.

Percorso unico qui:
1) trascrivi_timeline: voce presa dalla timeline (copia con le sole tracce voce, render leggero, WAV) -> whisper;
2) correggi_parole: il testo giusto (di Diego o dal video) si allinea ai tempi di whisper;
3) rigenera_overlay: lo script della grafica (salvato in <reel>/_claude/sorgenti) gira SUL MAC, già alla
   risoluzione del master, in background; poi stato_overlay controlla alfa/dimensioni/fps, importa (con nome
   nuovo, niente cache) e sostituisce la clip in timeline. Nessun file grande da spostare.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
import time
import uuid

from . import overlay
from .connessione import ErroreToolkit, progetto, trova_timeline
from .lavoro import CARTELLA, registra_file
from .regole import regole

PREFISSO_VOCE = "_VOCE_TRASCRIZIONE_"


def _file_stati() -> str:
    return os.path.join(CARTELLA, "trascrizioni_timeline.json")


def _leggi(path: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _scrivi(path: str, d: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(d, f, indent=1)


# ---------------------------------------------------------------- 1) voce dalla timeline

def trascrivi_timeline(nome_timeline: str | None = None, tracce_voce: list[int] | None = None,
                       testo_corretto: str = "", job_id: str = "") -> dict:
    """Trascrive la VOCE della timeline così com'è montata, senza render e estrazioni a mano.
    Prima chiamata: copia temporanea della timeline con le sole tracce voce (default [1]) e video spento,
    render leggero con audio PCM, WAV in <reel>/_claude/trascrizioni/<timeline>_voce.wav, poi whisper in coda.
    Richiamare con job_id finché esito "ok": allora c'è il testo con i tempi parola. Con testo_corretto, a
    trascrizione finita le parole vengono corrette e allineate (correggi_parole) e si ottiene il file parole
    da passare a rigenera_overlay. La timeline di Diego non viene toccata."""
    from . import montaggio
    from .misure_audio import _copia_per_misura
    from .operazioni import _render, cartella_claude_progetto, stato_render
    stati = _leggi(_file_stati())
    if job_id:
        st = stati.get(job_id)
        if not st:
            raise ErroreToolkit(f"Trascrizione {job_id} non avviata da trascrivi_timeline.")
    else:
        p = progetto()
        originale = trova_timeline(nome_timeline)
        if p.IsRenderingInProgress():
            raise ErroreToolkit("C'è già un render in corso: aspetta che finisca.")
        tracce = tracce_voce or [1]
        n_audio = originale.GetTrackCount("audio") or 0
        fuori = [n for n in tracce if not 1 <= n <= n_audio]
        if fuori:
            raise ErroreToolkit(f"Tracce voce {fuori} inesistenti (la timeline ha {n_audio} tracce audio).")
        c = cartella_claude_progetto(originale.GetName())
        if not c:
            raise ErroreToolkit("Non ricavo la cartella del reel dai file della timeline.")
        cartella = os.path.join(c, "trascrizioni")
        os.makedirs(cartella, exist_ok=True)
        job_id = time.strftime("%Y%m%d-%H%M%S")
        nome_copia = f"{PREFISSO_VOCE}{job_id}"
        nome_wav = re.sub(r"[^\w.-]+", "_", originale.GetName()) + f"_voce_{job_id}"
        _copia_per_misura(p, originale, nome_copia, tracce)
        try:
            r = _render(cartella, nome_wav, "", 3000, None, None, True, nome_copia)
        except Exception:
            p.DeleteAllRenderJobs()
            _cancella_copie_voce(p, nome_copia, originale.GetName())
            raise
        st = {"timeline": originale.GetName(), "copia": nome_copia, "cartella": cartella, "nome_wav": nome_wav,
              "render": r, "testo_corretto": testo_corretto, "tracce": tracce, "avvio": time.time()}
        stati[job_id] = st
        _scrivi(_file_stati(), stati)
    # render
    r = st.get("render") or {}
    if r.get("esito") == "in_corso":
        r = stato_render(r["job_id"])
        st["render"] = r
        _scrivi(_file_stati(), stati)
        if r.get("esito") == "in_corso":
            return {"esito": "in_corso", "fase": "render della voce", "job_id": job_id,
                    "percentuale": r.get("percentuale"),
                    "prossimo_passo": "trascrivi_timeline(job_id=...) tra 20-30 s"}
    if not st.get("copia_tolta"):
        _cancella_copie_voce(progetto(), st["copia"], st["timeline"])
        st["copia_tolta"] = True
        _scrivi(_file_stati(), stati)
    wav = r.get("file")
    if not wav or not os.path.exists(wav):
        raise ErroreToolkit(f"Render della voce senza WAV: {r}")
    registra_file(wav, "voce della timeline per trascrizione")
    t = montaggio.trascrivi(wav)
    if t.get("esito") in ("in_corso", "in_coda"):
        return {**t, "fase": "trascrizione", "job_id": job_id, "wav": wav,
                "prossimo_passo": "trascrivi_timeline(job_id=...) tra 20-30 s (la coda avanza da sola)"}
    out = {**t, "job_id": job_id, "wav": wav, "timeline": st["timeline"],
           "tempi": "secondi dall'inizio della timeline"}
    if st.get("testo_corretto"):
        out["correzione"] = correggi_parole(t["json"], st["testo_corretto"])
    return out


def _cancella_copie_voce(p, nome_copia: str, originale: str) -> None:
    from .misure_audio import _cancella_copie
    _cancella_copie(p, [nome_copia], originale, prefisso=PREFISSO_VOCE)


# ---------------------------------------------------------------- 2) testo corretto sui tempi

_PUNT = re.compile(r"[^\w']+", re.UNICODE)


def _norm(w: str) -> str:
    return _PUNT.sub("", w.lower())


def allinea_testo(parole: list[dict], testo_corretto: str) -> tuple[list[dict], dict]:
    """Le parole del testo corretto prendono i tempi delle parole di whisper (difflib sulle forme normalizzate).
    Parole sostituite: tempi della parola sostituita (divisi se una diventa più); parole aggiunte: tempo preso dai
    vicini; parole tolte: spariscono. Ritorna (parole corrette, riepilogo)."""
    nuove = [w for w in testo_corretto.split() if w.strip()]
    if not parole:
        raise ErroreToolkit("Nessuna parola con i tempi da allineare.")
    if not nuove:
        raise ErroreToolkit("Testo corretto vuoto.")
    a = [_norm(p["testo"]) for p in parole]
    b = [_norm(w) for w in nuove]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out, cambi = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                out.append({"testo": nuove[j1 + k], "inizio_s": parole[i1 + k]["inizio_s"],
                            "fine_s": parole[i1 + k]["fine_s"]})
        elif op in ("replace", "insert"):
            if op == "replace":
                ini, fin = parole[i1]["inizio_s"], parole[i2 - 1]["fine_s"]
            else:
                ini = parole[i1 - 1]["fine_s"] if i1 > 0 else parole[0]["inizio_s"]
                fin = parole[i1]["inizio_s"] if i1 < len(parole) else ini + 0.3 * (j2 - j1)
                if fin <= ini:
                    fin = ini + 0.2 * (j2 - j1)
            pezzi = nuove[j1:j2]
            lettere = [max(1, len(_norm(w))) for w in pezzi]
            tot = sum(lettere)
            cur = ini
            for w, n in zip(pezzi, lettere):
                d = (fin - ini) * n / tot
                out.append({"testo": w, "inizio_s": round(cur, 3), "fine_s": round(cur + d, 3)})
                cur += d
            cambi.append({"era": " ".join(p["testo"] for p in parole[i1:i2]), "ora": " ".join(pezzi),
                          "da_s": round(ini, 3)})
        elif op == "delete":
            cambi.append({"era": " ".join(p["testo"] for p in parole[i1:i2]), "ora": "", "da_s": parole[i1]["inizio_s"]})
    return out, {"cambi": cambi, "parole_prima": len(parole), "parole_dopo": len(out),
                 "uguali_pct": round(100 * sm.ratio(), 1)}


def correggi_parole(file_trascrizione: str, testo_corretto: str, cartella_uscita: str = "") -> dict:
    """Testo giusto (dettato da Diego o letto nel video: MAI inventato) allineato ai tempi della trascrizione.
    file_trascrizione: .trascrizione.json di trascrivi/trascrivi_timeline, oppure un file parole di una
    correzione precedente. Scrive <reel>/_claude/sorgenti/<nome>_parole_vN.json ({"parole": [...]}) da passare a
    rigenera_overlay. Riporta ogni cambio fatto, da far vedere a Diego."""
    from .montaggio import _leggi_trascrizione
    if not os.path.isfile(file_trascrizione):
        raise ErroreToolkit(f"Non trovo {file_trascrizione}.")
    with open(file_trascrizione) as f:
        d = json.load(f)
    if "parole" in d:
        parole = d["parole"]
    elif file_trascrizione.endswith(".trascrizione.json"):
        parole = _leggi_trascrizione(file_trascrizione[:-len(".json")])["parole"]
    else:
        raise ErroreToolkit(f"{file_trascrizione}: formato sconosciuto (né trascrizione né file parole).")
    corrette, riepilogo = allinea_testo(parole, testo_corretto)
    if riepilogo["uguali_pct"] < 40:
        raise ErroreToolkit(f"Il testo corretto somiglia solo al {riepilogo['uguali_pct']}% della trascrizione: "
                            "è il testo di un'altra timeline? Niente scritto.")
    parti = os.path.abspath(file_trascrizione).split(os.sep)
    if not cartella_uscita:
        cartella_uscita = (os.path.join(os.sep.join(parti[:parti.index("_claude") + 1]), "sorgenti")
                           if "_claude" in parti else os.path.dirname(file_trascrizione))
    os.makedirs(cartella_uscita, exist_ok=True)
    base = re.sub(r"(\.trascrizione)?(_parole_v\d+)?\.json$", "", os.path.basename(file_trascrizione))
    k = 1
    while os.path.exists(os.path.join(cartella_uscita, f"{base}_parole_v{k}.json")):
        k += 1
    uscita = os.path.join(cartella_uscita, f"{base}_parole_v{k}.json")
    with open(uscita, "w") as f:
        json.dump({"parole": corrette, "testo": " ".join(w["testo"] for w in corrette),
                   "da": file_trascrizione, "cambi": riepilogo["cambi"]}, f, ensure_ascii=False, indent=1)
    return {"esito": "ok", "file_parole": uscita, **riepilogo,
            "prossimo_passo": "far vedere i cambi a Diego, poi rigenera_overlay(script, file_parole=...)"}


# ---------------------------------------------------------------- 3) grafica rigenerata sul Mac

def _prossima_versione(cartella: str, nome: str) -> str:
    base = re.sub(r"_v\d+$", "", os.path.splitext(nome)[0])
    k = 1
    while any(os.path.exists(os.path.join(cartella, f"{base}_v{k}{e}")) for e in (".mov", "_prores.mov")):
        k += 1
    return os.path.join(cartella, f"{base}_v{k}.mov")


def rigenera_overlay(script: str, nome_uscita: str, file_parole: str = "", larghezza: int = 0, altezza: int = 0,
                     fps: float = 0, id_clip_da_sostituire: str = "", nome_timeline: str | None = None,
                     argomenti: list[str] | None = None) -> dict:
    """Rigenera una grafica in codice (sottotitoli, logo, card) SUL MAC, in background.
    script: file Python in <reel>/_claude/sorgenti (quello usato per la prima versione). Viene lanciato così:
      python <script> --uscita <mov> --larghezza W --altezza H --fps F [--parole <json>] [argomenti...]
    e deve scrivere un .mov ProRes 4444 con alfa (o una cartella di PNG con alfa: allora si codifica qui).
    Default: risoluzione del MASTER (2160x3840) e fps della timeline, così non c'è da rifare niente in 4K.
    Il nome d'uscita prende la versione successiva (_v2, _v3: niente cache di Resolve).
    Poi stato_overlay(job_id, importa=True): controlla alfa, dimensioni e fps, importa e, se c'è
    id_clip_da_sostituire, sostituisce la clip in timeline (stessa traccia e posizione, grade e trasformazioni)."""
    radice = regole().get("cartella_progetti", "").rstrip("/") + "/"
    script = os.path.abspath(script)
    if not os.path.isfile(script):
        raise ErroreToolkit(f"Script non trovato: {script}")
    if not script.startswith(radice):
        raise ErroreToolkit(f"Lo script deve stare nella cartella del progetto ({radice}): {script}")
    if file_parole and not os.path.isfile(file_parole):
        raise ErroreToolkit(f"File parole non trovato: {file_parole}")
    rm = regole().get("impostazioni_progetto", {}).get("risoluzione_master", [2160, 3840])
    larghezza, altezza = int(larghezza or rm[0]), int(altezza or rm[1])
    if not fps:
        try:
            fps = float(trova_timeline(nome_timeline).GetSetting("timelineFrameRate"))
        except Exception:  # noqa: BLE001
            raise ErroreToolkit("fps della timeline non leggibili: indicali in fps.")
    parti = script.split(os.sep)
    cartella = os.sep.join(parti[:parti.index("_claude") + 1]) if "_claude" in parti else os.path.dirname(script)
    uscita = _prossima_versione(cartella, nome_uscita)
    job = uuid.uuid4().hex[:12]
    os.makedirs(overlay.CARTELLA, exist_ok=True)
    log = os.path.join(overlay.CARTELLA, f"overlay_{job}.log")
    fatto = os.path.join(overlay.CARTELLA, f"overlay_{job}.done")
    cmd = [sys.executable, script, "--uscita", uscita, "--larghezza", str(larghezza), "--altezza", str(altezza),
           "--fps", f"{fps:g}"]
    if file_parole:
        cmd += ["--parole", os.path.abspath(file_parole)]
    cmd += [str(a) for a in (argomenti or [])]
    shell = " ".join(overlay._q(c) for c in cmd) + f" > {overlay._q(log)} 2>&1; echo $? > {overlay._q(fatto)}"
    subprocess.Popen(["/bin/bash", "-c", shell], start_new_session=True, cwd=os.path.dirname(script),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    jobs = overlay._leggi_jobs()
    jobs[job] = {"uscita": uscita, "frame": None, "fps": fps, "dimensioni": [larghezza, altezza], "log": log,
                 "fatto": fatto, "avviato": time.time(), "script": script, "rigenerato": True,
                 "sostituisci": {"id_clip": id_clip_da_sostituire, "nome_timeline": nome_timeline}
                 if id_clip_da_sostituire else None}
    overlay._scrivi_jobs(jobs)
    return {"esito": "in_corso", "job_id": job, "uscita": uscita, "risoluzione": f"{larghezza}x{altezza}",
            "fps": fps, "prossimo_passo": "stato_overlay(job_id, importa=True) tra 30-60 s"}
