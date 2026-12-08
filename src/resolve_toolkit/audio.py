"""Misure sul file vero con ffmpeg: loudness, true peak, silenzi, formato.

Regola: mai "a posto" senza numeri. loudness_qc del server advanced non è affidabile (13 nov 2026).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from .connessione import ErroreToolkit

CANDIDATI_FFMPEG = [
    os.environ.get("RESOLVE_TOOLKIT_FFMPEG", ""),
    "/Volumes/Tokiro 01/Progetti Video 2026/vendor/bin/ffmpeg",
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
]


def _ffmpeg(nome: str = "ffmpeg") -> str:
    for c in CANDIDATI_FFMPEG:
        if c:
            c = os.path.join(os.path.dirname(c), nome) if nome != "ffmpeg" else c
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
    trovato = shutil.which(nome)
    if not trovato:
        raise ErroreToolkit(f"{nome} non trovato. Imposta RESOLVE_TOOLKIT_FFMPEG col percorso di ffmpeg.")
    return trovato


def _controlla_file(path: str) -> None:
    if not os.path.isfile(path):
        raise ErroreToolkit(f"File non trovato: {path}")


def analizza_ebur128(testo: str) -> dict:
    blocco = testo[testo.rfind("Summary:"):] if "Summary:" in testo else testo

    def num(etichetta):
        m = re.search(etichetta + r":\s*(-?[\d.]+|-inf)", blocco)
        return None if not m or m.group(1) == "-inf" else float(m.group(1))

    return {"lufs_integrati": num("I"), "lra": num("LRA"), "true_peak_dbtp": num("Peak")}


def misura_loudness(path: str) -> dict:
    _controlla_file(path)
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", "-i", path, "-vn",
                        "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    dati = analizza_ebur128(r.stderr)
    if dati["lufs_integrati"] is None:
        raise ErroreToolkit("ffmpeg non ha restituito il loudness (il file ha audio?).")
    return dati


def analizza_silenzi(testo: str) -> list[dict]:
    inizi = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", testo)]
    fini = re.findall(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", testo)
    out = []
    for i, s in enumerate(inizi):
        if i < len(fini):
            out.append({"inizio_s": max(s, 0.0), "fine_s": float(fini[i][0]), "durata_s": float(fini[i][1])})
        else:
            out.append({"inizio_s": s, "fine_s": None, "durata_s": None})
    return out


def trova_silenzi(path: str, soglia_db: float = -30.0, durata_min_s: float = 0.15) -> dict:
    """Pause misurate sull'audio vero (regola 17 nov 2026), non sulla trascrizione."""
    _controlla_file(path)
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", "-i", path, "-vn",
                        "-af", f"silencedetect=noise={soglia_db}dB:d={durata_min_s}", "-f", "null", "-"],
                       capture_output=True, text=True)
    silenzi = analizza_silenzi(r.stderr)
    return {"soglia_db": soglia_db, "durata_min_s": durata_min_s, "numero": len(silenzi), "silenzi": silenzi}


