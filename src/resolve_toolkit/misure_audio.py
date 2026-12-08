"""Misure audio senza leggere a mano il Loudness Meter di Fairlight.

29 nov 2026 (REEL 019 Prato Pescheria):
- registra_misure_audio voleva i LUFS di voce, musica e SFX letti a mano in Fairlight traccia per traccia in
  solo: non è mai stato fatto e il cancello audio non si è chiuso;
- il render di prova "solo audio" (video leggero 540x960) ci ha messo 5 minuti per 41 s di timeline, perché
  Resolve calcola comunque color e Fusion di ogni fotogramma.

Qui le misure si fanno su COPIE temporanee della timeline:
- tracce video spente nella copia (niente color/Fusion da calcolare, NON CONFERMATO quanto acceleri:
  il tempo vero di render viene riportato);
- per ogni gruppo (voce, musica, sfx) una copia in cui restano SOLO le clip audio di quel gruppo
  (SetTrackEnable sulle tracce audio non ha effetto sul render, 16 nov 2026: le clip si tolgono dalla copia);
- render "video leggero + PCM" (Export Video mai spento, 23 nov 2026), misura con ffmpeg ebur128,
  registrazione automatica nel cancello audio e cancellazione delle copie.
La timeline di Diego non viene mai toccata.
"""
from __future__ import annotations

import json
import os
import time

from . import audio
from .connessione import ErroreToolkit, progetto, trova_timeline
from .lavoro import CARTELLA, registra_file, registra_misure_audio

PREFISSO = "_MISURA_AUDIO_"
FILE_LOTTI = os.path.join(CARTELLA, "misure_audio_lotti.json")


def _leggi_lotti() -> dict:
    try:
        with open(FILE_LOTTI) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _scrivi_lotti(d: dict) -> None:
    os.makedirs(os.path.dirname(FILE_LOTTI), exist_ok=True)
    with open(FILE_LOTTI, "w") as f:
        json.dump(d, f, indent=2)


def _copia_per_misura(p, originale, nome: str, tracce_audio_tenute: list[int] | None):
    """Copia della timeline: tracce video spente, clip audio solo delle tracce tenute (None = tutte)."""
    copia = originale.DuplicateTimeline(nome)
    if not copia:
        raise ErroreToolkit(f"Non riesco a creare la copia {nome} per la misura.")
    p.SetCurrentTimeline(copia)
    for n in range(1, (copia.GetTrackCount("video") or 0) + 1):
        try:
            copia.SetTrackEnable("video", n, False)
        except Exception:  # noqa: BLE001 - si renderizza col video: più lento, misura uguale
            pass
    if tracce_audio_tenute is not None:
        via = []
        for n in range(1, (copia.GetTrackCount("audio") or 0) + 1):
            if n not in tracce_audio_tenute:
                via += copia.GetItemListInTrack("audio", n) or []
        if via and not copia.DeleteClips(via, False):
            raise ErroreToolkit(f"Non riesco a togliere le altre tracce audio dalla copia {nome}.")
    return copia


def _cancella_copie(p, nomi: list[str], originale_nome: str, prefisso: str = "") -> list[str]:
    """Cancella SOLO le copie create qui (nome con il prefisso) e torna sulla timeline di Diego."""
    prefisso = prefisso or PREFISSO
    mp = p.GetMediaPool()
    da_cancellare = []
    for i in range(1, (p.GetTimelineCount() or 0) + 1):
        t = p.GetTimelineByIndex(i)
        if t and t.GetName() in nomi and t.GetName().startswith(prefisso):
            da_cancellare.append(t)
    try:
        originale = trova_timeline(originale_nome)
        p.SetCurrentTimeline(originale)
    except ErroreToolkit:
        pass
    if da_cancellare:
        mp.DeleteTimelines(da_cancellare)
    rimaste = [t.GetName() for t in (p.GetTimelineByIndex(i) for i in range(1, (p.GetTimelineCount() or 0) + 1))
               if t and t.GetName() in nomi]
    return rimaste


