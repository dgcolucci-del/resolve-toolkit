"""Consegne veloci dal master e pulizia delle prove (0.2.19).

- export_whatsapp: 6 e 7 dic 2026 (Prato Feste, REEL 028) la versione WhatsApp è stata fatta a mano con ffmpeg
  due volte; Diego la vuole sotto i 16 MB e con il picco audio sotto -1 dBTP.
- pulisci_prove: 4-7 dic 2026, 143 render di prova (11,3 GB) rimasti nelle cartelle _claude fino alla pulizia
  finale. Si tolgono le prove vecchie tenendo le ultime, SOLO col via di Diego (mai cancellare senza permesso).
"""
from __future__ import annotations

import glob
import os
import subprocess

from . import audio
from .connessione import ErroreToolkit
from .lavoro import registra_file
from .regole import regole


def _nome_libero(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(f"{base}_v{k}{ext}"):
        k += 1
    return f"{base}_v{k}{ext}"


def export_whatsapp(file_master: str, conferma_diego: str, mb_max: float = 0.0, larghezza: int = 0,
                    altezza: int = 0) -> dict:
    """Versione WhatsApp dal master già esportato (non da Resolve: niente nuovo render).
    Video H.264 a bitrate calcolato sulla durata per stare sotto mb_max (default 16 MB), audio AAC con limiter
    (picco sotto -1 dBTP), stessi fps del master, tag bt709, faststart. Il file va accanto al master
    (<nome>_WhatsApp.mp4; se esiste, _v2). Misura dopo: peso, LUFS, true peak, risoluzione."""
    if not conferma_diego or not conferma_diego.strip():
        raise ErroreToolkit("Export solo su richiesta esplicita di Diego: riporta le sue parole in conferma_diego.")
    if not os.path.isfile(file_master):
        raise ErroreToolkit(f"Master non trovato: {file_master}")
    std = regole().get("whatsapp", {})
    mb_max = float(mb_max or std.get("mb_max", 16.0))
    larghezza = int(larghezza or std.get("larghezza", 720))
    altezza = int(altezza or std.get("altezza", 1280))
    tp_max = float(std.get("true_peak_max", -1.5))
    a_kbps = int(std.get("audio_kbps", 128))
    f = audio.formato(file_master)
    durata = f.get("durata_s") or audio.durata_s(file_master)
    if not durata:
        raise ErroreToolkit("Durata del master non leggibile.")
    fps = f.get("fps") or 25.0
    uscita = _nome_libero(os.path.splitext(file_master)[0] + "_WhatsApp.mp4")
    margine = 0.93  # contenitore e oscillazioni del bitrate
    tentativi = []
    guadagno_db = 0.0
    for tentativo in range(3):
        v_kbps = int((mb_max * 1024 * 1024 * 8 * margine / durata) / 1000 - a_kbps)
        if v_kbps < 400:
            raise ErroreToolkit(f"Con {durata:.0f} s non si sta sotto {mb_max} MB con una qualità accettabile "
                                f"({v_kbps} kb/s di video): chiedere a Diego un limite più alto o un taglio.")
        limiter = 10 ** ((tp_max - 0.7) / 20)  # il limiter lavora sul campione: margine per il true peak dopo AAC
        filtro_a = f"volume={guadagno_db}dB,alimiter=limit={limiter:.4f}:attack=1:release=60:level=disabled"
        comune = [audio._ffmpeg(), "-y", "-v", "error", "-i", file_master, "-map", "0:v:0", "-map", "0:a:0?",
                  "-vf", f"scale={larghezza}:{altezza}:flags=lanczos,format=yuv420p", "-r", f"{fps}",
                  "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-b:v", f"{v_kbps}k",
                  "-maxrate", f"{int(v_kbps * 1.3)}k", "-bufsize", f"{int(v_kbps * 2)}k",
                  "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
        log = os.path.splitext(uscita)[0] + "_2pass"
        r1 = subprocess.run(comune + ["-pass", "1", "-passlogfile", log, "-an", "-f", "mp4", os.devnull],
                            capture_output=True, text=True, timeout=1800)
        if r1.returncode != 0:
            raise ErroreToolkit(f"ffmpeg (primo passaggio) fallito: {r1.stderr[-300:]}")
        r2 = subprocess.run(comune + ["-pass", "2", "-passlogfile", log, "-af", filtro_a, "-c:a", "aac",
                                      "-b:a", f"{a_kbps}k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
                                      uscita], capture_output=True, text=True, timeout=1800)
        for x in glob.glob(log + "*"):
            try:
                os.remove(x)
            except OSError:
                pass
        if r2.returncode != 0 or not os.path.exists(uscita):
            raise ErroreToolkit(f"ffmpeg (secondo passaggio) fallito: {r2.stderr[-300:]}")
        mb = os.path.getsize(uscita) / (1024 * 1024)
        l = audio.misura_loudness(uscita)
        tp = l.get("true_peak_dbtp")
        tentativi.append({"video_kbps": v_kbps, "mb": round(mb, 2), "true_peak_dbtp": tp,
                          "lufs": l.get("lufs_integrati")})
        if mb <= mb_max and (tp is None or tp <= -1.0):
            break
        if mb > mb_max:
            margine *= 0.9
        if tp is not None and tp > -1.0:
            guadagno_db -= (tp + 1.2)
        os.remove(uscita)
    else:
        raise ErroreToolkit(f"Dopo 3 tentativi non sta nei limiti: {tentativi}")
    registra_file(uscita, "versione WhatsApp (consegna)")
    fo = audio.formato(uscita)
    return {"esito": "ok", "file": uscita, "mb": tentativi[-1]["mb"], "mb_max": mb_max,
            "lufs_integrati": tentativi[-1]["lufs"], "true_peak_dbtp": tentativi[-1]["true_peak_dbtp"],
            "risoluzione": f"{fo.get('larghezza')}x{fo.get('altezza')}", "fps": fo.get("fps"),
            "tentativi": tentativi,
            "non_verificato_qui": "nitidezza dei testi piccoli: guardare un fotogramma prima di mandarlo"}


def _prove_del_reel(cartella_claude: str) -> list[str]:
    trovate = glob.glob(os.path.join(cartella_claude, "prove", "prova_*.*")) + \
        glob.glob(os.path.join(cartella_claude, "prova_*.*"))
    return sorted(set(trovate), key=os.path.getmtime)


def elenca_prove(nome_timeline: str | None = None) -> dict:
    """Le prove di render del reel aperto, con il peso: da mostrare a Diego prima di pulisci_prove."""
    from .operazioni import cartella_claude_progetto
    c = cartella_claude_progetto(nome_timeline)
    if not c:
        raise ErroreToolkit("Non trovo la cartella _claude del reel aperto.")
    prove = _prove_del_reel(c)
    return {"esito": "ok", "cartella": c, "prove": len(prove),
            "mb": round(sum(os.path.getsize(p) for p in prove) / 1e6, 1),
            "elenco": [os.path.relpath(p, c) for p in prove][-50:]}


def pulisci_prove(conferma_diego: str, tieni: int = 2, nome_timeline: str | None = None) -> dict:
    """Sposta nel Cestino del Finder (recuperabile) le prove di render del reel aperto e i loro provini,
    tenendo le ultime `tieni`. Solo con le parole di Diego in conferma_diego. Mai master, grafiche, girato."""
    if not conferma_diego or not conferma_diego.strip():
        raise ErroreToolkit("Serve il via di Diego: riporta le sue parole in conferma_diego (mai cancellare senza permesso).")
    from .lavoro import _file_usati_dal_progetto
    from .operazioni import cartella_claude_progetto
    c = cartella_claude_progetto(nome_timeline)
    if not c or os.path.basename(c) != "_claude":
        raise ErroreToolkit("Non trovo la cartella _claude del reel aperto: non tocco niente.")
    prove = _prove_del_reel(c)
    usati = _file_usati_dal_progetto()
    video = [p for p in prove if not p.endswith("_provino.jpg")]
    da_tenere = set(video[-int(tieni):]) if tieni > 0 else set()
    da_tenere |= {os.path.splitext(p)[0] + "_provino.jpg" for p in da_tenere}
    via = [p for p in prove if p not in da_tenere and os.path.abspath(p) not in usati]
    if not via:
        return {"esito": "ok", "spostate": 0, "mb_liberati": 0.0, "tenute": len(prove)}
    byte = sum(os.path.getsize(p) for p in via)
    for i in range(0, len(via), 200):
        elenco = ", ".join(f'POSIX file "{p}"' for p in via[i:i + 200])
        r = subprocess.run(["osascript", "-e", f'tell application "Finder" to delete {{{elenco}}}'],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise ErroreToolkit(f"Cestino fallito: {r.stderr.strip()}")
    rimaste = [p for p in via if os.path.exists(p)]
    if rimaste:
        raise ErroreToolkit(f"Pulizia incompleta: ancora presenti {rimaste[:5]}")
    from .lavoro import _togli_dal_media_pool
    return {"esito": "ok", "spostate": len(via), "mb_liberati": round(byte / 1e6, 1),
            "tenute": [os.path.relpath(p, c) for p in sorted(da_tenere) if os.path.exists(p)],
            "modo": "Cestino del Finder (recuperabili finché non lo svuoti)",
            "clip_tolte_dal_media_pool": _togli_dal_media_pool(via)}
