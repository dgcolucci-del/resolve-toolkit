"""Letto musicale preparato su file (0.2.19).

Il volume delle clip audio non si cambia via API (memoria, 16 nov 2026): nel REEL 028, nel Disneyland e nel
Prato Feste la musica sotto il parlato è stata preparata a mano con script scritti al momento, poi cancellata e
reinserita in timeline. Qui un comando unico: musica sotto la voce di N dB mentre si parla (e risalita nelle
pause), "tasca" di frequenze sulla voce (default 1,5 kHz) solo mentre si parla, intaglio sui colpi degli SFX,
nuovo WAV in "<cartella della musica>/CLAUDE mix vN" e, se indicata, sostituzione della clip in timeline.
Tutto misurato: livelli prima/dopo, distanza voce-musica nei tratti parlati, picco del file.
"""
from __future__ import annotations

import os
import re
import subprocess

import numpy as np

from . import audio
from .connessione import ErroreToolkit
from .lavoro import registra_file

SR = 48000


def _leggi_stereo(path: str, filtro: str = "") -> np.ndarray:
    cmd = [audio._ffmpeg(), "-v", "error", "-i", path, "-vn"]
    if filtro:
        cmd += ["-af", filtro]
    cmd += ["-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=600)
    if r.returncode != 0:
        raise ErroreToolkit(f"ffmpeg non legge {os.path.basename(path)}: {r.stderr.decode(errors='ignore')[-200:]}")
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2).copy()


def _scrivi_wav(path: str, x: np.ndarray) -> None:
    r = subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-f", "f32le", "-ac", "2", "-ar", str(SR), "-i", "-",
                        "-c:a", "pcm_s24le", path], input=x.astype(np.float32).tobytes(), capture_output=True,
                       timeout=600)
    if r.returncode != 0:
        raise ErroreToolkit(f"Scrittura di {path} fallita: {r.stderr.decode(errors='ignore')[-200:]}")


def tratti_parlati(file_voce: str, soglia_db: float = -35.0, pausa_min_s: float = 0.35,
                   durata_s: float | None = None) -> list[tuple[float, float]]:
    """Tratti in cui la voce c'è (complemento dei silenzi misurati)."""
    sil = audio.trova_silenzi(file_voce, soglia_db, pausa_min_s).get("silenzi", [])
    durata = durata_s or audio.durata_s(file_voce)
    out, cur = [], 0.0
    for s in sil:
        fine = s["fine_s"] if s["fine_s"] is not None else durata
        if s["inizio_s"] > cur:
            out.append((cur, s["inizio_s"]))
        cur = max(cur, fine)
    if cur < durata:
        out.append((cur, durata))
    return [(a, b) for a, b in out if b - a > 0.05]


def inviluppo(n: int, tratti: list[tuple[float, float]], rampa_s: float, offset_s: float = 0.0) -> np.ndarray:
    """1 dentro i tratti, 0 fuori, con rampe lineari di rampa_s (niente click)."""
    w = np.zeros(n, np.float32)
    for a, b in tratti:
        i0, i1 = int((a - offset_s) * SR), int((b - offset_s) * SR)
        i0, i1 = max(0, i0), min(n, i1)
        if i1 > i0:
            w[i0:i1] = 1.0
    k = max(1, int(rampa_s * SR))
    if k > 1:  # media mobile con somme cumulative (np.convolve su minuti di audio è troppo lento)
        c = np.concatenate([[0.0], np.cumsum(w, dtype=np.float64)])
        mezzo = k // 2
        idx = np.arange(n)
        a = np.clip(idx - mezzo, 0, n)
        b = np.clip(idx - mezzo + k, 0, n)
        w = ((c[b] - c[a]) / k).astype(np.float32)
    return np.clip(w, 0.0, 1.0)


def _db(x: float) -> float:
    return 20 * np.log10(max(x, 1e-9))


def _rms_tratti(x: np.ndarray, tratti: list[tuple[float, float]], offset_s: float = 0.0) -> float:
    pezzi = [x[max(0, int((a - offset_s) * SR)):max(0, int((b - offset_s) * SR))] for a, b in tratti]
    pezzi = [p for p in pezzi if len(p)]
    if not pezzi:
        return float("nan")
    y = np.concatenate(pezzi)
    return _db(float(np.sqrt(np.mean(y.astype(np.float64) ** 2))))


