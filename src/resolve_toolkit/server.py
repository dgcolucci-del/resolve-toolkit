"""Server MCP "resolve-toolkit": espone a Claude solo comandi con verifiche integrate.

Ogni risposta è un dizionario con "esito". Gli errori tornano come esito "bloccato" con il
motivo in italiano: Claude deve riportarlo a Diego, non aggirarlo.
"""
from __future__ import annotations

import functools
import os
import traceback

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import (audio, avvio, color, config, consegne, effetti, grafiche, lavoro, misure_audio, mix, montaggio,
               musica, operazioni, overlay, registro, regole, sottotitoli, stato)
from .connessione import ErroreToolkit

ISTRUZIONI = (
    "Toolkit di Diego per DaVinci Resolve. Regole: 0) ogni reel parte da avvio_reel. "
    "1) Prima di ogni modifica chiama stato_timeline e passa la sua impronta; se un comando risponde "
    "BLOCCATO, rileggi e riparti dalla versione attuale. 2) Mai dire 'fatto' senza l'output di un comando "
    "di verifica (confronto, render_di_prova + verifica_render_prova, fotogrammi_ai_tagli, color_completa, "
    "chiudi_audio, controllo_consegna) e senza aver GUARDATO i frame. 3) Export solo su richiesta esplicita "
    "di Diego. 4) Color: si corregge solo nella pagina Color guardando gli scope sul PHL; dopo ogni ritocco "
    "segna_modifica_color, dopo ogni controllo registra_controllo_scope. 5) Nessuno stile fisso: grafiche, "
    "effetti e sottotitoli nuovi per ogni reel (controlla_novita). 6) A fine fase scrivi_passaggio. "
    "7) Dopo avvio_reel carica TUTTE le skill elencate e registrale con registra_skill_caricate (anche dopo "
    "una compattazione della chat); riporta a Diego gli avvisi sulle impostazioni del progetto. "
    "8) Per cambiare pagina usa apri_pagina (i click in background su Resolve vengono ignorati). "
    "9) Overlay riscritto: nome nuovo (_v2) + sostituisci_clip, mai sovrascrivere lo stesso file. "
    "10) Sottotitoli: guarda foglio_fascia di mappa_zone prima di montare (loghi ricamati). "
    "11) Prove: render_di_prova è leggero di default e fa il provino da solo; qualita='piena' solo per la color. "
    "12) Voce da trascrivere: trascrivi_timeline (mai render + estrazione a mano). Testo da correggere: "
    "correggi_parole; grafica da rifare: rigenera_overlay + stato_overlay(importa=True) (script in _claude/sorgenti). "
    "13) Musica sotto la voce: prepara_audio. Color con prompt: controllo_schema_nodi su tutte le clip prima di "
    "farla vedere. Master: render_sicuro senza controllo a vista (si controlla da solo). WhatsApp: export_whatsapp. "
    "Rispondi a Diego sempre in italiano."
)

app = _Server("resolve-toolkit", instructions=ISTRUZIONI)


def comando(fn):
    @functools.wraps(fn)
    def avvolto(*args, **kwargs):
        try:
            esito = fn(*args, **kwargs)
        except ErroreToolkit as e:
            esito = {"esito": "bloccato", "motivo": str(e)}
        except Exception as e:  # errore imprevisto: mai inventare un risultato
            esito = {"esito": "errore", "motivo": f"{type(e).__name__}: {e}",
                     "dettaglio": traceback.format_exc(limit=3)}
        registro.scrivi(fn.__name__, kwargs, esito)
        return esito
    return app.tool()(avvolto)


@comando
def stato_timeline(nome_timeline: str = "", compatto: bool = False) -> dict:
    """Legge tutte le tracce (video, audio, sottotitoli) e restituisce clip, offset e IMPRONTA.
    Da chiamare prima di ogni modifica: l'impronta serve agli altri comandi.
    compatto=True: clip video complete, tracce audio riassunte (numero clip, inizio, fine). Stessa impronta."""
    foto = stato.fotografia(nome_timeline or None)
    return {"esito": "ok", **(stato.compatta(foto) if compatto else foto)}


@comando
def elenca_timeline() -> dict:
    """Tutte le timeline del progetto con fps, inizio e fine."""
    return {"esito": "ok", "timeline": operazioni.elenca_timeline()}


@comando
def inserisci_clip(impronta: str, nome_clip: str, inizio_sorgente: int, fine_sorgente: int,
                   traccia: int, posizione: int, tipo: str = "video", cartella: str = "",
                   nome_timeline: str = "") -> dict:
    """Inserisce una clip del media pool. posizione = frame RELATIVI all'inizio timeline (0 = inizio).
    fine_sorgente escluso. Verifica da sola posizione e durata, annulla se sbagliate, e controlla
    che nessun'altra clip sia stata toccata. tipo: video | audio | entrambi."""
    return operazioni.inserisci_clip(impronta, nome_clip, inizio_sorgente, fine_sorgente, traccia,
                                     posizione, tipo, cartella or None, nome_timeline or None)


@comando
def backup_timeline(impronta: str, nome_timeline: str = "") -> dict:
    """Copia di sicurezza numerata (BACKUP nn). Si resta a lavorare sull'originale."""
    return operazioni.backup_timeline(impronta, nome_timeline or None)


@comando
def salva_fusion(impronta: str, cartella_comp: str, traccia: int = 1, nome_timeline: str = "") -> dict:
    """Dopo modifiche Fusion via API: export + import di ogni comp, altrimenti NON vengono renderizzate."""
    return operazioni.salva_fusion(impronta, cartella_comp, traccia, nome_timeline or None)