def _avvia_tutti(p, lotto: dict) -> list[str]:
    """4 dic 2026 (reel TruccaBimbi): un render per volta, avviato solo quando qualcuno chiamava
    stato_misure_tracce, ha fatto durare 9 e 20 minuti due misure da 4 render di 12 s ciascuno.
    Ora tutti i job (uno per copia) entrano in coda insieme e partono con UN solo StartRendering:
    Resolve li esegue in fila da solo. Coda svuotata prima (17 nov 2026: con job vecchi resta "Ready")."""
    from .operazioni import _apri_pagina_edit
    _apri_pagina_edit(forza=True)
    p.DeleteAllRenderJobs()
    jobs = []
    try:
        for g, v in lotto["voci"].items():
            if v.get("job") is not None or v.get("errore"):
                continue
            p.SetCurrentTimeline(trova_timeline(v["copia"]))
            if not p.SetCurrentRenderFormatAndCodec("mov", "H264"):
                raise ErroreToolkit("Formato mov/H264 rifiutato per la misura.")
            ok = p.SetRenderSettings({"TargetDir": lotto["cartella"], "CustomName": g, "SelectAllFrames": True,
                                      "ExportVideo": True, "ExportAudio": True, "AudioCodec": "lpcm",
                                      "VideoQuality": 1000, "FormatWidth": 270, "FormatHeight": 480})
            if not ok:
                raise ErroreToolkit("Impostazioni di render rifiutate per la misura.")
            job = p.AddRenderJob()
            if not job:
                raise ErroreToolkit(f"Job di misura non creato per '{g}'.")
            v["job"] = job
            jobs.append(job)
    finally:
        try:
            p.SetCurrentTimeline(trova_timeline(lotto["timeline"]))
        except ErroreToolkit:
            pass
    if jobs:
        partito = p.StartRendering(jobs)
        if not partito:
            time.sleep(1.5)
            partito = p.StartRendering(jobs)
        if not partito:
            raise ErroreToolkit("I render di misura non partono. Non premere Render nella coda: avvisa Diego.")
        adesso = time.time()
        for v in lotto["voci"].values():
            if v.get("job") in jobs:
                v["avvio"] = adesso
    return [g for g, v in lotto["voci"].items() if v.get("job") in jobs]


def _aspetta_render(p, secondi: float) -> bool:
    """Aspetta la fine della coda per al massimo `secondi` (le chiamate MCP vanno chiuse entro ~55 s)."""
    fine = time.time() + secondi
    while time.time() < fine:
        if not p.IsRenderingInProgress():
            return True
        time.sleep(2)
    return not p.IsRenderingInProgress()


def misura_tracce_audio(gruppi: dict[str, list[int]], nome_timeline: str | None = None,
                        includi_mix: bool = True) -> dict:
    """gruppi: es. {"voce": [1], "musica": [2], "sfx": [3, 4]} (tracce audio della timeline).
    Crea una copia temporanea per gruppo (e per il mix completo se includi_mix) e avvia il primo render leggero.
    Risponde subito con id_lotto: poi stato_misure_tracce(id_lotto), che avvia i render successivi uno alla volta."""
    from .operazioni import CARTELLA_PROVE
    gruppi = gruppi or {}
    if not gruppi and not includi_mix:
        raise ErroreToolkit("Indica i gruppi di tracce audio, es. {'voce': [1], 'musica': [2], 'sfx': [3, 4]}.")
    p = progetto()
    originale = trova_timeline(nome_timeline)
    nome_orig = originale.GetName()
    n_audio = originale.GetTrackCount("audio") or 0
    for g, tr in gruppi.items():
        fuori = [n for n in tr if not 1 <= n <= n_audio]
        if fuori:
            raise ErroreToolkit(f"Gruppo '{g}': tracce {fuori} inesistenti (la timeline ha {n_audio} tracce audio).")
    if p.IsRenderingInProgress():
        raise ErroreToolkit("C'è già un render in corso: aspetta che finisca.")
    id_lotto = time.strftime("%Y%m%d-%H%M%S")
    cartella = os.path.join(CARTELLA_PROVE, "misure_audio", id_lotto)
    os.makedirs(cartella, exist_ok=True)
    voci = ({"mix": None} if includi_mix else {}) | dict(gruppi)
    lotto = {"timeline": nome_orig, "cartella": cartella, "avvio": time.time(), "voci": {}, "copie": []}
    try:
        for g, tracce in voci.items():
            nome = f"{PREFISSO}{g}_{id_lotto}"
            _copia_per_misura(p, originale, nome, tracce)
            p.SetCurrentTimeline(originale)
            lotto["copie"].append(nome)
            lotto["voci"][g] = {"tracce": tracce, "copia": nome, "job": None}
        avviati = _avvia_tutti(p, lotto)
    except Exception:
        p.DeleteAllRenderJobs()
        _cancella_copie(p, lotto["copie"], nome_orig)
        raise
    lotti = _leggi_lotti()
    lotti[id_lotto] = lotto
    _scrivi_lotti(lotti)
    if _aspetta_render(p, 50):
        return stato_misure_tracce(id_lotto)
    return {"esito": "in_corso", "id_lotto": id_lotto, "gruppi": list(voci), "in_render": avviati,
            "nota": "Copie temporanee con video spento: la timeline di Diego non si tocca. Tutti i render in coda insieme.",
            "prossimo_passo": "stato_misure_tracce(id_lotto) tra 20-30 s (aspetta da solo fino a 50 s)"}


