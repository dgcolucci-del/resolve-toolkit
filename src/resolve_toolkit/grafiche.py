"""Motion graphic e sottotitoli: zone libere, piano dei sottotitoli, controllo grafiche, Text+ in Fusion.

Regole (preferenze Diego + regole-motion-diego):
- mai sopra visi, loghi o scritte in inquadratura (anche ricamati sui vestiti, anche nei tratti zoomati);
- safe zone: niente testo sopra 250 px e sotto 1470 px, margini laterali;
- sottotitoli tutti alla stessa altezza, poco sopra la safe zone inferiore; interlinea stretta;
- nessuno stile predefinito: ogni reel ha il suo stile, scelto con Diego su 2-3 proposte su frame reali.
"""
from __future__ import annotations

import glob
import os
import time

from PIL import Image, ImageDraw

from . import immagini, visione
from .connessione import ErroreToolkit, progetto, trova_timeline
from .lavoro import registra_file
from .regole import regole
from .stato import verifica_lucchetto


# ---------------------------------------------------------------- geometria

def _scala_box(boxes, w_img, h_img, W, H):
    sx, sy = W / w_img, H / h_img
    return [{**b, "x": b["x"] * sx, "y": b["y"] * sy, "w": b["w"] * sx, "h": b["h"] * sy} for b in boxes]


ALTEZZA_MAX_TESTO_PX = 300   # su 1920: una riga di scritta vera in scena non è più alta


def box_affidabili(boxes: list[dict]) -> list[dict]:
    """Toglie i falsi testi dell'OCR: meno di 3 lettere/cifre ("i)}", "I", "4.1") o riquadri impossibili
    (una "I" alta 1.280 px). 29 nov 2026 (REEL 026): lampade e cornici lette come testo davano "fuori safe
    zone" falsi e azzeravano le fasce libere di C7156/C7160. I visi restano tutti."""
    tenuti = []
    for b in boxes:
        if b.get("tipo") == "testo":
            lettere = sum(ch.isalnum() for ch in (b.get("testo") or ""))
            if lettere < 3 or b["h"] > ALTEZZA_MAX_TESTO_PX:
                continue
        if b.get("tipo") == "scritta":  # 0.2.17: zone di testo non lette (loghi ricamati)
            if b["h"] < 12 or b["w"] < 20 or b["h"] > ALTEZZA_MAX_TESTO_PX:
                continue
        tenuti.append(b)
    return tenuti


def _sovrapposti(a: dict, b: dict) -> bool:
    return not (a["x"] + a["w"] < b["x"] or b["x"] + b["w"] < a["x"] or
                a["y"] + a["h"] < b["y"] or b["y"] + b["h"] < a["y"])


def unisci_scritte(boxes: list[dict], scritte: list[dict]) -> list[dict]:
    """Aggiunge le zone "scritta" che non coincidono già con un testo letto dall'OCR."""
    testi = [b for b in boxes if b.get("tipo") == "testo"]
    return boxes + [s for s in scritte if not any(_sovrapposti(s, t) for t in testi)]


