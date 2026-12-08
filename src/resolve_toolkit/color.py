"""Color: lettura delle catene di nodi, uniformità, cancello degli scope, gruppi colore.

Regole (colorist-davinci-master, 1 / 12 / 17 / 19 nov 2026):
- la color si fa clip per clip nella pagina Color guardando gli scope sul PHL: il toolkit NON corregge;
- niente copie di grade via script/DRX, niente LUT/CDL come scorciatoia (i comandi non esistono);
- progetti DaVinci YRGB non gestiti (ingresso Rec.709, timeline DWG/Intermediate): l'esposizione si fa con
  OFFSET in un nodo "Use timeline", NON col Gain in Linear, che qui satura (pelle 0,64 → 0,95, 20 nov 2026);
- prima di correggere: sorgente senza nodi + catena adatta a quella clip;
- "color completa" solo se ogni clip ha il controllo scope registrato dopo l'ultima modifica.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

from . import immagini
from .connessione import ErroreToolkit, progetto, trova_timeline
from .lavoro import _file_progetto, _json_leggi, _json_scrivi, registra_file
from .stato import verifica_lucchetto

FAMIGLIE_LOG = {
    "slog3": ["slog3", "s-log3", "s log3", "slog 3"],
    "slog2": ["slog2", "s-log2"],
    "dlog": ["dlog", "d-log", "d log"],
    "vlog": ["vlog", "v-log"],
    "clog": ["clog", "c-log"],
    "hlg": ["hlg"],
}
CHIAVI_SORGENTE = ("gamma", "color", "camera", "codec", "resolution", "fps", "log")


def _famiglie(testo: str) -> set[str]:
    t = testo.lower()
    return {f for f, nomi in FAMIGLIE_LOG.items() if any(n in t for n in nomi)}


def _clip_video(t):
    for tr in range(1, (t.GetTrackCount("video") or 0) + 1):
        for i, item in enumerate(t.GetItemListInTrack("video", tr) or [], start=1):
            yield tr, i, item


def _catena(item) -> dict:
    if not hasattr(item, "GetNodeGraph"):
        return {"disponibile": False}
    g = item.GetNodeGraph()
    if not g:
        return {"disponibile": False}
    nodi = []
    for n in range(1, (g.GetNumNodes() or 0) + 1):
        nodi.append({
            "nodo": n,
            "etichetta": g.GetNodeLabel(n) if hasattr(g, "GetNodeLabel") else None,
            "lut": g.GetLUT(n) if hasattr(g, "GetLUT") else None,
            "strumenti": g.GetToolsInNode(n) if hasattr(g, "GetToolsInNode") else None,
            "acceso": g.GetNodeEnabled(n) if hasattr(g, "GetNodeEnabled") else None,
        })
    gruppo = item.GetColorGroup() if hasattr(item, "GetColorGroup") else None
    return {"disponibile": True, "numero_nodi": len(nodi), "nodi": nodi,
            "gruppo": gruppo.GetName() if gruppo else None}


def impronta_grade(catena: dict) -> str:
    return hashlib.sha256(json.dumps(catena, sort_keys=True, default=str).encode()).hexdigest()[:12]


def stato_color(nome_timeline: str | None = None) -> dict:
    t = trova_timeline(nome_timeline)
    clip, avvisi = [], []
    for tr, i, item in _clip_video(t):
        mpi = item.GetMediaPoolItem()
        props = (mpi.GetClipProperty() or {}) if mpi else {}
        sorgente = {k: v for k, v in props.items() if any(c in k.lower() for c in CHIAVI_SORGENTE) and v}
        catena = _catena(item)
        testo_catena = json.dumps(catena.get("nodi", []), default=str)
        fam_catena, fam_sorgente = _famiglie(testo_catena), _famiglie(json.dumps(sorgente))
        voce = {"traccia": tr, "indice": i, "nome": item.GetName(), "id": item.GetUniqueId(),
                "sorgente": sorgente, "catena": catena, "impronta_grade": impronta_grade(catena)}
        if fam_catena and fam_sorgente and not fam_catena & fam_sorgente:
            avvisi.append(f"{item.GetName()}: catena {sorted(fam_catena)} ma sorgente {sorted(fam_sorgente)}: catena NON adatta.")
        elif fam_catena and not fam_sorgente:
            avvisi.append(f"{item.GetName()}: catena {sorted(fam_catena)}, sorgente senza indicazione di log: verificare la sorgente senza nodi.")
        elif fam_sorgente and not fam_catena:
            avvisi.append(f"{item.GetName()}: sorgente {sorted(fam_sorgente)} senza trasformazione colore riconoscibile nei nodi.")
        clip.append(voce)
    conteggi = {}
    for c in clip:
        n = c["catena"].get("numero_nodi")
        conteggi[n] = conteggi.get(n, 0) + 1
    scienza = str(progetto().GetSetting("colorScienceMode") or "")
    if scienza == "davinciYRGB":
        avvisi.append("Progetto YRGB non gestito: esposizione con OFFSET in un nodo 'Use timeline'. "
                      "Il Gain in un nodo Linear qui satura (pelle 0,64 → 0,95, REEL 003, 20 nov 2026).")
    return {"esito": "ok" if not avvisi else "da_verificare", "clip": clip, "avvisi": avvisi,
            "nodi_per_clip": conteggi, "color_science": scienza,
            "nota": "Le etichette dei nodi aiutano: chiamare i nodi (CST, bilanciamento, HSV, pelle) rende il controllo affidabile."}


def _abilitata(item) -> bool:
    try:
        return item.GetClipEnabled() is not False
    except AttributeError:
        return True


def _tratti_visibili(t, tr, item) -> list[tuple[int, int]]:
    """Tratti [a, b) in cui la clip è in cima: le tracce sopra (abilitate) la coprono.
    20 nov 2026: le clip di V1 sotto i B-roll di V2 davano le misure del B-roll."""
    liberi = [(item.GetStart(), item.GetEnd())]
    for sopra in range(tr + 1, (t.GetTrackCount("video") or 0) + 1):
        if hasattr(t, "GetIsTrackEnabled") and t.GetIsTrackEnabled("video", sopra) is False:
            continue
        for alto in t.GetItemListInTrack("video", sopra) or []:
            if not _abilitata(alto) or _e_overlay(alto):
                continue
            a2, b2 = alto.GetStart(), alto.GetEnd()
            nuovi = []
            for a, b in liberi:
                if b2 <= a or a2 >= b:
                    nuovi.append((a, b))
                    continue
                if a < a2:
                    nuovi.append((a, a2))
                if b2 < b:
                    nuovi.append((b2, b))
            liberi = nuovi
    return [x for x in liberi if x[1] - x[0] >= 3]


def _e_overlay(item) -> bool:
    """Sottotitoli/grafiche con alfa sopra il girato non coprono la clip ai fini della color."""
    mpi = item.GetMediaPoolItem() if hasattr(item, "GetMediaPoolItem") else None
    nome = (item.GetName() or "").lower()
    if any(k in nome for k in ("sottotitol", "overlay", "grafic", "titolo", "text+", "fusion title")):
        return True
    if mpi:
        props = mpi.GetClipProperty() or {}
        if str(props.get("Alpha mode", "")).lower() not in ("", "none"):
            return True
    return False


PAROLE_GRAFICA = ("lightleak", "light_leak", "light leak", "leak", "endcard", "end card", "end_card", "logo",
                  "flare", "film burn", "filmburn", "bokeh", "particelle")


def _e_grafica(item) -> bool:
    """Light leak, endcard, loghi e altre grafiche: non sono girato da uniformare.
    29 nov 2026 (REEL 026): light leak su V2 ed endcard comparivano sempre tra le clip "fuori media"."""
    nome = (item.GetName() or "").lower()
    if any(k in nome for k in PAROLE_GRAFICA):
        return True
    mpi = item.GetMediaPoolItem() if hasattr(item, "GetMediaPoolItem") else None
    f = (mpi.GetClipProperty("File Path") or "") if mpi else ""
    if "/grafiche/" in f.lower():
        return True
    try:
        modo = item.GetProperty("CompositeMode")
    except Exception:  # noqa: BLE001
        modo = None
    return modo not in (None, 0, "0", "Normal")


def etichetta(tr: int, i: int, item) -> str:
    return f"V{tr}_{i:03d}_{item.GetName()}"


def uniformita(nome_timeline: str | None = None, cartella: str = "") -> dict:
    """Un fotogramma per clip video, preso a metà del tratto più lungo in cui la clip è VISIBILE (non coperta
    da tracce sopra), misure e clip fuori dalla mediana. Le clip interamente coperte sono elencate a parte."""
    t = trova_timeline(nome_timeline)
    progetto().SetCurrentTimeline(t)
    cartella = cartella or os.path.join(immagini.CARTELLA_TEMP, "uniformita", time.strftime("%Y%m%d-%H%M%S"))
    misure, file, coperte, ids, grafiche = {}, {}, [], {}, []
    for tr, i, item in _clip_video(t):
        if _e_overlay(item):
            continue
        if _e_grafica(item):
            grafiche.append(etichetta(tr, i, item))
            continue
        nome = etichetta(tr, i, item)
        tratti = _tratti_visibili(t, tr, item)
        if not tratti:
            coperte.append(nome)
            continue
        a, b = max(tratti, key=lambda x: x[1] - x[0])
        path = immagini.esporta_frame(t, (a + b) // 2, os.path.join(cartella, nome + ".png"))
        registra_file(path, "frame per controllo uniformità color")
        try:
            from . import visione
            visi = [b for b in visione.rileva(path)["box"] if b["tipo"] == "viso"]
        except Exception:  # noqa: BLE001 - senza visione si misura come prima
            visi = []
        misure[nome] = immagini.analizza_colore(immagini.carica_rgb(path), visi)
        file[nome] = path
        ids[nome] = item.GetUniqueId()
    return {"esito": "ok", "misure": misure, "fuori_media": immagini.fuori_media(misure), "file": file,
            "id": ids, "coperte_interamente": coperte, "grafiche_escluse": grafiche,
            "nota": "Le etichette (V1_003_nome) e gli id valgono anche in registra_controllo_scope e segna_modifica_color.",
            "attenzione": "Questi numeri NON sostituiscono gli scope di Resolve: servono solo a sapere dove guardare."}


def _risolvi_clip(t, riferimento: str) -> list:
    """Accetta id unico, etichetta 'V1_003_nome' o nome. Col nome: TUTTE le clip con quel nome."""
    rif = riferimento.strip()
    tutte = list(_clip_video(t))
    per_id = [it for _, _, it in tutte if it.GetUniqueId() == rif]
    if per_id:
        return per_id
    m = re.match(r"^V(\d+)_(\d+)_(.*)$", rif)
    if m:
        tr, i = int(m.group(1)), int(m.group(2))
        per_etichetta = [it for t_, i_, it in tutte if t_ == tr and i_ == i]
        if per_etichetta:
            # 0.2.19 (5 dic 2026, Piero Angela 005): l'etichetta "V1_008_C7541" non combaciava con "C7541.MP4"
            # (estensione) e segna_modifica_color si fermava: 28 minuti persi. Si confronta senza estensione.
            if os.path.splitext(per_etichetta[0].GetName() or "")[0].lower() != os.path.splitext(m.group(3))[0].lower():
                raise ErroreToolkit(f"In V{tr} posizione {i} c'è '{per_etichetta[0].GetName()}', non '{m.group(3)}': "
                                    "la timeline è cambiata, rifai uniformita_color.")
            return per_etichetta
    per_nome = [it for _, _, it in tutte if it.GetName() == rif]
    if not per_nome:
        # 22 nov 2026: "foglia" per Green_Leaf_... Si accetta una parte del nome solo se è UNA clip sola.
        parziali = [it for _, _, it in tutte if rif.lower() in (it.GetName() or "").lower()]
        if len({it.GetName() for it in parziali}) == 1:
            return parziali
        nomi = sorted({etichetta(t_, i_, it) for t_, i_, it in tutte})
        raise ErroreToolkit(f"Clip '{riferimento}' non trovata (né come id, né come etichetta, né come nome o parte "
                            f"del nome). Clip in timeline: {nomi}")
    return per_nome


# ---------------------------------------------------------------- cancello degli scope

def _registro():
    return _file_progetto("scope")


def registra_controllo_scope(nome_clip: str, parade: str, waveform: str, vectorscope: str,
                             esito: str, pelle: str = "", rumore: str = "", screenshot: str = "",
                             nome_timeline: str | None = None, eccezione: str = "") -> dict:
    """Da chiamare DOPO aver guardato gli scope di Resolve sul PHL per quella clip."""
    if esito not in ("ok", "da_correggere"):
        raise ErroreToolkit("esito deve essere 'ok' o 'da_correggere'.")
    for campo, valore in (("parade", parade), ("waveform", waveform), ("vectorscope", vectorscope)):
        if len(valore.strip()) < 8:
            raise ErroreToolkit(f"Scrivi cosa hai letto davvero su {campo} (valori, non 'ok').")
    t = trova_timeline(nome_timeline)
    items = _risolvi_clip(t, nome_clip)
    reg = _json_leggi(_registro(), {})
    for item in items:
        reg[item.GetUniqueId()] = {"nome": item.GetName(), "ora": time.time(), "parade": parade,
                                   "waveform": waveform, "vectorscope": vectorscope, "pelle": pelle,
                                   "rumore": rumore, "esito": esito, "screenshot": screenshot,
                                   "eccezione": eccezione.strip(),
                                   "impronta_grade": impronta_grade(_catena(item)), "valido": True}
    _json_scrivi(_registro(), reg)
    out = {"esito": "ok", "registrato": nome_clip, "clip_registrate": len(items)}
    if len(items) > 1:
        out["attenzione"] = (f"{len(items)} clip con lo stesso nome registrate insieme: vale solo se hai guardato "
                             "gli scope su ognuna. Altrimenti usa l'etichetta V1_003_nome o l'id.")
    return out


def segna_modifica_color(nome_clip: str, nome_timeline: str | None = None) -> dict:
    """Da chiamare dopo OGNI ritocco a una clip nella pagina Color: il controllo precedente non vale più."""
    t = trova_timeline(nome_timeline)
    reg = _json_leggi(_registro(), {})
    toccate = 0
    for it in _risolvi_clip(t, nome_clip):
        if it.GetUniqueId() in reg:
            reg[it.GetUniqueId()]["valido"] = False
            toccate += 1
    _json_scrivi(_registro(), reg)
    return {"esito": "ok", "controlli_annullati": toccate}


SOGLIA_BRUCIATI = 1.0  # % di pixel (piccoli riflessi speculari sotto l'1% restano ammessi) con un canale a 254-255 su un frame visibile della clip


def color_completa(nome_timeline: str | None = None, misura: bool = True) -> dict:
    """Cancello finale della color. Oltre al controllo scope registrato su ogni clip, MISURA un frame per clip
    (22 nov 2026, Esosomi: "completa" con provetta, viso C5516 e cellule sovraesposti, l'ha visto Diego).
    Una clip con bruciati o pelle fuori dal resto del montato blocca, salvo eccezione scritta nel controllo
    scope (es. "fondo crema della grafica originale")."""
    t = trova_timeline(nome_timeline)
    reg = _json_leggi(_registro(), {})
    mancanti, da_correggere, ok = [], [], []
    for _, _, it in _clip_video(t):
        if _e_overlay(it):
            continue
        r = reg.get(it.GetUniqueId())
        if not r or not r["valido"]:
            mancanti.append(it.GetName())
        elif r["impronta_grade"] != impronta_grade(_catena(it)):
            mancanti.append(f"{it.GetName()} (nodi cambiati dopo il controllo)")
        elif r["esito"] != "ok":
            da_correggere.append(it.GetName())
        else:
            ok.append(it.GetName())
    misurate, segnalate = {}, []
    if misura and not mancanti and not da_correggere:
        u = uniformita(nome_timeline)
        motivi = {x["clip"]: list(x["motivi"]) for x in u["fuori_media"]}
        for nome, m in u["misure"].items():
            if m["percento_bruciati"] > SOGLIA_BRUCIATI:
                motivi.setdefault(nome, [])
                testo = f"{m['percento_bruciati']}% pixel bruciati"
                if not any("bruciati" in x for x in motivi[nome]):
                    motivi[nome].append(testo)
        for nome, mm in motivi.items():
            gravi = [x for x in mm if "bruciati" in x or "pelle" in x]
            if not gravi:
                continue
            r = reg.get(u["id"].get(nome), {})
            if r.get("eccezione"):
                misurate[nome] = {"motivi": gravi, "eccezione": r["eccezione"]}
            else:
                segnalate.append({"clip": nome, "motivi": gravi})
    chiusa = not mancanti and not da_correggere and not segnalate
    return {"esito": "completa" if chiusa else "aperta", "senza_controllo_scope": mancanti,
            "da_correggere": da_correggere, "controllate_ok": ok,
            "segnalate_dalle_misure": segnalate, "eccezioni_accettate": misurate,
            "prossimo_passo": ("render di prova, misura dei bruciati su TUTTI i frame, poi farlo vedere a Diego"
                               if chiusa else
                               "correggere nella pagina Color le clip segnalate guardando gli scope (o scrivere "
                               "l'eccezione motivata in registra_controllo_scope), poi rifare color_completa")}


# ---------------------------------------------------------------- gruppi colore

def assegna_gruppo_colore(impronta: str, nome_gruppo: str, clip: list[str], crea_se_manca: bool = False,
                          nome_timeline: str | None = None) -> dict:
    verifica_lucchetto(impronta, nome_timeline)
    p = progetto()
    gruppi = p.GetColorGroupsList() or [] if hasattr(p, "GetColorGroupsList") else []
    gruppo = next((g for g in gruppi if g.GetName() == nome_gruppo), None)
    if gruppo is None:
        if not crea_se_manca or not hasattr(p, "AddColorGroup"):
            raise ErroreToolkit(f"Gruppo '{nome_gruppo}' non esiste. Crealo dalla UI (tasto destro sulla miniatura > "
                                "Add into a New Group, metodo del 18 nov) o passa crea_se_manca.")
        gruppo = p.AddColorGroup(nome_gruppo)
    t = trova_timeline(nome_timeline)
    fatte, non_trovate = [], list(clip)
    for _, _, it in _clip_video(t):
        if it.GetName() in clip:
            if it.AssignToColorGroup(gruppo):
                fatte.append(it.GetName())
            if it.GetName() in non_trovate:
                non_trovate.remove(it.GetName())
    return {"esito": "ok" if not non_trovate else "parziale", "assegnate": fatte, "non_trovate": non_trovate,
            "prossimo_passo": "lavorare sul nodo Group Post-Clip guardando gli scope a ogni passo"}


# ---------------------------------------------------------------- schema nodi del prompt (0.2.19)

def _n(s) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def _spec(nodo) -> dict:
    if isinstance(nodo, str):
        return {"etichetta": nodo, "strumenti": []}
    return {"etichetta": nodo.get("etichetta") or nodo.get("nome") or "",
            "strumenti": list(nodo.get("strumenti") or []), "lut": nodo.get("lut") or ""}


def confronta_schema(nodi_letti: list[dict], schema: list) -> list[str]:
    """Differenze tra i nodi letti da Resolve e lo schema del prompt: numero, ordine/nomi, strumenti, LUT,
    nodi VUOTI (nessuno strumento toccato) e nodi SPENTI (0.2.19, REEL 028: nodi lasciati vuoti)."""
    attesi = [_spec(x) for x in schema]
    diff = []
    for k, letto in enumerate(nodi_letti, start=1):
        if letto.get("strumenti") is not None and not letto.get("strumenti"):
            diff.append(f"nodo {k} '{letto.get('etichetta') or '(senza nome)'}' VUOTO (nessuna correzione dentro)")
        if letto.get("acceso") is False:
            diff.append(f"nodo {k} '{letto.get('etichetta') or '(senza nome)'}' SPENTO")
    if len(nodi_letti) != len(attesi):
        diff.append(f"nodi {len(nodi_letti)} invece di {len(attesi)}")
    for k, att in enumerate(attesi, start=1):
        if k > len(nodi_letti):
            diff.append(f"manca il nodo {k} '{att['etichetta']}'")
            continue
        letto = nodi_letti[k - 1]
        if att["etichetta"] and _n(att["etichetta"]) not in _n(letto.get("etichetta")) \
                and _n(letto.get("etichetta")) not in _n(att["etichetta"]):
            diff.append(f"nodo {k}: '{letto.get('etichetta') or '(senza nome)'}' invece di '{att['etichetta']}'")
        strumenti = [_n(x) for x in (letto.get("strumenti") or [])]
        for s in att["strumenti"]:
            if not any(_n(s) in x or x in _n(s) for x in strumenti if x):
                diff.append(f"nodo {k} '{att['etichetta']}': manca lo strumento '{s}'")
        if att.get("lut") and _n(att["lut"]) not in _n(letto.get("lut")):
            diff.append(f"nodo {k} '{att['etichetta']}': LUT '{letto.get('lut') or 'nessuna'}' invece di '{att['lut']}'")
    for k in range(len(attesi) + 1, len(nodi_letti) + 1):
        diff.append(f"nodo {k} '{nodi_letti[k - 1].get('etichetta') or '(senza nome)'}' in più (non nel prompt)")
    return diff


TOLLERANZA_CDL = 0.005


def _numeri(v) -> list[float]:
    if isinstance(v, (int, float)):
        return [float(v)]
    if isinstance(v, (list, tuple)):
        return [float(x) for x in v]
    return [float(x) for x in str(v).split()]


def confronta_valori(descrizione: dict, valori_attesi: dict, tolleranza: float = TOLLERANZA_CDL) -> list[str]:
    """descrizione = uscita di describe_grade (server nativo di Resolve) per UNA clip; valori_attesi = dal prompt,
    per etichetta o numero di nodo: {"05_SHOT_MATCH_SAT": {"saturazione": 1.10}, "03_WB_TINT": {"offset":
    [-0.0147, 0.0007, 0.0022]}, "2": {"slope": [1.1, 1.1, 1.1]}}. Chiavi: slope, offset, power, saturazione
    (valori ASC CDL equivalenti alle primarie del nodo), acceso, strumenti."""
    nodi = descrizione.get("nodes") or []
    diff = []
    for chiave, att in (valori_attesi or {}).items():
        nodo = next((n for n in nodi if str(n.get("index")) == str(chiave)
                     or _n(n.get("label")) == _n(chiave)), None)
        if nodo is None:
            diff.append(f"nodo '{chiave}' del prompt non trovato nella grade")
            continue
        nome = f"nodo {nodo.get('index')} '{nodo.get('label') or ''}'"
        cdl = nodo.get("cdl") or {}
        mappa = {"slope": "Slope", "offset": "Offset", "power": "Power", "saturazione": "Saturation"}
        for k_it, k_cdl in mappa.items():
            if k_it not in att:
                continue
            letto = cdl.get(k_cdl)
            if letto is None:
                default = [1.0] * 3 if k_it in ("slope", "power") else [0.0] * 3 if k_it == "offset" else [1.0]
                letto_n = default
            else:
                letto_n = _numeri(letto)
            atteso_n = _numeri(att[k_it])
            if len(atteso_n) == 1 and len(letto_n) == 3:
                atteso_n = atteso_n * 3
            if len(letto_n) != len(atteso_n) or any(abs(a - b) > tolleranza for a, b in zip(letto_n, atteso_n)):
                diff.append(f"{nome}: {k_it} {letto_n} invece di {atteso_n}")
        if "acceso" in att and bool(nodo.get("enabled", True)) != bool(att["acceso"]):
            diff.append(f"{nome}: acceso={nodo.get('enabled')} invece di {att['acceso']}")
        for st in att.get("strumenti", []):
            if not any(_n(st) in _n(x) for x in nodo.get("tools") or []):
                diff.append(f"{nome}: manca lo strumento '{st}'")
    return diff


def controllo_cst_misurato(rgb_misure: dict) -> list[str]:
    """Controllo FUNZIONALE della catena CST su un fotogramma della clip (numeri sulla scala 0-1023 degli scope).
    I parametri del CST (spazi colore) l'API di Resolve 21.2 non li espone (verificato l'8 dic 2026: nessuna
    funzione negli stub, DRX in binario compresso). Si misura l'effetto: un S-Log3 non convertito in Rec.709 ha
    neri sollevati (~95+), alte luci basse e poca saturazione; un CST applicato due volte schiaccia e brucia."""
    m = rgb_misure
    out = []
    # Calibrato l'8 dic 2026 su C8016 (REEL 028, Sony S-Log3): sorgente senza CST neri 232 / alte luci 890
    # (gamma 658); stessa clip con la catena CST giusta neri 33 / alte luci 985 (gamma 952). La saturazione qui
    # non distingueva (83 contro 85): contano i neri sollevati e la gamma stretta.
    p1, p99 = m.get("luma_p1", 0), m.get("luma_p99", 1023)
    if p1 >= 150 and (p99 - p1) <= 720:
        out.append(f"sembra LOG NON CONVERTITO (neri {p1}, alte luci {p99}, gamma {p99 - p1} su 1023): "
                   "controllare il CST d'ingresso di questa clip")
    if m.get("pixel_al_limite_pct", 0) > 6 and m.get("luma_p1", 99) <= 4:
        out.append(f"contrasto eccessivo (neri {m['luma_p1']}, {m['pixel_al_limite_pct']}% al limite): possibile "
                   "CST doppio o spazio d'ingresso sbagliato")
    return out


def controllo_schema_nodi(schema: list, nome_timeline: str | None = None, clip: str = "",
                          schema_timeline: list | None = None, descrizioni: list[dict] | None = None,
                          valori_attesi: dict | None = None, misura_cst: bool = True) -> dict:
    """0.2.19 (7 dic 2026, REEL 028: color bocciata, nodi vuoti, valori cambiati, correzioni non previste).
    Confronta OGNI clip (escluse grafiche e overlay) con lo schema dei nodi del prompt: quanti nodi, nomi e ordine,
    strumenti dentro (es. "Color Space Transform"), LUT. schema = ["CST IN", "Bilanciamento", ...] oppure
    [{"etichetta": "CST IN", "strumenti": ["Color Space Transform"]}, ...]. schema_timeline: nodi della timeline
    (es. CST OUT), se l'API di questa versione li legge.
    NON verificabile via API: i valori dentro i nodi (spazi colore del CST, ruote, curve): si controllano nella
    pagina Color con gli scope, nodo per nodo, come dice il prompt."""
    if not schema:
        raise ErroreToolkit("Schema vuoto: copia nell'ordine i nodi del prompt.")
    t = trova_timeline(nome_timeline)
    scelte = set(it.GetUniqueId() for it in _risolvi_clip(t, clip)) if clip else None
    per_clip, ok = [], 0
    for tr, i, item in _clip_video(t):
        if _e_overlay(item) or _e_grafica(item):
            continue
        if scelte is not None and item.GetUniqueId() not in scelte:
            continue
        cat = _catena(item)
        if not cat.get("disponibile", True) or "nodi" not in cat:
            per_clip.append({"clip": etichetta(tr, i, item), "differenze": ["nodi non leggibili via API"]})
            continue
        d = confronta_schema(cat["nodi"], schema)
        desc = _descrizione_della_clip(descrizioni, item, t)
        if valori_attesi:
            if desc is None:
                d.append("valori dei nodi NON letti: manca describe_grade di questa clip (timecode "
                         f"{_tc_clip(t, item)}, traccia V{tr})")
            else:
                d += confronta_valori(desc, valori_attesi)
        if misura_cst:
            m = _misura_frame_clip(t, item)
            if m is not None:
                d += controllo_cst_misurato(m)
        if d:
            per_clip.append({"clip": etichetta(tr, i, item), "timecode": _tc_clip(t, item), "differenze": d})
        else:
            ok += 1
    out = {"esito": "ok" if not per_clip else "diverso_dal_prompt", "clip_conformi": ok,
           "clip_diverse": per_clip,
           "letto": ["numero, nomi e ordine dei nodi", "strumenti in ogni nodo (vuoti segnalati)", "nodi spenti",
                     "valori primari ASC CDL per nodo (slope/offset/power/saturazione) da describe_grade",
                     "effetto del CST misurato sul fotogramma di ogni clip"],
           "come_leggere_i_valori": "per ogni clip chiama describe_grade (server nativo) con il timecode indicato "
                                    "e passa le risposte in descrizioni, con valori_attesi presi dal prompt"}
    if schema_timeline:
        g = t.GetNodeGraph() if hasattr(t, "GetNodeGraph") else None
        if not g:
            out["timeline"] = "nodi della timeline non leggibili via API in questa versione: controllarli a vista"
        else:
            nodi = [{"nodo": n, "etichetta": g.GetNodeLabel(n) if hasattr(g, "GetNodeLabel") else None,
                     "strumenti": g.GetToolsInNode(n) if hasattr(g, "GetToolsInNode") else None,
                     "lut": g.GetLUT(n) if hasattr(g, "GetLUT") else None}
                    for n in range(1, (g.GetNumNodes() or 0) + 1)]
            dt = confronta_schema(nodi, schema_timeline)
            out["timeline"] = dt or "conforme"
            if dt:
                out["esito"] = "diverso_dal_prompt"
    return out


def _tc_clip(t, item) -> str:
    from .operazioni import frame_a_timecode
    fps = float(t.GetSetting("timelineFrameRate") or 25)
    return frame_a_timecode((item.GetStart() + item.GetEnd()) // 2, fps)


def _descrizione_della_clip(descrizioni, item, t) -> dict | None:
    """La risposta di describe_grade che corrisponde alla clip (per nome e timecode compreso nella clip)."""
    if not descrizioni:
        return None
    fps = float(t.GetSetting("timelineFrameRate") or 25)
    for dsc in descrizioni:
        if _n(dsc.get("name")) and os.path.splitext(dsc.get("name") or "")[0].lower() != \
                os.path.splitext(item.GetName() or "")[0].lower():
            continue
        tc = dsc.get("timecode")
        if tc:
            hh, mm, ss, ff = (int(x) for x in re.split(r"[:;]", tc))
            fr = round(((hh * 60 + mm) * 60 + ss) * fps) + ff
            if not item.GetStart() <= fr < item.GetEnd():
                continue
        return dsc
    return None


def _misura_frame_clip(t, item) -> dict | None:
    try:
        from . import audio
        cartella = os.path.join(immagini.CARTELLA_TEMP, "cst", t.GetName().replace("/", "_"))
        os.makedirs(cartella, exist_ok=True)
        path = immagini.esporta_frame(t, (item.GetStart() + item.GetEnd()) // 2,
                                      os.path.join(cartella, f"{item.GetUniqueId()}.png"))
        from PIL import Image
        return audio.misure_immagine(Image.open(path).convert("RGB"))
    except Exception:  # noqa: BLE001 - la misura è un aiuto: se manca, restano gli altri controlli
        return None