def stato_misure_tracce(id_lotto: str) -> dict:
    """Avanza il lotto: render finito -> misura ffmpeg -> prossimo render. Alla fine registra le misure nel
    cancello audio, cancella copie e job, suggerisce il Limiter del Bus 1 dal mix."""
    lotti = _leggi_lotti()
    lotto = lotti.get(id_lotto)
    if not lotto:
        raise ErroreToolkit(f"Lotto {id_lotto} non avviato da misura_tracce_audio.")
    p = progetto()
    if p.IsRenderingInProgress() and not _aspetta_render(p, 50):
        fatti = sum(1 for x in lotto["voci"].values()
                    if x.get("job") and (p.GetRenderJobStatus(x["job"]) or {}).get("JobStatus") == "Complete")
        return {"esito": "in_corso", "fatti": fatti, "totale": len(lotto["voci"]),
                "trascorsi_s": round(time.time() - lotto["avvio"]),
                "prossimo_passo": "stato_misure_tracce(id_lotto) di nuovo: aspetta da solo fino a 50 s"}
    for g, v in lotto["voci"].items():
        if v.get("job") is None or "misura" in v or v.get("errore"):
            continue
        st = p.GetRenderJobStatus(v["job"]) or {}
        if st.get("JobStatus") != "Complete":
            v["errore"] = f"render {st.get('JobStatus')}"
        else:
            cand = sorted(f for f in os.listdir(lotto["cartella"]) if f.startswith(g + "."))
            if not cand:
                v["errore"] = "file del render non trovato"
            else:
                f = os.path.join(lotto["cartella"], cand[-1])
                registra_file(f, "render di misura audio")
                try:
                    v["misura"] = {**audio.misura_loudness(f), "file": f,
                                   "render_s": round((st.get("TimeTakenToRenderInMs") or 0) / 1000, 1)}
                except ErroreToolkit as e:
                    v["errore"] = str(e)
        try:
            p.DeleteRenderJob(v["job"])
        except Exception:  # noqa: BLE001
            pass
    misure = {g: v["misura"] for g, v in lotto["voci"].items() if "misura" in v}
    falliti = {g: v["errore"] for g, v in lotto["voci"].items() if v.get("errore")}
    rimaste = _cancella_copie(p, lotto["copie"], lotto["timeline"])
    # 0.2.15 (5 dic 2026, REEL 005 Piero Angela): con il Solo acceso su A1 in Fairlight la musica è uscita a
    # -70 LUFS e il "mix" era identico alla voce (-14,1 / -1,2 / LRA 2,8): misura sbagliata registrata come buona.
    # Solo e Mute valgono anche nelle copie e l'API non li legge: si riconoscono dai numeri.
    allarmi = allarmi_solo_mute(misure)
    registrato = None
    if "voce" in misure and not allarmi:
        registrato = registra_misure_audio(
            voce_lufs=misure["voce"]["lufs_integrati"],
            musica_lufs=misure.get("musica", {}).get("lufs_integrati"),
            sfx_lufs=misure.get("sfx", {}).get("lufs_integrati"),
            fonte=f"misura_tracce_audio {id_lotto} (render su copie, ffmpeg ebur128)",
            voce_pulita=True)
        registrato["nota"] = ("voce_pulita=True presunto: Voice Isolation/Audio Assistant vanno comunque "
                              "verificati in Fairlight se non sono stati fatti")
    lotti.pop(id_lotto, None)
    _scrivi_lotti(lotti)
    out = {"esito": "ok" if not falliti and not rimaste and not allarmi else "da_guardare",
           "misure": misure, "falliti": falliti, "durata_totale_s": round(time.time() - lotto["avvio"]),
           "copie_non_cancellate": rimaste, "registrato_nel_cancello_audio": registrato}
    if allarmi:
        out["allarmi_solo_mute"] = allarmi
        out["da_fare"] = ("In Fairlight spegni Solo (S) e Mute (M) su tutte le tracce, poi rifai misura_tracce_audio. "
                          "Le misure NON sono state registrate nel cancello audio.")
    elif "mix" in misure:
        out["suggerimento_master"] = suggerisci_limiter(misure["mix"])
    return out


