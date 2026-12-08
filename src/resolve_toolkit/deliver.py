"""Spunte del Deliver che l'API di render non tocca: scritte e RILETTE tramite i preset (0.2.19).

SetRenderSettings non ha chiavi per "Force sizing to highest quality", "Force debayer to highest quality" né
per il bitrate audio. Provato dal vivo l'8 dic 2026 su Resolve 21.2: un preset di render esportato con
resolve.ExportRenderPreset è un XML che le contiene (<ForceHighestQualitySizing>, <ForceHighestQualityDebayerRes>,
aud_rate in ExtraInfoMap); un XML modificato e reimportato con resolve.ImportRenderPreset + LoadRenderPreset le
accende, e restano accese anche dopo SetCurrentRenderFormatAndCodec e SetRenderSettings del master.
Lettura: lo stato corrente del Deliver si salva come preset temporaneo, si esporta, si legge e si cancella.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import tempfile

from .connessione import ErroreToolkit, resolve

PRESET_LETTURA = "_TK_LETTURA_DELIVER"
PRESET_FORZA = "_TK_MASTER_FORCE"


def _cartella_tmp() -> str:
    from .lavoro import CARTELLA
    base = os.path.join(CARTELLA, "temp", "deliver")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(dir=base)


def _campo(txt: str, k: str) -> str | None:
    m = re.search(rf"<{k}>([^<]*)</{k}>", txt)
    return m.group(1) if m else None


def _extra(txt: str, k: str) -> str | None:
    m = re.search(rf"<DbKey>{re.escape(k)}</DbKey>\s*<DbVal>([^<]*)</DbVal>", txt)
    return m.group(1) if m else None


def _xml_corrente(p) -> str:
    """XML delle impostazioni di render correnti (preset temporaneo esportato e poi cancellato)."""
    try:
        p.DeleteRenderPreset(PRESET_LETTURA)
    except Exception:  # noqa: BLE001
        pass
    p.SaveAsNewRenderPreset(PRESET_LETTURA)
    d = _cartella_tmp()
    try:
        if not resolve().ExportRenderPreset(PRESET_LETTURA, d):
            raise ErroreToolkit("Resolve non esporta il preset di lettura del Deliver.")
        fs = glob.glob(os.path.join(d, "*.xml"))
        if not fs:
            raise ErroreToolkit("Preset di lettura del Deliver esportato senza file XML.")
        return open(fs[0], encoding="utf-8", errors="ignore").read()
    finally:
        try:
            p.DeleteRenderPreset(PRESET_LETTURA)
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(d, ignore_errors=True)


def leggi_deliver(p) -> dict:
    """Le spunte del Deliver come sono adesso, lette dal preset esportato."""
    txt = _xml_corrente(p)
    def b(x):
        return None if x is None else x.strip() in ("1", "true")
    return {"force_sizing": b(_campo(txt, "ForceHighestQualitySizing")),
            "force_debayer": b(_campo(txt, "ForceHighestQualityDebayerRes")),
            "audio_kbps": int(_extra(txt, "aud_rate")) if (_extra(txt, "aud_rate") or "").isdigit() else None,
            "audio_codec": _extra(txt, "aud_codec"),
            "larghezza": int(_campo(txt, "FormatWidth") or 0) or None,
            "altezza": int(_campo(txt, "FormatHeight") or 0) or None,
            "formato": _campo(txt, "RecordFormatType"),
            "_xml": txt}


def _modifica(txt: str, force: bool, audio_kbps: int) -> str:
    v = "1" if force else "0"
    txt = re.sub(r"<ForceHighestQualitySizing>[^<]*</ForceHighestQualitySizing>",
                 f"<ForceHighestQualitySizing>{v}</ForceHighestQualitySizing>", txt)
    txt = re.sub(r"<ForceHighestQualityDebayerRes>[^<]*</ForceHighestQualityDebayerRes>",
                 f"<ForceHighestQualityDebayerRes>{v}</ForceHighestQualityDebayerRes>", txt)
    if audio_kbps:
        txt = re.sub(r"(<DbKey>aud_rate</DbKey>\s*<DbVal>)[^<]*(</DbVal>)", rf"\g<1>{int(audio_kbps)}\g<2>", txt)
    return txt


def assicura_spunte_master(p, riapplica, audio_kbps: int = 0) -> dict:
    """Accende Force sizing e Force debayer (e il bitrate audio, se indicato) e lo VERIFICA rileggendo.
    riapplica(): rimette formato/codec e impostazioni del render dopo il caricamento del preset (cartella,
    nome, marchi). Si ferma se dopo la scrittura la lettura non conferma."""
    prima = leggi_deliver(p)
    da_fare = not (prima["force_sizing"] and prima["force_debayer"]) or \
        (audio_kbps and prima["audio_kbps"] != int(audio_kbps))
    if da_fare:
        xml = _modifica(prima["_xml"], True, audio_kbps)
        d = _cartella_tmp()
        path = os.path.join(d, PRESET_FORZA + ".xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml)
        try:
            try:
                p.DeleteRenderPreset(PRESET_FORZA)
            except Exception:  # noqa: BLE001
                pass
            if not resolve().ImportRenderPreset(path):
                raise ErroreToolkit("Resolve non importa il preset con Force sizing/debayer.")
            if not p.LoadRenderPreset(PRESET_FORZA):
                raise ErroreToolkit("Resolve non carica il preset con Force sizing/debayer.")
        finally:
            try:
                p.DeleteRenderPreset(PRESET_FORZA)
            except Exception:  # noqa: BLE001
                pass
            shutil.rmtree(d, ignore_errors=True)
        riapplica()
    dopo = leggi_deliver(p)
    errori = []
    if not dopo["force_sizing"]:
        errori.append("Force sizing to highest quality spenta")
    if not dopo["force_debayer"]:
        errori.append("Force debayer to highest quality spenta")
    if audio_kbps and dopo["audio_kbps"] != int(audio_kbps):
        errori.append(f"bitrate audio {dopo['audio_kbps']} invece di {audio_kbps}")
    if errori:
        raise ErroreToolkit("Deliver NON a posto dopo la scrittura (riletto dal preset): " + "; ".join(errori)
                            + ". Il render non parte.")
    return {"force_sizing": True, "force_debayer": True, "audio_kbps": dopo["audio_kbps"],
            "scritte_ora": bool(da_fare), "verifica": "rilette dal preset esportato dopo le impostazioni"}
