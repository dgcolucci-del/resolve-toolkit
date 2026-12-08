"""Effetti su clip e transizioni costruiti in Fusion, con parametri scelti per ogni reel.

Le transizioni native di Resolve NON si inseriscono via API: qui si costruiscono come effetti Fusion
sulle due clip ai lati del taglio. Ogni effetto: costruzione -> export+import comp (sennò non si
renderizza, 16 nov) -> render di prova -> controllo frame.
"""
from __future__ import annotations

import math
import os
import time

from .connessione import ErroreToolkit, progetto, trova_timeline
from .lavoro import registra_file
from .regole import regole, vietato
from .stato import verifica_lucchetto

CARTELLA_COMP = os.path.expanduser("~/Library/Application Support/ResolveToolkit/comp")


# ---------------------------------------------------------------- comp

def comp_della_clip(t, traccia: int, indice: int):
    items = t.GetItemListInTrack("video", traccia) or []
    if not 1 <= indice <= len(items):
        raise ErroreToolkit(f"Clip {indice} non esiste sulla traccia video {traccia} ({len(items)} clip).")
    item = items[indice - 1]
    comp = item.GetFusionCompByIndex(1) if (item.GetFusionCompCount() or 0) > 0 else item.AddFusionComp()
    if comp is None:
        raise ErroreToolkit(f"Non riesco ad aprire o creare la comp Fusion di {item.GetName()}.")
    return item, comp


def _strumento(comp, nome):
    s = comp.FindTool(nome)
    if s is None:
        raise ErroreToolkit(f"Nella comp manca {nome}.")
    return s


def inserisci_prima_di_mediaout(comp, tool, ingresso: str = "Input"):
    """Mette tool tra l'ultimo nodo della catena e MediaOut1, senza perdere gli effetti già presenti."""
    out = _strumento(comp, "MediaOut1")
    precedente = None
    try:
        conn = out.Input.GetConnectedOutput()
        precedente = conn.GetTool() if conn else None
    except AttributeError:
        precedente = None
    precedente = precedente or _strumento(comp, "MediaIn1")
    tool.ConnectInput(ingresso, precedente)
    out.ConnectInput("Input", tool)
    return tool


def inizio_comp(comp) -> int:
    """Primo frame della comp: le chiavi si danno in frame relativi alla clip e si sommano a questo."""
    attr = comp.GetAttrs() or {}
    return int(attr.get("COMPN_RenderStart", attr.get("COMPN_GlobalStart", 0)) or 0)


def chiave(tool, ingresso: str, valori: list[tuple[int, object]], base: int) -> None:
    tool.AddModifier(ingresso, "BezierSpline")
    for frame, v in valori:
        tool.SetInput(ingresso, v, base + frame)


def salva_comp_clip(item) -> list[str]:
    os.makedirs(CARTELLA_COMP, exist_ok=True)
    salvate = []
    for c in range(1, (item.GetFusionCompCount() or 0) + 1):
        path = os.path.join(CARTELLA_COMP, f"{item.GetUniqueId()}_{c}_{time.strftime('%H%M%S')}.comp")
        if not item.ExportFusionComp(path, c) or not item.ImportFusionComp(path):
            raise ErroreToolkit(f"Export/import comp {c} di {item.GetName()} fallito: l'effetto non verrebbe renderizzato.")
        registra_file(path, "comp Fusion salvata")
        salvate.append(path)
    return salvate


# ---------------------------------------------------------------- animazioni scritte nella comp

def _motion_blur(tool):
    for k, v in (("MotionBlur", 1), ("Quality", 10), ("ShutterAngle", 180)):
        tool.SetInput(k, v)