SOGLIA_SILENZIO_LUFS = -60.0


def allarmi_solo_mute(misure: dict) -> list[str]:
    """Segni di Solo/Mute dimenticati in Fairlight: un gruppo muto, o un mix uguale a un solo gruppo mentre un
    altro gruppo ha suono (il mix dovrebbe essere più forte della sua parte più forte)."""
    allarmi = []
    def lufs(m):
        return (m or {}).get("lufs_integrati")
    for g, m in misure.items():
        v = lufs(m)
        if v is None or v <= SOGLIA_SILENZIO_LUFS:
            allarmi.append(f"'{g}' è muto ({v} LUFS): Solo acceso su un'altra traccia o Mute su questa?")
    mix = misure.get("mix")
    if mix and lufs(mix) is not None and lufs(mix) > SOGLIA_SILENZIO_LUFS:
        parti = {g: m for g, m in misure.items() if g != "mix" and lufs(m) is not None}
        for g, m in parti.items():
            altri_con_suono = [x for x, mm in parti.items() if x != g and lufs(mm) > SOGLIA_SILENZIO_LUFS]
            if abs(lufs(m) - lufs(mix)) < 0.05 and m.get("true_peak_dbtp") == mix.get("true_peak_dbtp") \
                    and m.get("lra") is not None and m.get("lra") == mix.get("lra") and altri_con_suono:
                allarmi.append(f"il mix è identico a '{g}' ({lufs(mix)} LUFS, stesso picco e LRA): "
                               "le altre tracce non entrano nel mix (Solo acceso su questa?)")
    return allarmi


def suggerisci_limiter(misura_mix: dict, obiettivo_lufs: float | None = None,
                       true_peak_max: float | None = None) -> dict:
    """29 nov 2026 (REEL 019): il master si è fatto a mano col Limiter Fairlight sul Bus 1 (l'API non arriva
    agli effetti dei bus). Da una misura del mix: quanto Input Gain serve e che Ceiling mettere.
    REEL 019: mix -15,2 LUFS / -1,9 dBTP -> Input Gain +1,3 dB, Ceiling -1,0 -> -13,9 LUFS / -1,2 dBTP."""
    from .regole import regole
    a = regole()["audio"]
    obiettivo = a["lufs_obiettivo"] if obiettivo_lufs is None else obiettivo_lufs
    tetto = a["true_peak_max"] if true_peak_max is None else true_peak_max
    l, tp = misura_mix.get("lufs_integrati"), misura_mix.get("true_peak_dbtp")
    if l is None:
        raise ErroreToolkit("Manca il loudness del mix.")
    guadagno = round(obiettivo - l, 1)
    picco_atteso = None if tp is None else round(tp + guadagno, 1)
    lavoro = None if picco_atteso is None else max(0.0, round(picco_atteso - tetto, 1))
    return {"input_gain_db": guadagno, "ceiling_dbtp": tetto, "soft": True,
            "riduzione_attesa_sui_picchi_db": lavoro,
            "dove": "Fairlight > Bus 1 (Main) > Effects > Limiter (Input Gain, Ceiling, Soft)",
            "nota": ("Se la riduzione attesa supera 3 dB il limiter schiaccia: meglio alzare voce/musica nel mix "
                     "prima del master." if lavoro and lavoro > 3 else
                     "Dopo il master: render di controllo e misura_loudness sul file (numeri veri).")}