def prepara_audio(file_musica: str, file_voce: str, inizio_musica_s: float = 0.0, sfx_s: list[float] | None = None,
                  sotto_voce_db: float = 14.0, risalita_db: float = 6.0, tasca_hz: float = 1500.0,
                  tasca_db: float = -4.0, intaglio_db: float = -6.0, rampa_s: float = 0.25,
                  cartella_uscita: str = "") -> dict:
    """file_voce: la voce come suona in timeline (WAV di trascrivi_timeline o di misura_tracce_audio), dall'inizio
    della timeline. inizio_musica_s: dove parte la musica in timeline. sfx_s: tempi (timeline) dei colpi SFX.
    Mentre si parla la musica sta sotto_voce_db sotto la voce (RMS nei tratti parlati), nelle pause risale di
    risalita_db; tasca di tasca_db a tasca_hz solo sul parlato; intaglio_db da -0,05 a +0,35 s attorno a ogni SFX.
    Non taglia la musica (inizio e fine del brano restano quelli del file)."""
    for f in (file_musica, file_voce):
        if not os.path.isfile(f):
            raise ErroreToolkit(f"File non trovato: {f}")
    musica = _leggi_stereo(file_musica)
    tasca = _leggi_stereo(file_musica, f"equalizer=f={tasca_hz}:t=q:w=1.2:g={tasca_db}") if tasca_db else musica
    voce = _leggi_stereo(file_voce).mean(axis=1)
    n = min(len(musica), len(tasca))
    musica, tasca = musica[:n], tasca[:n]
    tratti = tratti_parlati(file_voce)
    if not tratti:
        raise ErroreToolkit("Nella voce non trovo tratti parlati (soglia -35 dB): è il file giusto?")
    w_voce = inviluppo(n, tratti, rampa_s, offset_s=inizio_musica_s)
    # livelli nei tratti parlati che cadono sotto la musica
    tratti_m = [(max(a, inizio_musica_s), min(b, inizio_musica_s + n / SR)) for a, b in tratti]
    tratti_m = [(a, b) for a, b in tratti_m if b > a]
    if not tratti_m:
        raise ErroreToolkit("La musica non si sovrappone a nessun tratto parlato: controlla inizio_musica_s.")
    voce_rms = _rms_tratti(voce, tratti_m)
    mus_rms = _rms_tratti(musica.mean(axis=1), tratti_m, offset_s=inizio_musica_s)
    g_parlato = (voce_rms - sotto_voce_db) - mus_rms
    g_pausa = g_parlato + risalita_db
    guadagno_db = g_pausa + (g_parlato - g_pausa) * w_voce
    if sfx_s:
        w_sfx = inviluppo(n, [(s - 0.05, s + 0.35) for s in sfx_s], 0.03, offset_s=inizio_musica_s)
        guadagno_db = guadagno_db + intaglio_db * w_sfx
    g = (10 ** (guadagno_db / 20)).astype(np.float32)[:, None]
    mix = (musica * (1 - w_voce[:, None]) + tasca * w_voce[:, None]) * g
    picco = float(np.max(np.abs(mix))) if len(mix) else 0.0
    ridotto_db = 0.0
    if picco > 0.89:  # -1 dBFS sul campione
        ridotto_db = _db(0.89 / picco)
        mix *= 0.89 / picco
    cartella_uscita = cartella_uscita or _cartella_mix(file_musica)
    os.makedirs(cartella_uscita, exist_ok=True)
    base = re.sub(r"_letto_v\d+$", "", os.path.splitext(os.path.basename(file_musica))[0])
    k = 1
    while os.path.exists(os.path.join(cartella_uscita, f"{base}_letto_v{k}.wav")):
        k += 1
    uscita = os.path.join(cartella_uscita, f"{base}_letto_v{k}.wav")
    _scrivi_wav(uscita, mix)
    registra_file(uscita, "letto musicale preparato (prepara_audio)")
    distanza = voce_rms - _rms_tratti(mix.mean(axis=1), tratti_m, offset_s=inizio_musica_s)
    return {"esito": "ok", "file": uscita,
            "voce_rms_parlato_db": round(voce_rms, 1),
            "musica_rms_parlato_prima_db": round(mus_rms, 1),
            "musica_sotto_la_voce_db": round(float(distanza), 1),
            "guadagno_musica_parlato_db": round(float(g_parlato), 1),
            "guadagno_musica_pause_db": round(float(g_pausa), 1),
            "tratti_parlati": len(tratti_m), "sfx_intagliati": len(sfx_s or []),
            "picco_file_dbfs": round(_db(float(np.max(np.abs(mix)))), 1), "riduzione_per_picco_db": round(ridotto_db, 1),
            "prossimo_passo": "importa_asset + sostituisci_clip sulla clip della musica, poi misura del mix "
                              "(misura_tracce_audio o controllo_consegna sul master)"}


def _cartella_mix(file_musica: str) -> str:
    """<cartella della musica>/CLAUDE mix vN, N = successivo a quelli che ci sono (regola del 16 nov 2026)."""
    su = os.path.dirname(os.path.abspath(file_musica))
    if re.match(r"^CLAUDE mix v\d+$", os.path.basename(su)):
        su = os.path.dirname(su)
    k = 1
    while os.path.isdir(os.path.join(su, f"CLAUDE mix v{k}")):
        k += 1
    return os.path.join(su, f"CLAUDE mix v{k}")