@comando
def isolamento_voce(impronta: str, traccia: int, attivo: bool = True, quantita: int = 100,
                    nome_timeline: str = "") -> dict:
    """Attiva o disattiva Voice Isolation su una traccia audio."""
    return operazioni.isolamento_voce(impronta, traccia, attivo, quantita, nome_timeline or None)


@comando
def fotogrammi_ai_tagli(cartella_uscita: str, traccia: int = 1, nome_timeline: str = "") -> dict:
    """Esporta ultimo frame prima e primo frame dopo ogni taglio della traccia video, da guardare tutti."""
    return operazioni.fotogrammi_ai_tagli(cartella_uscita, traccia, nome_timeline or None)


@comando
def render_sicuro(nome_file: str, conferma_diego: str, cartella: str = "", preset: str = "",
                  bitrate: int = 100000, mark_in: int = -1, mark_out: int = -1,
                  solo_audio: bool = False, formato: str = "", codec: str = "",
                  larghezza: int = 0, altezza: int = 0, nome_timeline: str = "",
                  profilo: str = "", tag_colore: str = "", tag_gamma: str = "",
                  multipass: bool = False, audio_kbps: int = 0, deliver_verificato: bool = False,
                  fps_confermati: float = 0) -> dict:
    """Export del master. SOLO su richiesta esplicita: conferma_diego = sue parole ("esporta" = subito, con
    quello che c'è in timeline, senza rifare niente prima).
    Senza formato/codec/preset usa lo STANDARD MASTER di Diego: MP4 H.264 High 2160x3840, ~120 Mbit/s, Rec.709,
    AAC 48 kHz, fps della timeline (fps_confermati = 0 -> quelli della timeline; se il prompt fissa altri fps e
    la timeline è diversa, si ferma e lo dice). cartella vuota = RADICE DEL REEL.
    0.2.19: NON serve più guardare il Deliver (deliver_verificato è ignorato): il file viene controllato da solo
    a fine render (controllo_automatico: risoluzione, fps, codec, tag bt709, AAC 48 kHz, -14 LUFS ±0,5, -1 dBTP).
    Force sizing, Force debayer e bitrate audio (320) vengono SCRITTI con un preset importato e RILETTI dal preset
    esportato prima del render (deliver_verificato_via_preset): se la lettura non conferma, il render non parte.
    mark_in/mark_out in frame relativi (-1 = tutta la timeline). Se dura più di ~55 s risponde "in_corso"
    con job_id: poi stato_render (che fa anche il controllo)."""
    out = operazioni.render_sicuro(cartella, nome_file, conferma_diego, preset, bitrate,
                                   None if mark_in < 0 else mark_in, None if mark_out < 0 else mark_out,
                                   solo_audio, formato, codec, larghezza, altezza,
                                   nome_timeline=nome_timeline or None, profilo=profilo,
                                   tag_colore=tag_colore, tag_gamma=tag_gamma,
                                   multipass=multipass, audio_kbps=audio_kbps,
                                   deliver_verificato=deliver_verificato, fps_confermati=fps_confermati)
    mancanti = lavoro.skill_mancanti()
    if mancanti:
        out["skill_non_registrate"] = mancanti  # 0.2.17: metodologie non caricate (registra_skill_caricate)
    return out


@comando
def stato_render(job_id: str) -> dict:
    """Stato di un render avviato dal toolkit ("in_corso" con percentuale, oppure il file finito)."""
    return operazioni.stato_render(job_id)


@comando
def misura_loudness(file: str) -> dict:
    """LUFS integrati, LRA e true peak misurati con ffmpeg sul file."""
    return {"esito": "ok", "file": file, **audio.misura_loudness(file)}


@comando
def trova_silenzi(file: str, soglia_db: float = -30.0, durata_min_s: float = 0.15) -> dict:
    """Pause nell'audio vero (silencedetect): da usare per tagliare tutti i silenzi dei parlati."""
    return {"esito": "ok", "file": file, **audio.trova_silenzi(file, soglia_db, durata_min_s)}


@comando
def controllo_consegna(file: str, larghezza: int = 1080, altezza: int = 1920,
                       lufs_obiettivo: float = -14.0, true_peak_max: float = -1.0, codec_video: str = "",
                       bit_colore: int = 0, bitrate_min_kbps: int = 0, bitrate_max_kbps: int = 0,
                       codec_audio: str = "", audio_kbps: int = 0, frequenza_audio: int = 0,
                       fps: float = 0, tag_colore: str = "bt709") -> dict:
    """Controllo finale sul file esportato: risoluzione, LUFS (±0,5), true peak e, se indicati, codec video,
    bit colore (10), bitrate min/max, codec/bitrate/frequenza audio, fps. Riporta sempre profilo e pix_fmt.
    tag_colore (default bt709, standard di Diego): primarie, transfer e matrice devono esserlo tutte; "" = no."""
    r = audio.controllo_consegna(file, larghezza, altezza, lufs_obiettivo, 0.5, true_peak_max, codec_video,
                                 bit_colore, bitrate_min_kbps, bitrate_max_kbps, codec_audio, audio_kbps,
                                 frequenza_audio, fps, tag_colore)
    return {"esito": "ok" if r["tutto_ok"] else "da_correggere", **r}


# ================================================================ avvio, configurazione, regole

@comando
def avvio_reel(cliente: str = "", fps_diversi_confermati: str = "") -> dict:
    """PRIMO comando di ogni reel: fps timeline/girato, impostazioni del progetto (fps standard, cache di render,
    meter LUFS, risoluzione per gli overlay), cartella media, progetto salvato, skill da caricare, file cliente,
    passaggio della chat precedente. Finché ci sono problemi non montare.
    Girato e timeline a fps diversi: inserisci_clip/monta_sequenza restano BLOCCATI finché Diego non decide;
    se accetta, richiamare con fps_diversi_confermati = sue parole. Gli avvisi sulle impostazioni vanno
    riportati a Diego: si cambiano solo col suo via."""
    return avvio.avvio_reel(cliente, fps_diversi_confermati)