def chiavi_whip(da: int, a: int, direzione: str, fase: str, spostamento: float = 0.6, blur: float = 0.3):
    """Curve del whip approvato da Diego (SIMEL 005, 21 nov 2026): uscita che accelera, entrata che frena.
    Spostamento in frazioni di larghezza, blur direzionale come Length di Fusion."""
    if fase not in ("uscita", "entrata"):
        raise ErroreToolkit("fase del whip: 'uscita' o 'entrata'.")
    segno = -1 if direzione == "sinistra" else 1
    n = max(1, a - da)
    xk, bk = [], []
    for i in range(n + 1):
        t = i / n
        if fase == "uscita":
            xk.append((da + i, round(0.5 + segno * spostamento * t ** 2.3, 4)))
            bk.append((da + i, round(blur * t ** 1.9, 4)))
        else:
            xk.append((da + i, round(0.5 - segno * spostamento * (1 - t) ** 2.3, 4)))
            bk.append((da + i, round(blur * (1 - t) ** 1.9, 4)))
    return xk, bk


def _spline(nome, chiavi):
    k = ",\n".join(f"\t\t\t\t[{base_frame}] = {{ {v}, Flags = {{ Linear = true }} }}" for base_frame, v in chiavi)
    return f"\t\t{nome} = BezierSpline {{\n\t\t\tKeyFrames = {{\n{k}\n\t\t\t}}\n\t\t}},\n"


def _blocco(testo: str, inizio: str):
    i = testo.index(inizio)
    j = testo.index("{", i)
    d = 0
    for p in range(j, len(testo)):
        if testo[p] == "{":
            d += 1
        elif testo[p] == "}":
            d -= 1
            if d == 0:
                break
    fine = p + 1
    if testo[fine:fine + 1] == ",":
        fine += 1
    return i, fine


def patch_testo_comp(testo: str, prefisso: str, xk, yk, blur=None, size=None) -> str:
    """Inserisce Transform (Center animato con XYPath, Edges Mirror, motion blur) e, se serve, un
    DirectionalBlur tra l'ultimo nodo della catena e MediaOut1. Metodo verificato in render il 21 nov 2026:
    la BezierSpline su un ingresso Point (Center) NON anima, lascia il quadro spostato su tutta la clip."""
    import re
    m = re.search(r"RenderRange = \{ (-?\d+),", testo)
    base = int(m.group(1)) if m else 0
    n = 1
    while f"{prefisso}{n}Transform" in testo:
        n += 1
    nome = f"{prefisso}{n}"
    i, f = _blocco(testo, "MediaOut1 = Saver {")
    sorgente = re.search(r'Input = Input \{\s*SourceOp = "([^"]+)"', testo[i:f])
    sorgente = sorgente.group(1) if sorgente else "MediaIn1"
    sp = lambda c: [(base + fr, v) for fr, v in c]  # noqa: E731
    nuovi = _spline(f"{nome}X", sp(xk)) + _spline(f"{nome}Y", sp(yk))
    nuovi += (f"\t\t{nome}Center = XYPath {{\n\t\t\tShowKeyPoints = false,\n\t\t\tDrawMode = \"ModifyOnly\",\n"
              f"\t\t\tInputs = {{\n\t\t\t\tX = Input {{ SourceOp = \"{nome}X\", Source = \"Value\", }},\n"
              f"\t\t\t\tY = Input {{ SourceOp = \"{nome}Y\", Source = \"Value\", }},\n\t\t\t}},\n\t\t}},\n")
    extra = f"\t\t\t\tSize = Input {{ Value = {size}, }},\n" if size else ""
    nuovi += (f"\t\t{nome}Transform = Transform {{\n\t\t\tInputs = {{\n"
              f"\t\t\t\tMotionBlur = Input {{ Value = 1, }},\n\t\t\t\tQuality = Input {{ Value = 10, }},\n"
              f"\t\t\t\tShutterAngle = Input {{ Value = 180, }},\n{extra}"
              f"\t\t\t\tCenter = Input {{ SourceOp = \"{nome}Center\", Source = \"Value\", }},\n"
              f"\t\t\t\tEdges = Input {{ Value = 3, }},\n"
              f"\t\t\t\tInput = Input {{ SourceOp = \"{sorgente}\", Source = \"Output\", }},\n\t\t\t}},\n\t\t}},\n")
    ultimo = f"{nome}Transform"
    if blur:
        nuovi += _spline(f"{nome}BlurLength", sp(blur))
        nuovi += (f"\t\t{nome}Blur = DirectionalBlur {{\n\t\t\tInputs = {{\n"
                  f"\t\t\t\tLength = Input {{ SourceOp = \"{nome}BlurLength\", Source = \"Value\", }},\n"
                  f"\t\t\t\tInput = Input {{ SourceOp = \"{ultimo}\", Source = \"Output\", }},\n\t\t\t}},\n\t\t}},\n")
        ultimo = f"{nome}Blur"
    nuovi += (f"\t\tMediaOut1 = Saver {{\n\t\t\tInputs = {{\n\t\t\t\tIndex = Input {{ Value = \"0\", }},\n"
              f"\t\t\t\tInput = Input {{ SourceOp = \"{ultimo}\", Source = \"Output\", }},\n\t\t\t}},\n\t\t}},\n")
    # testo[:i] finisce già con l'indentazione di MediaOut1
    return testo[:i] + nuovi.lstrip("\t") + testo[f:]