def foglio_fascia(frame_png: list[tuple[int, str]], W: int, H: int, y0: int, y1: int, out: str,
                  per_riga: int = 6) -> str | None:
    """Un'unica immagine con la fascia dei sottotitoli di ogni fotogramma analizzato (ritaglio y0-y1), da
    guardare PRIMA di montare: loghi ricamati e scritte piccole che il riconoscimento non vede (REEL 021)."""
    if not frame_png:
        return None
    larg = 270
    alt = max(1, int((y1 - y0) * larg / W))
    righe = (len(frame_png) + per_riga - 1) // per_riga
    foglio = Image.new("RGB", (per_riga * larg, righe * (alt + 18)), (20, 20, 20))
    d = ImageDraw.Draw(foglio)
    for k, (fr, path) in enumerate(frame_png):
        try:
            img = Image.open(path).convert("RGB").resize((W, H)).crop((0, y0, W, y1)).resize((larg, alt))
        except OSError:
            continue
        x, y = (k % per_riga) * larg, (k // per_riga) * (alt + 18)
        foglio.paste(img, (x, y + 18))
        d.text((x + 4, y + 3), str(fr), fill=(255, 220, 0))
    foglio.save(out)
    return out


def fasce_libere(boxes: list[dict], H: int | None = None, margine: float | None = None) -> list[list[float]]:
    """Fasce orizzontali libere dentro la safe zone, tolti visi e scritte (+ margine)."""
    sz = regole()["safe_zone"]
    margine = regole()["sottotitoli"]["margine_viso_px"] if margine is None else margine
    libere = [[float(sz["alto_px"]), float(sz["basso_px"])]]
    for b in boxes:
        a, z = b["y"] - margine, b["y"] + b["h"] + margine
        nuove = []
        for s, e in libere:
            if z <= s or a >= e:
                nuove.append([s, e])
                continue
            if a > s:
                nuove.append([s, a])
            if z < e:
                nuove.append([z, e])
        libere = nuove
    return [f for f in libere if f[1] - f[0] >= 40]


def intersezione_fasce(liste: list[list[list[float]]]) -> list[list[float]]:
    if not liste:
        return []
    comuni = liste[0]
    for altra in liste[1:]:
        nuove = []
        for s1, e1 in comuni:
            for s2, e2 in altra:
                s, e = max(s1, s2), min(e1, e2)
                if e - s >= 40:
                    nuove.append([s, e])
        comuni = nuove
    return comuni


def _anteprima(path_frame, boxes, W, H, out):
    img = Image.open(path_frame).convert("RGB").resize((W, H))
    d = ImageDraw.Draw(img, "RGBA")
    sz = regole()["safe_zone"]
    d.rectangle([0, 0, W, sz["alto_px"]], fill=(255, 0, 0, 70))
    d.rectangle([0, sz["basso_px"], W, H], fill=(255, 0, 0, 70))
    d.rectangle([0, 0, sz["lato_sinistro_px"], H], fill=(255, 0, 0, 40))
    d.rectangle([W - sz["lato_destro_px"], 0, W, H], fill=(255, 0, 0, 40))
    for b in boxes:
        colore = {"viso": (255, 200, 0, 255), "scritta": (255, 60, 200, 255)}.get(b["tipo"], (0, 200, 255, 255))
        d.rectangle([b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]], outline=colore, width=5)
    img.save(out)
    return out


# ---------------------------------------------------------------- mappa delle zone

TEMPO_MAX_MAPPA_S = 50  # il ponte col Mac chiude a 80 s (23 nov 2026: la prima chiamata su 12 clip è scaduta)


def _tracce_sopra(t, traccia: int) -> list[int]:
    return list(range(traccia + 1, (t.GetTrackCount("video") or 0) + 1))


def _nascondi_tracce(t, tracce: list[int]) -> list[int]:
    """Spegne le tracce video sopra quella analizzata (sottotitoli/grafiche già messi) e restituisce quelle
    davvero spente, da riaccendere dopo. 29 nov 2026 (REEL 019): l'OCR leggeva come scritte i nostri sottotitoli."""
    spente = []
    for n in tracce:
        try:
            if t.GetIsTrackEnabled("video", n) and t.SetTrackEnable("video", n, False):
                spente.append(n)
        except Exception:  # noqa: BLE001 - versione senza questi metodi: si filtra solo il testo
            pass
    return spente


def _riaccendi_tracce(t, tracce: list[int]) -> list[int]:
    non_riaccese = []
    for n in tracce:
        try:
            if not t.SetTrackEnable("video", n, True):
                non_riaccese.append(n)
        except Exception:  # noqa: BLE001
            non_riaccese.append(n)
    return non_riaccese


def _filtra_testi_ignorati(boxes: list[dict], testi_da_ignorare: list[str]) -> list[dict]:
    if not testi_da_ignorare:
        return boxes
    parole = {w.upper().strip(".,!?;:'\"") for t_ in testi_da_ignorare for w in t_.split() if len(w) > 1}
    out = []
    for b in boxes:
        if b.get("tipo") == "testo":
            letto = {w.upper().strip(".,!?;:'\"") for w in (b.get("testo") or "").split()}
            if letto and letto <= parole:
                continue
        out.append(b)
    return out