@comando
def registra_skill_caricate(skill: list[str]) -> dict:
    """Dopo aver caricato le skill con lo strumento Skill: elenco di quelle caricate DAVVERO in questa chat.
    Risponde con le mancanti rispetto al protocollo. Dopo una compattazione della chat ricaricarle e registrarle
    di nuovo. render_sicuro riporta le skill non registrate."""
    return lavoro.registra_skill_caricate(skill)


@comando
def apri_pagina(pagina: str) -> dict:
    """Cambia pagina di Resolve via API (media, cut, edit, fusion, color, fairlight, deliver) e verifica.
    In background i click sulle pagine e sulle schede di Resolve vengono ignorati (REEL 021): usare questo."""
    return operazioni.apri_pagina(pagina)


@comando
def sondaggio_api() -> dict:
    """Controlla quali funzioni dell'API esistono davvero su questo Mac e versione di Resolve."""
    return {"esito": "ok", **config.sondaggio()}


@comando
def regole_diego() -> dict:
    """Tutte le regole usate dai comandi (safe zone, LUFS, divieti, musica, silenzi)."""
    return {"esito": "ok", "regole": regole.regole(), "file_utente": regole.FILE_UTENTE}


# ================================================================ color

@comando
def stato_color(nome_timeline: str = "") -> dict:
    """Per clip: nodi, etichette, LUT, gruppo colore e dati sorgente; avvisa se la catena non è adatta alla sorgente."""
    return color.stato_color(nome_timeline or None)


@comando
def uniformita_color(nome_timeline: str = "") -> dict:
    """Misure su un frame per clip e clip fuori dalla mediana. Solo per sapere DOVE guardare gli scope."""
    return color.uniformita(nome_timeline or None)


@comando
def registra_controllo_scope(nome_clip: str, parade: str, waveform: str, vectorscope: str, esito: str,
                             pelle: str = "", rumore: str = "", screenshot: str = "", nome_timeline: str = "",
                             eccezione: str = "") -> dict:
    """Dopo aver GUARDATO gli scope di Resolve sul PHL per quella clip: scrivi i valori letti. esito: ok | da_correggere.
    nome_clip: id, etichetta V1_003_nome, nome o parte unica del nome. eccezione: solo se la clip ha bruciati
    o pelle diversa VOLUTI (es. fondo crema di una grafica originale), con il motivo: color_completa la accetta."""
    return color.registra_controllo_scope(nome_clip, parade, waveform, vectorscope, esito, pelle, rumore,
                                          screenshot, nome_timeline or None, eccezione)


@comando
def segna_modifica_color(nome_clip: str, nome_timeline: str = "") -> dict:
    """Dopo OGNI ritocco a una clip in pagina Color: annulla il controllo scope precedente di quella clip."""
    return color.segna_modifica_color(nome_clip, nome_timeline or None)


@comando
def color_completa(nome_timeline: str = "") -> dict:
    """Cancello: la color è chiusa solo se ogni clip ha un controllo scope valido con esito ok E se le misure
    su un frame per clip non trovano bruciati (>1%) o pelle fuori dal resto del montato (luce o tinta)."""
    return color.color_completa(nome_timeline or None)


@comando
def assegna_gruppo_colore(impronta: str, nome_gruppo: str, clip: list[str], crea_se_manca: bool = False,
                          nome_timeline: str = "") -> dict:
    """Assegna clip a un gruppo colore (per lavorare sul nodo Group Post-Clip)."""
    return color.assegna_gruppo_colore(impronta, nome_gruppo, clip, crea_se_manca, nome_timeline or None)


# ================================================================ grafiche e sottotitoli

@comando
def colori_overlay(file_overlay: str, file_render: str, secondi: list[float], inizio_overlay_s: float = 0.0) -> dict:
    """Colori di un overlay con alfa (sottotitoli, telefoni, loghi) contro il render di prova negli stessi punti:
    segnala se il CST della timeline li cambia (es. arancio che esce giallo) e dice come rimediare."""
    return grafiche.colori_overlay(file_overlay, file_render, secondi, inizio_overlay_s)


@comando
def mappa_zone(nome_timeline: str = "", campioni_per_clip: int = 3, traccia: int = 1, da_clip: int = 1,
               frame: list[int] | None = None, nascondi_tracce_sopra: bool = True,
               testi_da_ignorare: list[str] | None = None) -> dict:
    """Visi e scritte su frame reali della timeline (zoom compresi), fasce libere nella safe zone, anteprime da guardare.
    frame: fotogrammi in più (relativi), es. frame_righe_sottotitoli(righe): inizio, metà e fine di OGNI riga.
    Le tracce video sopra quella analizzata si spengono durante l'analisi e si riaccendono (i nostri sottotitoli
    non contano come scritte); testi_da_ignorare: righe già in timeline.
    Risponde entro ~50 s: se è "parziale", richiamare con da_clip=continua_da (le clip fatte non si rifanno)."""
    return grafiche.mappa_zone(nome_timeline or None, campioni_per_clip, traccia, da_clip, frame,
                               nascondi_tracce_sopra, testi_da_ignorare)


@comando
def frame_righe_sottotitoli(righe: list[dict], fps: float = 25.0) -> dict:
    """Fotogrammi (relativi) di inizio, metà e fine di ogni riga [{"inizio_s","fine_s"}], da passare a mappa_zone."""
    return {"esito": "ok", "frame": grafiche.frame_delle_righe(righe, fps)}