def durata_s(path: str) -> float:
    """Durata del file in secondi (ffprobe)."""
    _controlla_file(path)
    r = subprocess.run([_ffmpeg("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of",
                        "default=nw=1:nk=1", path], capture_output=True, text=True, timeout=60)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def formato(path: str) -> dict:
    _controlla_file(path)
    r = subprocess.run([_ffmpeg("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                       capture_output=True, text=True)
    try:
        info = json.loads(r.stdout)
    except ValueError:
        raise ErroreToolkit("ffprobe non ha letto il file.")
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    fps = None
    if video and video.get("r_frame_rate", "0/0") != "0/0":
        n, d = video["r_frame_rate"].split("/")
        fps = round(float(n) / float(d), 3)
    def _kbps(v):
        try:
            return round(int(v) / 1000)
        except (TypeError, ValueError):
            return None
    pix = (video or {}).get("pix_fmt") or ""
    bit = 10 if "10" in pix else 12 if "12" in pix else 8 if pix else None
    return {
        "larghezza": video and video.get("width"),
        "altezza": video and video.get("height"),
        "fps": fps,
        "codec_video": video and video.get("codec_name"),
        "profilo_video": video and video.get("profile"),
        "pix_fmt": pix or None,
        "bit_colore": bit,
        "bitrate_video_kbps": _kbps((video or {}).get("bit_rate")),
        "bitrate_totale_kbps": _kbps(info.get("format", {}).get("bit_rate")),
        "codec_audio": audio and audio.get("codec_name"),
        "bitrate_audio_kbps": _kbps((audio or {}).get("bit_rate")),
        "frequenza_audio": int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        "canali_audio": audio and audio.get("channels"),
        "durata_s": float(info.get("format", {}).get("duration", 0) or 0),
        "frame_video": int(video["nb_frames"]) if video and str(video.get("nb_frames", "")).isdigit() else None,
        "colore_primarie": (video or {}).get("color_primaries"),
        "colore_transfer": (video or {}).get("color_transfer"),
        "colore_matrice": (video or {}).get("color_space"),
        "colore_range": (video or {}).get("color_range"),
    }


def leggi_pcm(path: str, sr: int = 48000):
    import numpy as np
    r = subprocess.run([_ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode != 0:
        raise ErroreToolkit(f"Non riesco a leggere l'audio di {path}.")
    return np.frombuffer(r.stdout, dtype=np.float32), sr


def impronta_audio(x) -> str:
    import hashlib
    return hashlib.sha1(x.tobytes()).hexdigest()[:12]


def livelli_nei_punti(path: str, tempi_s: list[float], finestra_s: float = 0.2, confronto: str = "") -> dict:
    """Picco e RMS (dBFS) attorno ai colpi: per confrontare SFX e musica sui colpi, non solo il LUFS.
    21 nov 2026 (SIMEL 005): due render "diversi" davano numeri identici perché l'audio ERA identico
    (il mute delle tracce via API non era stato applicato). Ora ogni misura riporta l'impronta dell'audio e,
    con `confronto`, la differenza col secondo file: se l'impronta è uguale lo dice invece di misurare."""
    import numpy as np
    x, sr = leggi_pcm(path)
    if confronto:
        y, _ = leggi_pcm(confronto)
        if impronta_audio(x) == impronta_audio(y):
            raise ErroreToolkit(f"{os.path.basename(path)} e {os.path.basename(confronto)} hanno lo stesso audio "
                                "(impronta identica): il mute/le modifiche non sono finite nel render.")
    out = []
    for t in tempi_s:
        a, b = max(0, int((t - finestra_s / 2) * sr)), int((t + finestra_s / 2) * sr)
        seg = x[a:b]
        if len(seg) == 0:
            out.append({"tempo_s": t, "picco_dbfs": None, "rms_dbfs": None})
            continue
        picco = float(np.abs(seg).max())
        rms = float(np.sqrt(np.mean(seg ** 2)))
        db = lambda v: round(20 * np.log10(v), 1) if v > 0 else None  # noqa: E731
        voce = {"tempo_s": t, "picco_dbfs": db(picco), "rms_dbfs": db(rms)}
        if confronto:
            seg2 = y[a:b]
            if len(seg2):
                diff = seg - seg2[:len(seg)] if len(seg2) >= len(seg) else seg[:len(seg2)] - seg2
                voce["differenza_rms_dbfs"] = db(float(np.sqrt(np.mean(diff ** 2))))
        out.append(voce)
    return {"file": path, "impronta_audio": impronta_audio(x), "confronto": confronto or None, "punti": out}


def cartella_frame_controllo(path: str) -> str:
    """Dove mettere i fotogrammi di controllo di un render: sempre dentro una cartella _claude.
    29 nov 2026 (REEL 026): le cartelle *_frame finivano accanto al master, nella radice del reel, e si dovevano
    cancellare a mano. Regole: file già dentro _claude -> quella _claude; file nella radice di un reel (accanto
    a video/ o _claude/) -> <reel>/_claude; altrimenti cartella temporanea del toolkit."""
    import tempfile
    nome = os.path.splitext(os.path.basename(path))[0]
    cartella = os.path.dirname(os.path.abspath(path))
    parti = cartella.split(os.sep)
    if "_claude" in parti:
        base = os.sep.join(parti[:parti.index("_claude") + 1])
    elif any(os.path.isdir(os.path.join(cartella, d)) for d in ("video", "_claude", "VIDEO", "Video")):
        base = os.path.join(cartella, "_claude")
    else:
        base = os.path.join(tempfile.gettempdir(), "ResolveToolkit_frame")
    return os.path.join(base, "frame", nome)


def misure_immagine(rgb) -> dict:
    """Numeri di un fotogramma RGB 8 bit (scala 0-1023 come gli scope di Resolve): luma 1/50/99 percentile,
    saturazione media (max-min dei canali), percentuale di pixel con un canale al limite."""
    import numpy as np
    a = np.asarray(rgb, dtype=np.float32)
    y = (0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]) * 1023 / 255
    sat = (a.max(axis=-1) - a.min(axis=-1)) * 1023 / 255
    return {"luma_p1": round(float(np.percentile(y, 1))), "luma_p50": round(float(np.percentile(y, 50))),
            "luma_p99": round(float(np.percentile(y, 99))), "saturazione_media": round(float(sat.mean())),
            "pixel_al_limite_pct": round(float((a.max(axis=-1) >= 254).mean() * 100), 2)}


def _fotogrammi_rgb(path: str, da_s: float, a_s: float, larghezza: int = 108, altezza: int = 192):
    """Tutti i fotogrammi tra da_s e a_s, rimpiccioliti, come array RGB."""
    import numpy as np
    r = subprocess.run([_ffmpeg(), "-v", "info", "-hide_banner", "-nostats", "-ss", str(max(0.0, da_s)),
                        "-t", str(max(0.04, a_s - da_s)), "-i", path,
                        "-vf", f"scale={larghezza}:{altezza},format=rgb24,showinfo", "-f", "rawvideo", "-"],
                       capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise ErroreToolkit(f"Non riesco a leggere i fotogrammi di {os.path.basename(path)} tra {da_s} e {a_s} s.")
    fr = np.frombuffer(r.stdout, np.uint8).reshape(-1, altezza, larghezza, 3)
    # tempi veri dai pts (non da fps*indice: i metadati fps possono essere sbagliati)
    pts = [float(v) for v in re.findall(r"pts_time:\s*(-?[\d.]+)", r.stderr.decode("utf-8", "replace"))]
    if len(pts) != len(fr):
        pts = [None] * len(fr)
    return fr, pts


def verifica_render_prova(path: str, tempi_s: list[float] | None = None,
                          serie_da_s: float | None = None, serie_a_s: float | None = None) -> dict:
    """Frame neri o congelati e fotogrammi estratti ai tempi indicati, da GUARDARE tutti.
    0.2.16 (6 dic 2026, Palazzo41 REEL 004): per vedere se il flash B/N della clip 14 c'era si sono dovuti
    misurare a mano i fotogrammi con ffmpeg e Python sul Mac. Ora ogni fotogramma estratto ha i suoi numeri
    (luma, saturazione, pixel al limite) e serie_da_s/serie_a_s misura TUTTI i fotogrammi di un tratto, segnalando
    quelli in bianco e nero, bianchi o neri: un flash di 1-2 frame non sfugge più."""
    _controlla_file(path)
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", "-i", path, "-vf",
                        "blackdetect=d=0.04:pix_th=0.05,freezedetect=n=0.001:d=0.5", "-an", "-f", "null", "-"],
                       capture_output=True, text=True)
    neri = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)
    fermi = re.findall(r"freeze_start: ([\d.]+)", r.stderr)
    estratti, numeri = [], []
    if tempi_s:
        from PIL import Image
        cartella = cartella_frame_controllo(path)
        os.makedirs(cartella, exist_ok=True)
        for t in tempi_s:
            out = os.path.join(cartella, f"t{t:07.3f}.png")
            subprocess.run([_ffmpeg(), "-y", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", out])
            if os.path.exists(out):
                estratti.append(out)
                try:
                    numeri.append({"tempo_s": t, **misure_immagine(Image.open(out).convert("RGB"))})
                except Exception:  # noqa: BLE001
                    numeri.append({"tempo_s": t, "errore": "misura non riuscita"})
    problemi = [f"nero {a}-{b} s" for a, b in neri] + [f"immagine ferma da {a} s" for a in fermi]
    esito = {"esito": "ok" if not problemi else "da_guardare", "problemi": problemi, "frame_estratti": estratti,
             "numeri_frame": numeri, "formato": formato(path),
             "nota": "Guardare i frame estratti prima di dire che l'effetto è a posto."}
    if serie_da_s is not None and serie_a_s is not None:
        import numpy as np
        fps = esito["formato"].get("fps") or 25.0
        fr, pts = _fotogrammi_rgb(path, serie_da_s, serie_a_s)
        serie = []
        for i, f in enumerate(fr):
            m = misure_immagine(f)
            tempo = serie_da_s + (pts[i] if pts[i] is not None else i / fps)
            serie.append({"frame": int(round(tempo * fps)), "tempo_s": round(tempo, 3),
                          "luma_media": round(float(f.mean() * 1023 / 255)), **{k: m[k] for k in
                          ("luma_p50", "saturazione_media", "pixel_al_limite_pct")}})
        mediana_sat = float(np.median([x["saturazione_media"] for x in serie])) if serie else 0.0
        speciali = []
        for x in serie:
            tipo = []
            if mediana_sat and x["saturazione_media"] < 0.4 * mediana_sat:
                tipo.append("bianco_e_nero")
            if x["luma_media"] > 950:
                tipo.append("bianco")
            if x["luma_media"] < 40:
                tipo.append("nero")
            if tipo:
                speciali.append({"frame": x["frame"], "tempo_s": x["tempo_s"], "tipo": tipo})
        esito["serie"] = serie
        esito["fotogrammi_speciali"] = speciali
        esito["saturazione_mediana_tratto"] = round(mediana_sat)
    return esito


def controllo_consegna(path: str, larghezza: int = 1080, altezza: int = 1920,
                       lufs_obiettivo: float = -14.0, tolleranza_lufs: float = 0.5,
                       true_peak_max: float = -1.0, codec_video: str = "", bit_colore: int = 0,
                       bitrate_min_kbps: int = 0, bitrate_max_kbps: int = 0, codec_audio: str = "",
                       audio_kbps: int = 0, frequenza_audio: int = 0, fps: float = 0,
                       tag_colore: str = "bt709") -> dict:
    """Controllo finale del file come lo vedrà Diego: formato + loudness, con esito per voce.
    I parametri a 0/vuoti non si controllano ma il valore viene comunque riportato (23 nov 2026: mancavano
    bitrate, profilo, 10 bit e audio, controllati a mano con ffprobe)."""
    f = formato(path)
    l = misura_loudness(path)
    controlli = {
        "risoluzione": f["larghezza"] == larghezza and f["altezza"] == altezza,
        "loudness": l["lufs_integrati"] is not None and abs(l["lufs_integrati"] - lufs_obiettivo) <= tolleranza_lufs,
        "true_peak": l["true_peak_dbtp"] is not None and l["true_peak_dbtp"] <= true_peak_max,
    }
    alias = {"h265": "hevc", "hevc": "hevc", "h264": "h264", "avc": "h264", "aac": "aac"}
    if codec_video:
        controlli["codec_video"] = (f["codec_video"] or "") == alias.get(codec_video.lower(), codec_video.lower())
    if bit_colore:
        controlli["bit_colore"] = f["bit_colore"] == bit_colore
    br = f["bitrate_video_kbps"] or f["bitrate_totale_kbps"]
    if bitrate_min_kbps:
        controlli["bitrate_min"] = br is not None and br >= bitrate_min_kbps
    if bitrate_max_kbps:
        controlli["bitrate_max"] = br is not None and br <= bitrate_max_kbps
    if codec_audio:
        controlli["codec_audio"] = (f["codec_audio"] or "") == alias.get(codec_audio.lower(), codec_audio.lower())
    if audio_kbps:
        controlli["bitrate_audio"] = f["bitrate_audio_kbps"] is not None and abs(f["bitrate_audio_kbps"] - audio_kbps) <= 16
    if frequenza_audio:
        controlli["frequenza_audio"] = f["frequenza_audio"] == frequenza_audio
    if fps:
        controlli["fps"] = f["fps"] is not None and abs(f["fps"] - fps) < 0.01
    # 0.2.15 (5 dic 2026, REEL 005): il master è uscito con transfer "unknown" (GammaTag "Gamma 2.4") e nessun
    # controllo l'ha segnalato. Lo standard di Diego è bt709 su primarie, transfer e matrice.
    if tag_colore and f.get("codec_video"):
        controlli["tag_colore"] = all((f.get(k) or "") == tag_colore
                                      for k in ("colore_primarie", "colore_transfer", "colore_matrice"))
    return {"file": path, "formato": f, "loudness": l, "controlli": controlli,
            "tutto_ok": all(controlli.values()),
            "falliti": [k for k, v in controlli.items() if not v],
            "non_verificato_qui": ["color (scope in Resolve)", "sottotitoli e safe zone (guardare i frame)",
                                   "ritmo e musica (ascolto)", "Force sizing/debayer (non scritti nel file)"]}