def anima_center_nel_testo(item, prefisso, xk, yk, blur=None, size=None) -> list[str]:
    """Export della comp 1 -> patch del testo -> import (sostituisce la comp attiva) -> salvataggio."""
    os.makedirs(CARTELLA_COMP, exist_ok=True)
    path = os.path.join(CARTELLA_COMP, f"{item.GetUniqueId()}_{prefisso}_{time.strftime('%H%M%S')}.comp")
    if not item.ExportFusionComp(path, 1):
        raise ErroreToolkit(f"Export della comp di {item.GetName()} fallito.")
    with open(path) as fh:
        testo = fh.read()
    if "MediaOut1 = Saver {" not in testo:
        raise ErroreToolkit(f"Comp di {item.GetName()} senza MediaOut1: non la tocco.")
    with open(path, "w") as fh:
        fh.write(patch_testo_comp(testo, prefisso, xk, yk, blur, size))
    if not item.ImportFusionComp(path):
        raise ErroreToolkit(f"Import della comp modificata di {item.GetName()} fallito.")
    if (item.GetFusionCompCount() or 0) > 1:
        raise ErroreToolkit(f"{item.GetName()} ora ha {item.GetFusionCompCount()} comp: controllare quale è attiva prima del render.")
    registra_file(path, "comp Fusion con animazione")
    return [path]


# ---------------------------------------------------------------- punch-in sicuro

def scala_massima(visi: list[dict], centro_px: tuple[float, float], H: int, W: int, margine_px: float) -> float:
    """Zoom massimo attorno a centro che lascia la testa intera (testa ≈ viso + 35% sopra)."""
    cx, cy = centro_px
    limite = 8.0
    for v in visi:
        testa_y = v["y"] - 0.35 * v["h"]
        dy = cy - testa_y
        if dy > 0:
            limite = min(limite, (cy - margine_px) / dy)
        for x in (v["x"], v["x"] + v["w"]):
            if x > cx:
                limite = min(limite, (W - cx) / (x - cx))
            elif x < cx:
                limite = min(limite, cx / (cx - x))
    return max(1.0, round(limite, 3))


# ---------------------------------------------------------------- effetti

def visi_della_clip(t, item, da: int = 0, a: int | None = None, campioni: int = 4) -> list[dict]:
    """Visi rilevati su alcuni fotogrammi della clip (frame relativi da/a), in pixel del formato reel."""
    from PIL import Image

    from . import immagini, visione
    from .grafiche import _scala_box, box_affidabili
    f = regole()["formato"]
    W, H = f["larghezza"], f["altezza"]
    a = item.GetDuration() - 1 if a is None else a
    cartella = os.path.join(immagini.CARTELLA_TEMP, "visi", t.GetName().replace("/", "_"))
    os.makedirs(cartella, exist_ok=True)
    progetto().SetCurrentTimeline(t)
    out = []
    for k in range(campioni):
        fr = item.GetStart() + da + (a - da) * k // max(1, campioni - 1)
        p = immagini.esporta_frame(t, fr, os.path.join(cartella, f"{item.GetUniqueId()}_{fr}.png"))
        registra_file(p, "frame per visi del punch-in")
        w_img, h_img = Image.open(p).size
        bx = box_affidabili(_scala_box(visione.rileva(p)["box"], w_img, h_img, W, H))
        out += [{**b, "frame": fr} for b in bx if b.get("tipo") == "viso"]
    return out