@comando
def piano_sottotitoli(parole: list[dict], stile: dict, zone: dict, altezza_testo_px: float,
                      max_caratteri: int = 22, y_centro_px: float = 0) -> dict:
    """Righe, tempi e posizione dei sottotitoli: stessa altezza e SEMPRE centrati (29 nov 2026). Se un viso o un
    logo entra nella fascia la riga si accorcia, mai spostata di lato. stile obbligatorio (facoltativo
    "larghezza_carattere" in frazioni dell'altezza). y_centro_px: altezza scelta con Diego (0 = sopra la safe zone)."""
    return grafiche.piano_sottotitoli(parole, stile, zone, altezza_testo_px, max_caratteri,
                                      y_centro_px=y_centro_px or None)


@comando
def controllo_grafiche(frame: list[str]) -> dict:
    """Su frame del render di prova: testi dentro la safe zone e mai sopra i visi."""
    return grafiche.controllo_grafiche(frame)


@comando
def verifica_font(nome: str) -> dict:
    """Il font è installato sul Mac?"""
    return grafiche.verifica_font(nome)


@comando
def crea_titolo_fusion(impronta: str, indice_clip: int, testo: str, stile: dict, centro_px: list[float],
                       traccia: int = 1, nome_timeline: str = "") -> dict:
    """Text+ con Merge nella comp della clip, dentro la safe zone, comp salvata per il render."""
    return grafiche.crea_titolo_fusion(impronta, indice_clip, testo, stile, centro_px, traccia, nome_timeline or None)


# ================================================================ effetti, transizioni, reframe

@comando
def applica_effetto(impronta: str, indice_clip: int, effetto: str, parametri: dict, traccia: int = 1,
                    visi: list[dict] | None = None, nome_timeline: str = "") -> dict:
    """Effetto Fusion su una clip: punch_in (con controllo testa), shake, flash, whip, blur, glow, speed_ramp.
    Frame relativi alla clip. Comp salvata automaticamente. Drop Warp vietato."""
    return effetti.applica_effetto(impronta, indice_clip, effetto, parametri, traccia, visi, nome_timeline or None)


@comando
def transizione(impronta: str, indice_taglio: int, tipo: str, durata_frame: int = 8, traccia: int = 1,
                parametri: dict | None = None, nome_timeline: str = "") -> dict:
    """Transizione costruita in Fusion sulle due clip del taglio: whip, flash, zoom, blur."""
    return effetti.transizione(impronta, indice_taglio, tipo, durata_frame, traccia, parametri, nome_timeline or None)


@comando
def clip_orizzontali(nome_timeline: str = "") -> dict:
    """Clip orizzontali presenti: vanno adattate a pieno schermo verticale."""
    return effetti.clip_orizzontali(nome_timeline or None)


@comando
def sostituisci_clip(impronta: str, id_clip: str, nome_clip_nuova: str, cartella: str = "",
                     nome_timeline: str = "") -> dict:
    """Sostituisce una clip (es. overlay sottotitoli nuova versione) tenendo traccia e posizione."""
    return operazioni.sostituisci_clip(impronta, id_clip, nome_clip_nuova, cartella or None, nome_timeline or None)


@comando
def smart_reframe(impronta: str, indici: list[int], traccia: int = 1, nome_timeline: str = "") -> dict:
    """Smart Reframe sulle clip indicate (poi mappa_zone per la testa)."""
    return effetti.smart_reframe(impronta, indici, traccia, nome_timeline or None)


@comando
def render_di_prova(mark_in: int, mark_out: int, solo_audio: bool = False, nome_timeline: str = "",
                    cartella: str = "", qualita: str = "leggera", provino: bool = True,
                    fotogrammi_provino: int = 12) -> dict:
    """Render di CONTROLLO di un tratto (frame relativi) in <reel>/_claude/prove. Non è una consegna.
    qualita="leggera" (default, 540x960 a 4 Mbit/s: per tagli, grafiche, sottotitoli, audio; circa 10 volte più
    piccola e veloce della piena) | "piena" (1080x1920: solo per giudicare color e nitidezza).
    provino=True: a fine render un foglio unico (<prova>_provino.jpg) con fotogrammi_provino fotogrammi + i
    numeri di ognuno: guardarlo con Read. Le prove vecchie si tolgono con pulisci_prove (col via di Diego).
    Per misurare SOLO l'audio è più veloce misura_tracce_audio; per la voce da trascrivere: trascrivi_timeline."""
    return operazioni.render_di_prova(mark_in, mark_out, solo_audio, nome_timeline or None, cartella,
                                      qualita, provino, fotogrammi_provino)


@comando
def verifica_render_prova(file: str, tempi_s: list[float] | None = None, serie_da_s: float = -1,
                          serie_a_s: float = -1) -> dict:
    """Frame neri/fermi e fotogrammi estratti ai tempi indicati (con luma, saturazione e pixel al limite di
    ciascuno), da guardare. serie_da_s/serie_a_s: misura TUTTI i fotogrammi del tratto e segnala quelli in
    bianco e nero, bianchi o neri (flash di 1-2 frame)."""
    da = serie_da_s if serie_da_s >= 0 else None
    a = serie_a_s if serie_a_s >= 0 else None
    return audio.verifica_render_prova(file, tempi_s, da, a)


# ================================================================ parlato e musica

@comando
def proposta_tagli(file_audio: str, soglia_db: float = 0, durata_min_s: float = 0, fps: float = 25.0) -> dict:
    """Tratti parlati da tenere, misurati sull'audio vero: pause tolte, code delle parole INTERE
    (taglio calibrato sulle correzioni di Diego, 21 nov 2026). Accetta anche mp4/mov. Dà secondi e frame."""
    return montaggio.proposta_tagli(file_audio, soglia_db or None, durata_min_s or None, fps)