def mappa_zone(nome_timeline: str | None = None, campioni_per_clip: int = 3, traccia: int = 1,
               da_clip: int = 1, frame: list[int] | None = None, nascondi_tracce_sopra: bool = True,
               testi_da_ignorare: list[str] | None = None) -> dict:
    """Fotogrammi della timeline (quindi con zoom e reframe già applicati), visi e scritte per clip,
    fasce libere per clip e fascia comune per tutti i sottotitoli.
    frame: fotogrammi in più (relativi all'inizio timeline) da analizzare, es. inizio/metà/fine di OGNI riga di
    sottotitolo. 29 nov 2026 (REEL 019): con 3 campioni a clip il logo ricamato che scendeva nella fascia
    (clip 10, frame 888-930) non era stato visto.
    nascondi_tracce_sopra: le tracce video sopra quella analizzata si spengono durante l'export e si riaccendono.
    testi_da_ignorare: righe di sottotitolo già in timeline, da non contare come scritte in scena.
    Se il tempo stringe si ferma prima degli 80 s del ponte e risponde "parziale" con continua_da:
    richiamare con da_clip=continua_da (le clip già fatte restano nel file della mappa)."""
    t = trova_timeline(nome_timeline)
    progetto().SetCurrentTimeline(t)
    f = regole()["formato"]
    W, H = f["larghezza"], f["altezza"]
    import json
    cartella = os.path.join(immagini.CARTELLA_TEMP, "zone", t.GetName().replace("/", "_"))
    os.makedirs(cartella, exist_ok=True)
    file_mappa = os.path.join(cartella, "mappa.json")
    per_clip, motori = [], set()
    if da_clip > 1 and os.path.exists(file_mappa):
        with open(file_mappa) as fm:
            salvata = json.load(fm)
        per_clip = [c for c in salvata.get("clip", []) if c["indice"] < da_clip]
        motori = set(salvata.get("motore", []))
    t0 = time.time()
    inizio_tl = t.GetStartFrame()
    extra = sorted({inizio_tl + int(x) for x in (frame or [])})
    items = t.GetItemListInTrack("video", traccia) or []
    continua_da = None
    frame_fascia = []
    spente = _nascondi_tracce(t, _tracce_sopra(t, traccia)) if nascondi_tracce_sopra else []
    try:
        for i, item in enumerate(items, start=1):
            if i < da_clip:
                continue
            if time.time() - t0 > TEMPO_MAX_MAPPA_S:
                continua_da = i
                break
            a, b = item.GetStart(), item.GetEnd()
            frames = {a + (b - a) * (k + 1) // (campioni_per_clip + 1) for k in range(campioni_per_clip)}
            frames |= {x for x in extra if a <= x < b}
            boxes_clip, fasce_clip, anteprime = [], [], []
            for fr in sorted(frames):
                p = immagini.esporta_frame(t, fr, os.path.join(cartella, f"{i:03d}_{fr}.png"))
                registra_file(p, "frame per mappa zone")
                w_img, h_img = Image.open(p).size
                r = visione.rileva(p)
                motori.add(r["motore"])
                sz_ = regole()["safe_zone"]
                scritte = visione.scritte_nella_fascia(p, sz_["alto_px"] * h_img / H, sz_["basso_px"] * h_img / H)
                if scritte is not None:
                    motori.add("Apple Vision zone di testo")
                tutti = _scala_box(r["box"], w_img, h_img, W, H)
                bx = box_affidabili(unisci_scritte(tutti, _scala_box(scritte or [], w_img, h_img, W, H)))
                frame_fascia.append((fr - inizio_tl, p))
                bx = _filtra_testi_ignorati(bx, testi_da_ignorare or [])
                boxes_clip += [{**x, "frame": fr} for x in bx]
                fasce_clip.append(fasce_libere(bx))
                ant = _anteprima(p, bx, W, H, p.replace(".png", "_zone.png"))
                registra_file(ant, "anteprima zone")
                anteprime.append(ant)
            libere = intersezione_fasce(fasce_clip)
            per_clip.append({"indice": i, "nome": item.GetName(), "inizio": a, "fine": b, "box": boxes_clip,
                             "fasce_libere": libere, "frame_analizzati": len(frames), "anteprime": anteprime})
    finally:
        non_riaccese = _riaccendi_tracce(t, spente)
    if non_riaccese:
        raise ErroreToolkit(f"ATTENZIONE: le tracce video {non_riaccese} sono rimaste spente dopo la mappa: "
                            "riaccenderle a mano (pagina Edit, icona della traccia).")
    comune = intersezione_fasce([c["fasce_libere"] for c in per_clip])
    testo_ok = "Apple Vision" in motori
    sz_ = regole()["safe_zone"]
    y_f0 = int(comune[-1][0]) - 80 if comune else int(sz_["basso_px"]) - 420
    y_f1 = int(comune[-1][1]) + 30 if comune else int(sz_["basso_px"]) + 30
    foglio = foglio_fascia(frame_fascia, W, H, max(0, y_f0), min(H, y_f1),
                           os.path.join(cartella, f"foglio_fascia_{da_clip:03d}.png"))
    if foglio:
        registra_file(foglio, "foglio fascia sottotitoli")
    with open(file_mappa, "w") as fm:
        json.dump({"clip": per_clip, "motore": sorted(motori)}, fm)
    if continua_da:
        return {"esito": "parziale", "fatte": len(per_clip), "totale": len(items), "continua_da": continua_da,
                "prossimo_passo": f"richiama mappa_zone con da_clip={continua_da} (stessi frame e testi)",
                "tracce_spente_e_riaccese": spente, "clip": per_clip, "foglio_fascia": foglio}
    return {
        "esito": "ok",
        "fps": t.GetSetting("timelineFrameRate"),
        "inizio_timeline": inizio_tl,
        "motore": sorted(motori),
        "fascia_comune": comune,
        "tracce_spente_e_riaccese": spente,
        "clip": per_clip,
        "da_confermare_a_occhio": "loghi ricamati e scritte piccole" if testo_ok else
                                  "SCRITTE E LOGHI NON RILEVATI (manca Apple Vision): guardare tutte le anteprime",
        "foglio_fascia": foglio,
        "prossimo_passo": "guardare foglio_fascia (fascia dei sottotitoli di ogni fotogramma) prima di montare: "
                          "riquadri viola = zone di testo non lette (loghi ricamati)",
    }


def frame_delle_righe(righe: list[dict], fps: float = 25.0) -> list[int]:
    """Inizio, metà e fine di ogni riga (tempi in secondi dall'inizio timeline) da passare a mappa_zone(frame=...)."""
    out = set()
    for r in righe:
        a, b = r["inizio_s"], r["fine_s"]
        for s_ in (a, (a + b) / 2, max(a, b - 1 / fps)):
            out.add(int(round(s_ * fps)))
    return sorted(out)


# ---------------------------------------------------------------- piano sottotitoli

def _larghezza_testo(testo: str, altezza_testo_px: float, stile: dict) -> float:
    """Stima della larghezza: stile["larghezza_carattere"] = larghezza media di un carattere in frazioni
    dell'altezza (Barlow/Archivo Narrow maiuscolo circa 0,45; font larghi 0,6). Più margine laterale."""
    return len(testo) * altezza_testo_px * float(stile.get("larghezza_carattere", 0.5))


def _spezza(g: list[dict]) -> tuple[list[dict], list[dict]]:
    """Divide un gruppo di parole in due, il più possibile in parti uguali per caratteri."""
    tot = sum(len(w["testo"]) + 1 for w in g)
    acc, k = 0, 1
    for i, w in enumerate(g[:-1], start=1):
        acc += len(w["testo"]) + 1
        k = i
        if acc >= tot / 2:
            break
    return g[:k], g[k:]


def piano_sottotitoli(parole: list[dict], stile: dict, zone: dict, altezza_testo_px: float,
                      max_caratteri: int = 22, pausa_a_capo_s: float = 0.35, y_centro_px: float | None = None) -> dict:
    """parole: [{"testo","inizio_s","fine_s"}] da trascrizione corretta sull'audio vero (tempi dall'inizio timeline).
    stile: OBBLIGATORIO, scelto con Diego per questo reel (font, colori, animazione; facoltativo larghezza_carattere).
    y_centro_px: altezza scelta con Diego (se manca: poco sopra la safe zone inferiore, scelta del 9 nov 2026).
    Regola del 29 nov 2026 (REEL 019): sottotitoli SEMPRE centrati, mai spostati di lato. Se un viso o un logo
    entra nella fascia, la riga si ACCORCIA (si spezza in righe più corte) finché sta nello spazio libero al centro.
    zone: risultato di mappa_zone, meglio se fatto con frame=frame_delle_righe(...)."""
    if not stile or not stile.get("font"):
        raise ErroreToolkit("Manca lo stile di questo reel: niente stili fissi, sceglierlo con Diego (2-3 proposte su frame reali).")
    if stile.get("interlinea", 1.0) > regole()["sottotitoli"]["interlinea_max"]:
        raise ErroreToolkit("Interlinea troppo larga: Diego la vuole stretta.")
    sz = regole()["safe_zone"]
    W = regole()["formato"]["larghezza"]
    if y_centro_px is None:
        y_centro_px = sz["basso_px"] - 10 - altezza_testo_px / 2
    if not (sz["alto_px"] + altezza_testo_px / 2 <= y_centro_px <= sz["basso_px"] - altezza_testo_px / 2):
        raise ErroreToolkit(f"Altezza {y_centro_px} fuori dalla safe zone ({sz['alto_px']}-{sz['basso_px']} px).")
    fps = float(zone.get("fps") or 25)
    inizio_tl = zone.get("inizio_timeline") or 0
    m = regole()["sottotitoli"]["margine_viso_px"]
    a_fascia, z_fascia = y_centro_px - altezza_testo_px / 2 - m, y_centro_px + altezza_testo_px / 2 + m

    gruppi, corrente = [], []
    for p in parole:
        testo = " ".join(w["testo"] for w in corrente + [p]).strip()
        pausa = corrente and p["inizio_s"] - corrente[-1]["fine_s"] > pausa_a_capo_s
        if corrente and (len(testo) > max_caratteri or pausa or corrente[-1]["testo"].rstrip()[-1:] in ".?!"):
            gruppi.append(corrente)
            corrente = []
        corrente.append(p)
    if corrente:
        gruppi.append(corrente)

    def box_nella_fascia(inizio, fine):
        """Box (visi e scritte) dei fotogrammi analizzati dentro il tempo della riga e dentro la fascia."""
        out = []
        for c in zone.get("clip", []):
            for b in c["box"]:
                t_box = (b.get("frame", c["inizio"]) - inizio_tl) / fps
                dentro = inizio - 0.5 / fps <= t_box <= fine + 0.5 / fps if "frame" in b else \
                    not ((c["fine"] - inizio_tl) / fps <= inizio or (c["inizio"] - inizio_tl) / fps >= fine)
                if dentro and b["y"] < z_fascia and b["y"] + b["h"] > a_fascia:
                    out.append(b)
        return out

    def mezza_larghezza_libera(boxes):
        """Metà della larghezza libera attorno al centro (il testo è centrato): limite = box più vicino al centro."""
        if any(b["x"] <= W / 2 <= b["x"] + b["w"] for b in boxes):
            return 0.0
        lim = W / 2 - max(sz["lato_sinistro_px"], sz["lato_destro_px"])
        for b in boxes:
            d = (b["x"] - W / 2) if b["x"] > W / 2 else (W / 2 - (b["x"] + b["w"]))
            lim = min(lim, d - m)
        return max(0.0, lim)

    piano, da_decidere, accorciate = [], [], 0
    coda = list(gruppi)
    while coda:
        g = coda.pop(0)
        inizio, fine = g[0]["inizio_s"], g[-1]["fine_s"]
        testo = " ".join(w["testo"] for w in g)
        boxes = box_nella_fascia(inizio, fine)
        libero = mezza_larghezza_libera(boxes)
        serve = _larghezza_testo(testo, altezza_testo_px, stile) / 2
        if serve > libero:
            if len(g) > 1:
                prima, dopo = _spezza(g)
                coda[0:0] = [prima, dopo]
                accorciate += 1
                continue
            da_decidere.append({"testo": testo, "inizio_s": inizio, "motivo":
                                "viso o logo al centro della fascia: neanche una parola sola ci sta" if libero == 0
                                else "parola troppo larga per lo spazio libero al centro"})
        piano.append({"testo": testo, "inizio_s": inizio, "fine_s": fine, "parole": g,
                      "y_centro_px": round(y_centro_px), "allineamento": "centro",
                      "mezza_larghezza_libera_px": round(libero)})
    return {"esito": "ok" if not da_decidere else "da_decidere_con_diego", "da_decidere": da_decidere,
            "stile": stile, "y_centro_px": round(y_centro_px), "righe": piano, "righe_accorciate": accorciate,
            "margini_laterali_px": [sz["lato_sinistro_px"], W - sz["lato_destro_px"]],
            "nota": "Stessa altezza e SEMPRE centrati (29 nov 2026). Dove c'era un viso o un logo nella fascia la "
                    "riga è stata accorciata. 'da_decidere': nemmeno una parola ci sta, scegliere con Diego "
                    "un'altra altezza per tutto il reel (mai spostare di lato)."}


# ---------------------------------------------------------------- controllo grafiche sul render

def controllo_grafiche(frame: list[str]) -> dict:
    """Su frame del render di prova: ogni testo dentro la safe zone e lontano dai visi."""
    f = regole()["formato"]
    sz = regole()["safe_zone"]
    W, H = f["larghezza"], f["altezza"]
    risultati, problemi, motore, dubbi = [], [], set(), []
    for path in frame:
        w_img, h_img = Image.open(path).size
        r = visione.rileva(path)
        motore.add(r["motore"])
        bx = box_affidabili(_scala_box(r["box"], w_img, h_img, W, H))
        visi = [b for b in bx if b["tipo"] == "viso"]
        testi = [b for b in bx if b["tipo"] == "testo"]
        for tb in testi:
            # 0.2.19 (5 dic 2026, Piero Angela 005): 'Jii,' / 'Jli.,' (lettura sbagliata di un pezzo di grafica)
            # segnalato 3 volte come testo fuori safe zone. Meno di 3 lettere = non è un testo leggibile.
            # (box_affidabili ne toglie già con meno di 3 caratteri; questi ne hanno 3 ma non sono parole).
            # Testi di 4 lettere o meno con punteggiatura/minuscole miste vanno a "dubbi": da guardare, non bloccano.
            parola = str(tb.get("testo", ""))
            lettere = sum(ch.isalpha() for ch in parola)
            sospetto = lettere <= 4 and not (parola.strip(" .,!?").isupper() and parola.strip(" .,!?").isalpha())
            if sospetto:
                dubbi.append(f"{os.path.basename(path)}: '{parola}' (lettura incerta: guardare il frame)")
                continue
            if tb["y"] < sz["alto_px"] or tb["y"] + tb["h"] > sz["basso_px"] \
                    or tb["x"] < sz["lato_sinistro_px"] or tb["x"] + tb["w"] > W - sz["lato_destro_px"]:
                problemi.append(f"{os.path.basename(path)}: '{tb['testo']}' fuori safe zone")
            for v in visi:
                if not (tb["x"] + tb["w"] < v["x"] or tb["x"] > v["x"] + v["w"]
                        or tb["y"] + tb["h"] < v["y"] or tb["y"] > v["y"] + v["h"]):
                    problemi.append(f"{os.path.basename(path)}: '{tb['testo']}' sopra un viso")
        risultati.append({"frame": path, "testi": len(testi), "visi": len(visi)})
    affidabile = "Apple Vision" in motore
    return {"esito": ("ok" if not problemi else "da_correggere") if affidabile else "non_verificabile",
            "problemi": problemi, "dubbi": dubbi, "frame": risultati, "motore": sorted(motore),
            "nota": None if affidabile else "Senza Apple Vision il testo non si rileva: controllo a occhio obbligatorio."}


def colori_overlay(file_overlay: str, file_render: str, secondi: list[float], inizio_overlay_s: float = 0.0,
                   soglia: int = 20) -> dict:
    """Confronta i colori di un overlay con alfa (sottotitoli, telefoni, loghi) con lo stesso punto del render.
    23 nov 2026 (REEL 017): con il CST di uscita sulla timeline l'arancio dei sottotitoli (255,170,0) usciva giallo
    (244,242,59) e il navy dei telefoni viola; si è risolto con un nodo CST Rec.709/Gamma 2.2 -> DWG/DI sulle
    clip dell'overlay. secondi = tempi nel render; inizio_overlay_s = dove parte l'overlay in timeline."""
    import subprocess
    import tempfile

    import numpy as np

    from . import audio
    tmp = tempfile.mkdtemp(prefix="colori_overlay_")
    risultati, problemi = [], []
    for k, sec in enumerate(secondi):
        po, pr = os.path.join(tmp, f"o{k}.png"), os.path.join(tmp, f"r{k}.png")
        subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-ss", str(max(0.0, sec - inizio_overlay_s)), "-i",
                        file_overlay, "-frames:v", "1", "-pix_fmt", "rgba", po], check=True, timeout=60)
        subprocess.run([audio._ffmpeg(), "-y", "-v", "error", "-ss", str(sec), "-i", file_render,
                        "-frames:v", "1", pr], check=True, timeout=60)
        o = np.asarray(Image.open(po).convert("RGBA"), dtype=np.int32)
        r = np.asarray(Image.open(pr).convert("RGB").resize((o.shape[1], o.shape[0])), dtype=np.int32)
        pieni = o[..., 3] == 255
        if pieni.sum() < 200:
            risultati.append({"secondo": sec, "nota": "overlay vuoto in questo punto"})
            continue
        q = (o[..., :3] // 32)[pieni]
        chiavi, conte = np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], return_counts=True)
        colori = []
        for chiave in chiavi[np.argsort(-conte)][:4]:
            m = pieni & ((o[..., 0] // 32) * 64 + (o[..., 1] // 32) * 8 + (o[..., 2] // 32) == chiave)
            if m.sum() < 300:
                continue
            atteso = o[..., :3][m].mean(0)
            uscito = r[m].mean(0)
            scarto = int(np.abs(atteso - uscito).max())
            colori.append({"atteso": [int(v) for v in atteso], "uscito": [int(v) for v in uscito], "scarto": scarto})
            if scarto > soglia:
                problemi.append(f"{sec}s: {[int(v) for v in atteso]} esce {[int(v) for v in uscito]}")
        risultati.append({"secondo": sec, "colori": colori})
    return {"esito": "ok" if not problemi else "colori_cambiati", "problemi": problemi, "punti": risultati,
            "rimedio": None if not problemi else
            "Nodo CST sulla clip dell'overlay (pagina Color): Rec.709 / Gamma 2.2 -> DaVinci Wide Gamut / "
            "DaVinci Intermediate, tone mapping DaVinci, gamut None. Poi render di prova e rimisura."}


def verifica_font(nome: str) -> dict:
    cartelle = [os.path.expanduser("~/Library/Fonts"), "/Library/Fonts", "/System/Library/Fonts"]
    trovati = [p for c in cartelle for p in glob.glob(os.path.join(c, "**", "*"), recursive=True)
               if nome.lower().replace(" ", "") in os.path.basename(p).lower().replace(" ", "").replace("-", "")]
    return {"esito": "ok" if trovati else "non_trovato", "font": nome, "file": trovati[:10],
            "nota": "Se è installato, controllare anche che compaia nell'elenco del Text+ in Resolve."}


# ---------------------------------------------------------------- Text+ in Fusion

def crea_titolo_fusion(impronta: str, indice_clip: int, testo: str, stile: dict, centro_px: list[float],
                       traccia: int = 1, nome_timeline: str | None = None) -> dict:
    """Aggiunge un Text+ (con Merge) alla comp della clip. stile: font, stile_font, size_fusion,
    colore [r,g,b] 0-1, interlinea. La dimensione in Fusion va verificata sul render di prova."""
    from .effetti import comp_della_clip, inserisci_prima_di_mediaout, salva_comp_clip
    if not stile or not stile.get("font"):
        raise ErroreToolkit("Manca lo stile di questo reel (nessuno stile fisso).")
    if stile.get("interlinea", 1.0) > regole()["sottotitoli"]["interlinea_max"]:
        raise ErroreToolkit("Interlinea troppo larga: Diego la vuole stretta.")
    sz, f = regole()["safe_zone"], regole()["formato"]
    x, y = centro_px
    if not (sz["lato_sinistro_px"] <= x <= f["larghezza"] - sz["lato_destro_px"] and sz["alto_px"] <= y <= sz["basso_px"]):
        raise ErroreToolkit(f"Centro {centro_px} fuori dalla safe zone.")
    verifica_lucchetto(impronta, nome_timeline)
    t = trova_timeline(nome_timeline)
    item, comp = comp_della_clip(t, traccia, indice_clip)
    txt = comp.AddTool("TextPlus")
    txt.SetInput("StyledText", testo)
    txt.SetInput("Font", stile["font"])
    if stile.get("stile_font"):
        txt.SetInput("Style", stile["stile_font"])
    if stile.get("size_fusion"):
        txt.SetInput("Size", float(stile["size_fusion"]))
    txt.SetInput("LineSpacing", float(stile.get("interlinea", 0.9)))
    txt.SetInput("Center", {1: x / f["larghezza"], 2: 1 - y / f["altezza"]})
    if stile.get("colore"):
        for canale, v in zip(("Red1", "Green1", "Blue1"), stile["colore"]):
            txt.SetInput(canale, float(v))
    merge = comp.AddTool("Merge")
    inserisci_prima_di_mediaout(comp, merge, ingresso="Background")
    merge.ConnectInput("Foreground", txt)
    salvato = salva_comp_clip(item)
    return {"esito": "ok", "clip": item.GetName(), "comp_salvata": salvato,
            "prossimo_passo": "render_di_prova sul tratto e controllo_grafiche sui frame"}