def _controlla_nome(nome: str):
    if vietato("effetti", nome):
        raise ErroreToolkit(f"'{nome}' è vietato da Diego (12 nov 2026: l'effetto onda/Drop Warp non gli piace).")


def applica_effetto(impronta: str, indice_clip: int, effetto: str, parametri: dict, traccia: int = 1,
                    visi: list[dict] | None = None, nome_timeline: str | None = None) -> dict:
    """effetto: punch_in | shake | flash | whip | blur | glow | speed_ramp.
    I frame nei parametri sono relativi all'inizio della clip."""
    _controlla_nome(effetto)
    _controlla_nome(str(parametri))
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    item, comp = comp_della_clip(t, traccia, indice_clip)
    base = inizio_comp(comp)
    f = regole()["formato"]
    W, H = f["larghezza"], f["altezza"]
    da, a = int(parametri.get("da", 0)), int(parametri.get("a", item.GetDuration() - 1))
    if not 0 <= da < a <= item.GetDuration():
        raise ErroreToolkit(f"Intervallo {da}-{a} fuori dalla clip (durata {item.GetDuration()}).")

    if effetto == "punch_in":
        # 0.2.19 (6 dic 2026, REEL 021): "zoom" al posto di "scala" -> KeyError; e senza visi si fermava
        # (5 blocchi). Ora "zoom" vale come "scala" e i visi, se mancano, si rilevano da soli sulla clip.
        if "scala" not in parametri and "zoom" not in parametri:
            raise ErroreToolkit("punch_in: manca 'scala' (es. 1.12).")
        scala = float(parametri.get("scala", parametri.get("zoom")))
        centro = parametri.get("centro_px", [W / 2, H / 2])
        visi_auto = False
        if visi is None:
            visi = visi_della_clip(t, item, da, a)
            visi_auto = True
        massimo = scala_massima([v for v in visi if v.get("tipo", "viso") == "viso"], tuple(centro), H, W,
                                regole()["punch_in"]["margine_testa_px"])
        if scala > massimo:
            raise ErroreToolkit(f"Zoom {scala} taglia la testa: massimo {massimo} con questo centro"
                                + (" (visi rilevati in automatico sulla clip)" if visi_auto else "")
                                + ". Usa uno zoom più basso o un centro_px più in alto.")
        tool = inserisci_prima_di_mediaout(comp, comp.AddTool("Transform"))
        # 21 nov 2026 (SIMEL 005): Center uguale al pivot SPOSTAVA tutta l'immagine. Il Center resta al
        # centro del quadro; lo zoom si fa attorno al Pivot.
        tool.SetInput("Pivot", {1: centro[0] / W, 2: 1 - centro[1] / H})
        tool.SetInput("Center", {1: 0.5, 2: 0.5})
        _motion_blur(tool)
        chiave(tool, "Size", [(da, 1.0), (a, scala)], base)
        dettaglio = {"scala": scala, "scala_massima": massimo, "visi_rilevati_auto": visi_auto,
                     "visi_usati": len(visi)}
    elif effetto == "shake":
        amp = float(parametri.get("ampiezza_px", 12))
        xk, yk = [], []
        for k, fr in enumerate(range(da, a + 1, max(1, int(parametri.get("passo", 2))))):
            ang = k * 2.399
            xk.append((fr, 0.5 + amp * math.cos(ang) / W))
            yk.append((fr, 0.5 + amp * math.sin(ang * 1.3) / H))
        xk.append((a, 0.5)); yk.append((a, 0.5))
        salvate = anima_center_nel_testo(item, "Shake", xk, yk, size=float(parametri.get("scala_copertura", 1.05)))
        return {"esito": "ok", "clip": item.GetName(), "effetto": effetto, "dettaglio": {"ampiezza_px": amp},
                "frame_comp_base": base, "comp_salvate": salvate,
                "prossimo_passo": "render_di_prova sul tratto + verifica_render_prova + guardare i frame"}
    elif effetto == "flash":
        tool = inserisci_prima_di_mediaout(comp, comp.AddTool("BrightnessContrast"))
        picco = float(parametri.get("gain", 3.0))
        meta = (da + a) // 2
        chiave(tool, "Gain", [(da, 1.0), (meta, picco), (a, 1.0)], base)
        dettaglio = {"gain_picco": picco}
    elif effetto == "whip":
        direzione = parametri.get("direzione", "sinistra")
        fase = parametri.get("fase", "uscita")
        xk, bk = chiavi_whip(da, a, direzione, fase, float(parametri.get("spostamento", 0.6)),
                             float(parametri.get("blur", 0.3)))
        salvate = anima_center_nel_testo(item, "Whip", xk, [(da, 0.5)], blur=bk)
        return {"esito": "ok", "clip": item.GetName(), "effetto": effetto,
                "dettaglio": {"direzione": direzione, "fase": fase, "frame": [da, a]},
                "frame_comp_base": base, "comp_salvate": salvate,
                "prossimo_passo": "render_di_prova sul tratto + verifica_render_prova + guardare i frame"}
    elif effetto == "blur":
        tool = inserisci_prima_di_mediaout(comp, comp.AddTool("Blur"))
        chiave(tool, "XBlurSize", [(da, float(parametri.get("da_valore", 0))), (a, float(parametri.get("a_valore", 20)))], base)
        dettaglio = {}
    elif effetto == "glow":
        tool = inserisci_prima_di_mediaout(comp, comp.AddTool("SoftGlow"))
        tool.SetInput("Gain", float(parametri.get("gain", 1.0)))
        tool.SetInput("Threshold", float(parametri.get("soglia", 0.7)))
        dettaglio = {}
    elif effetto == "speed_ramp":
        punti = parametri.get("punti")  # [[frame_clip, frame_sorgente], ...]
        if not punti or len(punti) < 2:
            raise ErroreToolkit("speed_ramp vuole almeno due punti [frame_clip, frame_sorgente].")
        tool = inserisci_prima_di_mediaout(comp, comp.AddTool("TimeStretcher"))
        chiave(tool, "SourceTime", [(int(fc), float(base + fs)) for fc, fs in punti], base)
        dettaglio = {"punti": punti}
    else:
        raise ErroreToolkit(f"Effetto '{effetto}' non previsto. Disponibili: punch_in, shake, flash, whip, blur, glow, speed_ramp.")

    salvate = salva_comp_clip(item)
    return {"esito": "ok", "clip": item.GetName(), "effetto": effetto, "dettaglio": dettaglio,
            "frame_comp_base": base, "comp_salvate": salvate,
            "prossimo_passo": "render_di_prova sul tratto + verifica_render_prova + guardare i frame"}