@comando
def analizza_parlato(cartella_media_pool: str, trascrivi: bool = True, cartella_wav: str = "") -> dict:
    """PRIMO passo del parlato, UN comando per tutto il bin: testo di ogni clip (trascrizione AI di Resolve,
    meno di 1 minuto) + tagli calibrati con le code intere. Poi: ordine, riprese doppie a Diego,
    monta_sequenza. Se risponde "in_corso", richiamalo."""
    return montaggio.analizza_parlato(cartella_media_pool, cartella_wav, trascrivi)


@comando
def monta_sequenza(sequenza: list[dict], nome_nuova_timeline: str, cartella: str = "") -> dict:
    """Timeline NUOVA con più clip in fila: [{"nome_clip", "segmenti_frame": [[da, a], ...]}]."""
    return montaggio.monta_sequenza(sequenza, nome_nuova_timeline, cartella)


@comando
def monta_parlato(nome_clip: str, segmenti_s: list[list[float]], nome_nuova_timeline: str,
                  traccia: int = 1, cartella: str = "") -> dict:
    """Timeline NUOVA con i soli tratti parlati, sui file originali, ogni inserimento verificato."""
    return montaggio.monta_parlato(nome_clip, segmenti_s, nome_nuova_timeline, traccia, cartella)


@comando
def timeline_alternative(riprese: list[dict], nome_timeline: str) -> dict:
    """Più riprese della stessa frase in fila con marker, per far scegliere Diego."""
    return montaggio.timeline_alternative(riprese, nome_timeline)


@comando
def tempi_parole_allineati(file_json: str, file_audio: str = "", fps: float = 25.0, confronta_con: str = "") -> dict:
    """Tempi parola per parola da WhisperX (cloud/allinea_parole.py, allineamento forzato fatto nel cloud sul
    testo già trascritto). Stesso formato di trascrivi, più i frame. file_audio: chiude l'ultima parola sulla
    voce vera. confronta_con: .trascrizione.json di whisper/Toolkit, elenca le parole che differiscono di oltre
    2 frame. Da usare per tagli e sottotitoli quando i tempi devono essere precisi."""
    return montaggio.tempi_parole_allineati(file_json, file_audio, fps, confronta_con)


@comando
def istruzioni_cloud() -> dict:
    """Cosa deve fare Claude nel suo cloud per WhisperX e Beat This! (il Mac Intel non può installare torch).
    Il cloud si azzera a ogni chat: installazione da rifare (pochi minuti)."""
    return {
        "perche": "torch, WhisperX e onnxruntime non si installano sul Mac Intel con Python 3.14.",
        "dal_1_dic_2026": ("Usare il Linux del Mac (device_bash): in 'Progetti Video 2026/vendor/ml' ci sono venv con "
                           "onnxruntime, battute.py, allinea_parole.py e i modelli ONNX (allinea_parole.py --onnx "
                           "modelli/w2v_it.onnx; BEAT_THIS_MODELLI=modelli/beat_this; HOME=vendor/ml/home). "
                           "Restano installati: il cloud serve solo se manca qualcosa. Vedi cloud/README.md."),
        "installazione": "bash cloud/installa.sh  (dal repository dgcolucci-del/resolve-toolkit)",
        "battute": ["device_stage_files del brano", "python cloud/battute.py BRANO.wav --bpm-artlist N -o battute.json",
                    "device_commit_files del json in <reel>/_claude/", "analizza_brano(file, bpm_artlist, battiti_json)"],
        "parole": ["trascrivi (sul Mac) o trascrizione di Resolve, testo riletto da Diego",
                   "device_stage_files di WAV e .trascrizione.json",
                   "python cloud/allinea_parole.py CLIP.wav --json CLIP.trascrizione.json -o CLIP.allineamento.json",
                   "device_commit_files in <reel>/_claude/trascrizioni/", "tempi_parole_allineati(json, file_audio)"],
        "note": ["Modello italiano: jonatasgrosman/wav2vec2-large-xlsr-53-italian (HuggingFace); quello predefinito "
                 "di WhisperX è su download.pytorch.org, bloccato dal cloud.",
                 "Beat This!: export ONNX musetric/beat-this-onnx a revisione fissata, verificato identico al "
                 "modello PyTorch originale (100% dei battiti entro 20 ms su 4 basi Artlist, 30 nov 2026)."],
    }


@comando
def trascrivi(file_audio: str, lingua: str = "it") -> dict:
    """whisper.cpp large-v3 sul Mac IN BACKGROUND e IN CODA (una alla volta): la prima chiamata mette in coda
    ("in_corso" o "in_coda" con la posizione), richiamala con lo stesso file finché dà il testo. Si possono
    mettere in coda più clip una dopo l'altra. Tempi agganciati all'audio vero (attacco della prima frase,
    attacchi dopo le pause, stacchi). Risultato in <reel>/_claude/trascrizioni. Da far rileggere a Diego.
    Usa la GPU (whisper.cpp con Metal in ~/whisper.cpp, dal 30 nov 2026) se c'è; se il testo esce sospetto
    lo rifà da solo su CPU (il motivo finisce in whisper_gpu_sospette.log). Lavori in attesa da più di 6 ore o
    bloccati vengono scartati da soli. Per tempi precisi al frame: tempi_parole_allineati."""
    return montaggio.trascrivi(file_audio, lingua)


@comando
def stato_trascrizioni() -> dict:
    """Coda delle trascrizioni sul Mac: quella in corso, quelle in attesa, errori e scartate di recente."""
    return montaggio.stato_trascrizioni()