# ---------------------------------------------------------------- SFX sopra la musica

SOGLIA_EMERGE_DB = 3.0


def controllo_sfx(file: str, nome_timeline: str | None = None, soglia_db: float = SOGLIA_EMERGE_DB) -> dict:
    """Ogni SFX si sente sopra la musica? Su un render della timeline INTERA (dal primo frame): per ogni clip
    delle tracce audio che non sono la musica, RMS nei 0,25 s dall'attacco contro i 0,4 s prima.
    0.2.16 (6 dic 2026, Palazzo41 REEL 004): l'Audio Assistant ha messo di nuovo gli SFX a −15 (come il 15 e il
    16 nov) e il master è uscito a −14 LUFS con whoosh e shutter coperti dalla musica (da −2,1 a +3,2 dB sui
    colpi). Il LUFS integrato non lo vede: serve la misura sui colpi."""
    import numpy as np
    t = trova_timeline(nome_timeline)
    fps = float(t.GetSetting("timelineFrameRate") or 25)
    inizio_tl = t.GetStartFrame()
    tracce = []
    for n in range(1, (t.GetTrackCount("audio") or 0) + 1):
        items = t.GetItemListInTrack("audio", n) or []
        tracce.append((n, items, sum((i.GetDuration() or 0) for i in items)))
    if not tracce or not any(x[1] for x in tracce):
        raise ErroreToolkit("Nessuna clip audio nella timeline.")
    musica = max(tracce, key=lambda x: x[2])[0]
    x, sr = audio.leggi_pcm(file)
    durata_file = len(x) / sr

    def rms_db(a_s, b_s):
        a, b = max(0, int(a_s * sr)), min(len(x), int(b_s * sr))
        seg = x[a:b]
        if len(seg) == 0:
            return None
        v = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
        return round(20 * np.log10(v), 1) if v > 0 else -120.0

    colpi, deboli = [], []
    for n, items, _ in tracce:
        if n == musica:
            continue
        for it in items:
            ts = (it.GetStart() - inizio_tl) / fps
            if ts >= durata_file:
                continue
            colpo, prima = rms_db(ts, ts + 0.25), rms_db(max(0.0, ts - 0.45), max(0.0, ts - 0.05))
            emerge = round(colpo - prima, 1) if colpo is not None and prima is not None else None
            voce = {"traccia": n, "clip": it.GetName(), "tempo_s": round(ts, 2),
                    "rms_colpo_dbfs": colpo, "rms_prima_dbfs": prima, "emerge_db": emerge}
            colpi.append(voce)
            if emerge is not None and emerge < soglia_db:
                deboli.append(voce)
    out = {"esito": "ok" if not deboli else "sfx_coperti", "traccia_musica": musica, "soglia_db": soglia_db,
           "colpi": colpi}
    if deboli:
        out["problemi"] = [f"A{v['traccia']} {v['clip']} a {v['tempo_s']} s emerge solo {v['emerge_db']} dB sopra la "
                           "musica: non si sente" for v in deboli]
        out["come_correggere"] = ("Dopo l'Audio Assistant gli SFX sono di solito a −15: alzare i fader delle tracce SFX "
                                  "(in passato whoosh 0, shutter +3, boom −6 con musica −3), rifare il render audio, "
                                  "ricontrollare con controllo_sfx e poi riportare il mix a −14 LUFS col fader del Bus 1.")
    return out