def transizione(impronta: str, indice_taglio: int, tipo: str, durata_frame: int = 8, traccia: int = 1,
                parametri: dict | None = None, nome_timeline: str | None = None) -> dict:
    """Transizione costruita come effetti sulle due clip del taglio (indice_taglio = taglio tra clip n e n+1)."""
    _controlla_nome(tipo)
    parametri = parametri or {}
    t = trova_timeline(nome_timeline)
    items = t.GetItemListInTrack("video", traccia) or []
    if not 1 <= indice_taglio < len(items):
        raise ErroreToolkit(f"Taglio {indice_taglio} non esiste ({len(items)} clip).")
    a_item, b_item = items[indice_taglio - 1], items[indice_taglio]
    if a_item.GetEnd() != b_item.GetStart():
        raise ErroreToolkit("Tra le due clip c'è un buco o una sovrapposizione: sistemare il montaggio prima.")
    mezzo = max(1, durata_frame // 2)
    combinazioni = {
        "whip": [("whip", {"direzione": parametri.get("direzione", "sinistra"), "fase": "uscita",
                           "spostamento": parametri.get("spostamento", 0.6), "blur": parametri.get("blur", 0.3)}),
                 ("whip", {"direzione": parametri.get("direzione", "sinistra"), "fase": "entrata",
                           "spostamento": parametri.get("spostamento", 0.6), "blur": parametri.get("blur", 0.3)})],
        "flash": [("flash", {"gain": parametri.get("gain", 3.0)}), ("flash", {"gain": parametri.get("gain", 3.0)})],
        "zoom": [("punch_in", {"scala": parametri.get("scala", 1.3)}), ("blur", {"da_valore": 15, "a_valore": 0})],
        "blur": [("blur", {"da_valore": 0, "a_valore": 20}), ("blur", {"da_valore": 20, "a_valore": 0})],
    }
    if tipo not in combinazioni:
        raise ErroreToolkit(f"Transizione '{tipo}' non prevista: {sorted(combinazioni)}. Le transizioni native di Resolve si mettono a mano.")
    (eff_a, par_a), (eff_b, par_b) = combinazioni[tipo]
    # ultimi `mezzo` frame della clip in uscita (ultimo frame = durata-1), primi `mezzo` di quella in entrata
    if a_item.GetDuration() <= mezzo + 1 or b_item.GetDuration() <= mezzo + 1:
        raise ErroreToolkit(f"Clip troppo corte per una transizione di {durata_frame} frame.")
    par_a = {**par_a, "da": a_item.GetDuration() - 1 - mezzo, "a": a_item.GetDuration() - 1}
    par_b = {**par_b, "da": 0, "a": mezzo}
    r1 = applica_effetto(impronta, indice_taglio, eff_a, par_a, traccia, parametri.get("visi_a"), nome_timeline)
    from .stato import fotografia
    imp2 = fotografia(nome_timeline)["impronta"]
    r2 = applica_effetto(imp2, indice_taglio + 1, eff_b, par_b, traccia, parametri.get("visi_b"), nome_timeline)
    return {"esito": "ok", "tipo": tipo, "uscita": r1, "entrata": r2,
            "prossimo_passo": "render_di_prova attorno al taglio e controllo frame per frame"}


# ---------------------------------------------------------------- reframe verticale

def orientamento(mpi) -> str:
    res = (mpi.GetClipProperty("Resolution") or "") if mpi else ""
    try:
        w, h = (int(x) for x in res.lower().split("x"))
    except ValueError:
        return "sconosciuto"
    return "orizzontale" if w > h else "verticale"


def clip_orizzontali(nome_timeline: str | None = None) -> dict:
    t = trova_timeline(nome_timeline)
    out = []
    for tr in range(1, (t.GetTrackCount("video") or 0) + 1):
        for i, it in enumerate(t.GetItemListInTrack("video", tr) or [], start=1):
            if orientamento(it.GetMediaPoolItem()) == "orizzontale":
                out.append({"traccia": tr, "indice": i, "nome": it.GetName()})
    return {"esito": "ok" if not out else "da_adattare", "orizzontali": out,
            "regola": "niente clip orizzontali dentro il verticale, neanche su fondo sfocato: pieno schermo verticale"}


def smart_reframe(impronta: str, indici: list[int], traccia: int = 1, nome_timeline: str | None = None) -> dict:
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    items = t.GetItemListInTrack("video", traccia) or []
    fatte, errori = [], []
    for i in indici:
        it = items[i - 1]
        if not hasattr(it, "SmartReframe"):
            raise ErroreToolkit("SmartReframe non disponibile su questa versione dell'API (vedi sondaggio_api).")
        (fatte if it.SmartReframe() else errori).append(it.GetName())
    return {"esito": "ok" if not errori else "parziale", "fatte": fatte, "errori": errori,
            "prossimo_passo": "mappa_zone per controllare che la testa sia intera in ogni clip adattata"}