@comando
def annulla_trascrizioni(solo_cartella: str = "") -> dict:
    """Ferma la trascrizione in corso e svuota la coda (solo_cartella: solo i file sotto quella cartella).
    Non cancella file. Da usare quando davanti ci sono trascrizioni di altri reel."""
    return montaggio.annulla_trascrizioni(solo_cartella)


@comando
def versione_toolkit() -> dict:
    """Versione del Resolve Toolkit installato e di Resolve."""
    from . import __version__
    r = {"esito": "ok", "toolkit": __version__, "file": os.path.dirname(os.path.abspath(__file__))}
    try:
        from .connessione import resolve
        r["resolve"] = resolve().GetVersionString()
    except Exception as e:  # Resolve chiuso: la versione del Toolkit si dà lo stesso
        r["resolve"] = f"non raggiungibile ({type(e).__name__})"
    return r


@comando
def analizza_brano(file: str, bpm_artlist: float = 0, battiti_json: str = "") -> dict:
    """BPM (confrontato con Artlist), battiti, primo battito della battuta, frasi da 8, vero inizio e vera fine.
    battiti_json: risultato di cloud/battute.py (Beat This!) sullo stesso brano, fatto nel cloud (vedi
    istruzioni_cloud): secondo parere sul BPM, primo battito della battuta, e avviso se le due griglie sono
    sfasate (esito "griglie_da_verificare_all_ascolto": far scegliere a Diego all'ascolto prima di tagliare)."""
    return musica.analizza_brano(file, bpm_artlist or None, battiti_json)


@comando
def verifica_taglio_musica(griglia: dict, tempo_s: float, livello: str = "frase") -> dict:
    """Scarto di un taglio dalla griglia (frase | battuta | battito). Oltre 0,05 battiti: fuori tempo."""
    return musica.verifica_taglio(griglia, tempo_s, livello)


@comando
def piano_base(griglia: dict, durata_reel_s: float) -> dict:
    """Base con vero inizio e vera chiusura; se serve un salto, solo da inizio frase a inizio frase."""
    return musica.piano_base(griglia, durata_reel_s)


@comando
def piano_raffica(griglia: dict, da_s: float, a_s: float, clip: list[dict], battiti_per_clip: int = 1) -> dict:
    """B-roll a raffica sui battiti: mai ripetute, mai orizzontali, mai lunghe."""
    return musica.piano_raffica(griglia, da_s, a_s, clip, battiti_per_clip)


@comando
def livelli_nei_punti(file: str, tempi_s: list[float], finestra_s: float = 0.2, confronto: str = "") -> dict:
    """Picco e RMS attorno ai colpi (SFX contro musica), con l'impronta dell'audio.
    confronto = secondo file (es. render con una traccia muta): differenza punto per punto, errore se identico."""
    return audio.livelli_nei_punti(file, tempi_s, finestra_s, confronto)


@comando
def registra_misure_audio(voce_lufs: float, voce_pulita: bool, fonte: str, musica_lufs: float = 0,
                          sfx_lufs: float = 0) -> dict:
    """Numeri letti sul Loudness Meter Fairlight (Absolute Scale) traccia per traccia in solo.
    Più semplice: misura_tracce_audio misura e registra da sé."""
    return lavoro.registra_misure_audio(voce_lufs, musica_lufs or None, sfx_lufs or None, fonte, voce_pulita)


@comando
def chiudi_audio(file_mix: str, nome_timeline: str = "") -> dict:
    """Cancello audio: misure traccia registrate, voce pulita, mix −14 LUFS / −1 dBTP misurato sul file e
    (dalla 0.2.16) SFX che emergono di almeno 3 dB sopra la musica sui colpi. file_mix = render della timeline
    INTERA. Se il mix è fuori obiettivo indica Input Gain e Ceiling del Limiter sul Bus 1."""
    out = lavoro.chiudi_audio(audio.misura_loudness(file_mix))
    try:
        sfx = misure_audio.controllo_sfx(file_mix, nome_timeline or None)
    except ErroreToolkit as e:
        sfx = {"esito": "non_misurato", "motivo": str(e)}
    out["sfx"] = sfx
    if sfx.get("esito") == "sfx_coperti":
        out["esito"] = "aperto"
        out["problemi"] = list(out.get("problemi") or []) + sfx["problemi"]
    return out


@comando
def controllo_sfx(file: str, nome_timeline: str = "", soglia_db: float = 3.0) -> dict:
    """Ogni SFX si sente sopra la musica? Su un render della timeline INTERA: RMS sull'attacco di ogni clip delle
    tracce audio diverse dalla musica contro i 0,4 s prima. Sotto soglia_db = coperto. Da fare SEMPRE dopo
    l'Audio Assistant (mette gli SFX a −15)."""
    return misure_audio.controllo_sfx(file, nome_timeline or None, soglia_db)


@comando
def misura_tracce_audio(gruppi: dict, nome_timeline: str = "", includi_mix: bool = True) -> dict:
    """Misura voce, musica e SFX senza Fairlight: gruppi = {"voce": [1], "musica": [2], "sfx": [3, 4]}.
    Render leggeri su COPIE temporanee (video spento, solo le clip del gruppo), la timeline di Diego non si
    tocca. Tutti i render partono insieme e il comando aspetta da solo fino a 50 s: di solito risponde già con le
    misure. Se no, id_lotto: poi stato_misure_tracce. gruppi vuoto + includi_mix = solo il mix.
    Dopo l'Audio Assistant basta il mix ({} con includi_mix=True), o direttamente controllo_consegna sul master."""
    return misure_audio.misura_tracce_audio(gruppi, nome_timeline or None, includi_mix)


@comando
def stato_misure_tracce(id_lotto: str) -> dict:
    """Fine delle misure: LUFS/true peak per gruppo (ffmpeg), registrazione nel cancello audio, copie cancellate,
    suggerimento per il Limiter del Bus 1 dal mix."""
    return misure_audio.stato_misure_tracce(id_lotto)


@comando
def suggerisci_limiter(lufs_integrati: float, true_peak_dbtp: float) -> dict:
    """Dal mix misurato: Input Gain e Ceiling del Limiter Fairlight sul Bus 1 per −14 LUFS / −1 dBTP."""
    return {"esito": "ok", **misure_audio.suggerisci_limiter(
        {"lufs_integrati": lufs_integrati, "true_peak_dbtp": true_peak_dbtp})}


# ================================================================ file, passaggi, stili

@comando
def elenca_file_creati(tutti: bool = False) -> dict:
    """File di prova creati dal toolkit nel progetto aperto (totale, MB per cartella, max 200 voci),
    da mostrare a Diego prima di qualsiasi pulizia. tutti=True: ogni progetto."""
    return lavoro.elenca_file_creati(tutti)


@comando
def sposta_nel_cestino(file: list[str], conferma_diego: str) -> dict:
    """Sposta nel Cestino (recuperabile) solo col via di Diego: file creati dal toolkit, file in <reel>/_claude che
    nessuna timeline usa (anche quelli scritti da Claude, es. overlay vecchi) oppure file di lavoro del reel che
    nessuna timeline usa (voce non_usati_nel_reel di elenca_file_creati)."""
    return lavoro.sposta_nel_cestino(file, conferma_diego)


@comando
def elimina_timeline_copie(nomi: list[str], conferma_diego: str) -> dict:
    """Cancella SOLO timeline di copia (BACKUP nn, *_archived_vNN, _MISURA_AUDIO_), mai la corrente, col via
    di Diego. Definitivo: in Resolve si annulla solo con cmd+Z subito dopo."""
    return lavoro.elimina_timeline_copie(nomi, conferma_diego)


@comando
def pulisci_progetto(conferma_diego: str, definitivo: bool = False, nome_timeline: str = "") -> dict:
    """Pulisce SOLO <reel>/_claude del progetto aperto (prove, frame, sequenze, log), col via di Diego.
    Cestino di default; definitivo=True solo se Diego chiede la cancellazione definitiva.
    Mai master, GRAFICHE, girato o AUDIO. I file di _claude usati in una timeline (logo, raffiche, overlay) e i
    sorgenti .comp/.setting/.drfx restano al loro posto; il resto va via (dalla 0.2.13 non blocca più tutto)."""
    return lavoro.pulisci_progetto(conferma_diego, definitivo, nome_timeline or None)


@comando
def codifica_overlay(cartella_png: str, nome_file: str, fps: float = 25.0, cartella_uscita: str = "") -> dict:
    """Sequenza PNG con alfa (nome_00000.png...) -> ProRes 4444 con trasparenza, sul Mac in background.
    Uscita di default: <reel>/GRAFICHE. Risponde subito "in_corso": poi stato_overlay(job_id)."""
    return overlay.codifica_overlay(cartella_png, nome_file, fps, cartella_uscita)


@comando
def stato_overlay(job_id: str, importa: bool = False, cartella_media_pool: str = "") -> dict:
    """Fine codifica overlay (codifica_overlay o rigenera_overlay): controlla alfa, frame, fps e dimensioni;
    importa=True lo mette nel media pool (convertito in ProRes se serve) e, se rigenera_overlay aveva
    id_clip_da_sostituire, lo SOSTITUISCE in timeline nello stesso passo."""
    return overlay.stato_overlay(job_id, importa, cartella_media_pool)


@comando
def importa_asset(percorsi: list[str], cartella_media_pool: str = "") -> dict:
    """Importa nel media pool file dall'archivio Tokiro 01/SFX o dalle cartelle dei progetti
    (Progetti Video 2026, compresi overlay e grafiche in <progetto>/_claude)."""
    return lavoro.importa_asset(percorsi, cartella_media_pool)


@comando
def salva_progetto(nome_deciso_da_diego: str) -> dict:
    """Salva il progetto aperto solo se ha già il nome deciso da Diego. Scrive anche una voce automatica nel
    passaggio (timeline, impronta, cancelli): leggi_passaggio non resta mai vuoto."""
    return lavoro.salva_progetto(nome_deciso_da_diego)


@comando
def scrivi_passaggio(fase: str, fatto: list[str], verificato: list[str], non_verificato: list[str],
                     manca: list[str], impronta: str = "") -> dict:
    """A fine fase: stato per la chat successiva (fatto, verificato, non verificato, manca)."""
    return lavoro.scrivi_passaggio(fase, fatto, verificato, non_verificato, manca, impronta)


@comando
def leggi_passaggio(nome_progetto: str = "") -> dict:
    """Ultimo passaggio scritto per il progetto aperto (o quello indicato)."""
    return {"esito": "ok", "passaggio": lavoro.leggi_passaggio(nome_progetto or None)}


@comando
def controlla_novita(sottotitoli: str, effetti: list[str], transizioni: list[str]) -> dict:
    """Avvisa se lo stile proposto somiglia a un reel già fatto (ogni reel è nuovo)."""
    return lavoro.controlla_novita(sottotitoli, effetti, transizioni)


@comando
def registra_stile(cliente: str, reel: str, sottotitoli: str, effetti: list[str], transizioni: list[str]) -> dict:
    """A reel consegnato: registra stile sottotitoli, effetti e transizioni usati."""
    return lavoro.registra_stile(cliente, reel, sottotitoli, effetti, transizioni)


# ================================================================ 0.2.19: voce, testo, grafiche, audio, consegne

@comando
def trascrivi_timeline(nome_timeline: str = "", tracce_voce: list[int] | None = None, testo_corretto: str = "",
                       job_id: str = "") -> dict:
    """Trascrive la VOCE della timeline montata, senza render ed estrazioni a mano: copia temporanea con le sole
    tracce voce (default [1]) e video spento, render leggero, WAV in <reel>/_claude/trascrizioni, whisper in coda
    (la coda avanza da sola). Richiamare con job_id finché esito "ok" (testo + tempi parola dall'inizio timeline).
    testo_corretto (di Diego o letto nel video, mai inventato): a fine trascrizione fa anche correggi_parole."""
    return sottotitoli.trascrivi_timeline(nome_timeline or None, tracce_voce, testo_corretto, job_id)


@comando
def correggi_parole(file_trascrizione: str, testo_corretto: str) -> dict:
    """Testo giusto allineato ai tempi della trascrizione (difflib): scrive <reel>/_claude/sorgenti/
    <nome>_parole_vN.json per rigenera_overlay e riporta ogni cambio (da far vedere a Diego)."""
    return sottotitoli.correggi_parole(file_trascrizione, testo_corretto)


@comando
def rigenera_overlay(script: str, nome_uscita: str, file_parole: str = "", larghezza: int = 0, altezza: int = 0,
                     fps: float = 0, id_clip_da_sostituire: str = "", nome_timeline: str = "",
                     argomenti: list[str] | None = None) -> dict:
    """Rigenera sottotitoli/logo/card SUL MAC con lo script del reel (in <reel>/_claude/sorgenti), già alla
    risoluzione del master (default 2160x3840) e agli fps della timeline, in background; nome con versione
    nuova (_v2...). Lo script riceve --uscita --larghezza --altezza --fps [--parole] e scrive un .mov con alfa.
    Poi stato_overlay(job_id, importa=True): controlla, importa e (con id_clip_da_sostituire) sostituisce."""
    return sottotitoli.rigenera_overlay(script, nome_uscita, file_parole, larghezza, altezza, fps,
                                        id_clip_da_sostituire, nome_timeline or None, argomenti)


@comando
def prepara_audio(file_musica: str, file_voce: str, inizio_musica_s: float = 0.0, sfx_s: list[float] | None = None,
                  sotto_voce_db: float = 14.0, risalita_db: float = 6.0, tasca_hz: float = 1500.0,
                  tasca_db: float = -4.0, intaglio_db: float = -6.0) -> dict:
    """Letto musicale su file (il volume delle clip non si cambia via API): musica sotto la voce di sotto_voce_db
    mentre si parla, +risalita_db nelle pause, tasca a tasca_hz solo sul parlato, intaglio sui colpi SFX (tempi in
    secondi di timeline). file_voce = voce come suona in timeline (WAV di trascrivi_timeline). Nuovo WAV in
    "CLAUDE mix vN" accanto alla musica, misurato; poi importa_asset + sostituisci_clip (che ora legge la durata
    dei WAV)."""
    return mix.prepara_audio(file_musica, file_voce, inizio_musica_s, sfx_s, sotto_voce_db, risalita_db,
                             tasca_hz, tasca_db, intaglio_db)


@comando
def controllo_schema_nodi(schema: list, nome_timeline: str = "", clip: str = "",
                          schema_timeline: list | None = None, descrizioni: list[dict] | None = None,
                          valori_attesi: dict | None = None, misura_cst: bool = True) -> dict:
    """Color con prompt: confronta TUTTE le clip con il prompt e LEGGE quello che c'è nei nodi:
    - schema: numero, nomi e ordine dei nodi, strumenti (es. "Color Space Transform"), LUT; segnala nodi VUOTI e SPENTI;
    - valori_attesi (dal prompt): {"<etichetta o numero nodo>": {"slope"|"offset"|"power": [r,g,b], "saturazione": x}}
      confrontati con descrizioni = le risposte di describe_grade (server nativo di Resolve), UNA per clip, chiamato
      col timecode che questo comando riporta per ogni clip (tolleranza 0,005);
    - misura_cst: effetto del CST misurato su un fotogramma di ogni clip (log non convertito / CST doppio).
    Gli spazi colore scritti dentro il CST non li espone nessuna API di Resolve 21.2: si controlla il risultato."""
    return color.controllo_schema_nodi(schema, nome_timeline or None, clip, schema_timeline, descrizioni,
                                       valori_attesi, misura_cst)


@comando
def export_whatsapp(file_master: str, conferma_diego: str, mb_max: float = 0.0) -> dict:
    """Versione WhatsApp dal master già esportato (niente nuovo render): sotto mb_max (default 16 MB), picco audio
    sotto -1 dBTP, 720x1280, stessi fps, bt709. Accanto al master come <nome>_WhatsApp.mp4. Solo su richiesta
    esplicita di Diego (conferma_diego = sue parole). Riporta peso, LUFS e true peak misurati."""
    return consegne.export_whatsapp(file_master, conferma_diego, mb_max)


@comando
def elenca_prove(nome_timeline: str = "") -> dict:
    """Prove di render del reel aperto con il peso totale (da mostrare a Diego prima di pulisci_prove)."""
    return consegne.elenca_prove(nome_timeline or None)


@comando
def pulisci_prove(conferma_diego: str, tieni: int = 2, nome_timeline: str = "") -> dict:
    """Sposta nel Cestino le prove di render del reel aperto (e i provini), tenendo le ultime `tieni`.
    Solo col via di Diego (conferma_diego = sue parole). Mai master, grafiche o girato."""
    return consegne.pulisci_prove(conferma_diego, tieni, nome_timeline or None)


def main() -> None:
    app.run()


if __name__ == "__main__":
    main()
