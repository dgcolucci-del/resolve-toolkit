# Resolve Toolkit 0.2

Collegamento tra Claude e DaVinci Resolve Studio, fatto per Diego Colucci. Le operazioni ripetute hanno dentro le regole e le verifiche, così non dipendono più dalla memoria di Claude.

## Principi

- **Lucchetto:** ogni comando che modifica vuole l'impronta letta con `stato_timeline`. Se Diego ha cambiato la timeline, il comando risponde "BLOCCATO".
- **Verifica dentro il comando:** dopo ogni modifica rilegge e confronta il prima e il dopo. Se qualcosa non torna, annulla.
- **Cancelli:** color, audio e consegna si chiudono solo con prove registrate (scope letti, misure Fairlight, numeri sul file).
- **Nessuno stile fisso:** grafiche, effetti e sottotitoli sono nuovi per ogni reel. `controlla_novita` avvisa se si ricicla.
- **Regole in un posto solo:** `regole.py`, sovrascrivibile da `~/Library/Application Support/ResolveToolkit/regole.json`.
- **Autocalibrazione e sondaggio:** convenzioni dell'API misurate al primo uso, funzioni disponibili controllate su ogni Mac.
- **Registro e passaggi:** ogni comando finisce in `~/Library/Logs/ResolveToolkit/`. A fine fase `scrivi_passaggio` lascia lo stato per la chat successiva.

## Comandi (79)

| Area | Comandi |
|---|---|
| Avvio | `avvio_reel`, `registra_skill_caricate`, `apri_pagina`, `sondaggio_api`, `regole_diego`, `elenca_timeline`, `stato_timeline` |
| Montaggio | `inserisci_clip`, `sostituisci_clip`, `backup_timeline`, `analizza_parlato`, `proposta_tagli`, `monta_parlato`, `monta_sequenza`, `timeline_alternative`, `trascrivi`, `trascrivi_timeline`, `fotogrammi_ai_tagli` |
| Color | `stato_color`, `uniformita_color`, `controllo_schema_nodi`, `registra_controllo_scope`, `segna_modifica_color`, `color_completa`, `assegna_gruppo_colore` |
| Grafiche | `mappa_zone`, `frame_righe_sottotitoli`, `piano_sottotitoli`, `crea_titolo_fusion`, `controllo_grafiche`, `colori_overlay`, `verifica_font`, `codifica_overlay`, `correggi_parole`, `rigenera_overlay`, `stato_overlay` |
| Effetti | `applica_effetto` (punch_in, shake, flash, whip, blur, glow, speed_ramp), `transizione` (whip, flash, zoom, blur), `salva_fusion`, `clip_orizzontali`, `smart_reframe` |
| Musica | `analizza_brano`, `verifica_taglio_musica`, `piano_base`, `piano_raffica` |
| Audio | `prepara_audio`, `isolamento_voce`, `misura_loudness`, `trova_silenzi`, `livelli_nei_punti`, `controllo_sfx`, `misura_tracce_audio`, `stato_misure_tracce`, `suggerisci_limiter`, `registra_misure_audio`, `chiudi_audio` |
| Verifica | `render_di_prova`, `verifica_render_prova`, `controllo_consegna` |
| Export | `render_sicuro` (solo con le parole di Diego; standard master di default, controllo del file automatico), `stato_render`, `export_whatsapp` |
| Lavoro | `elenca_file_creati`, `elenca_prove`, `pulisci_prove`, `pulisci_progetto`, `sposta_nel_cestino`, `elimina_timeline_copie`, `importa_asset`, `salva_progetto`, `scrivi_passaggio`, `leggi_passaggio`, `controlla_novita`, `registra_stile` |

## Novità 0.2.19 (8 dic 2026, analisi dei registri 4-8 dic: 8 reel dalla 0.2.13 alla 0.2.18)

Ordinate per tempo perso misurato nei registri.

- **Prove di render** (143 prove, 60 intere, 9,85 GB, 96 min di solo render): `render_di_prova` è leggera di default (540x960, 4 Mbit/s, circa 10 volte più piccola) e va in `_claude/prove`; `qualita="piena"` solo per la color. A fine render fa da sola il **provino** (un foglio con 12 fotogrammi e i numeri di ognuno). Niente più preset "H.264 Master" (sul Mac non c'è: 4 prove bloccate). `elenca_prove` / `pulisci_prove` (col via di Diego, tiene le ultime 2).
- **Color con prompt** (REEL 028, 4 h 40 di rifacimento): nuovo `controllo_schema_nodi`, confronta tutte le clip con il prompt: numero, nomi e ordine dei nodi, strumenti (CST, LUT), nodi VUOTI e SPENTI; i **valori** dei nodi (slope/offset/power/saturazione ASC CDL) letti con `describe_grade` del server nativo di Resolve e confrontati con quelli del prompt; il **CST** verificato misurando il fotogramma di ogni clip (calibrato su C8016 del REEL 028: S-Log3 non convertito neri 232 / gamma 658, catena giusta neri 33 / gamma 952). Gli spazi colore scritti dentro il CST non li espone nessuna API di Resolve 21.2 (verificato: stub dell'API e DRX in binario compresso).
- **Trascrizione** (14 trascrizioni da render a mano, circa 50 min; coda ferma 2 volte, 29 min): nuovo `trascrivi_timeline` (voce presa dalla timeline montata su una copia con le sole tracce voce, render leggero, WAV, whisper). La coda delle trascrizioni avanza da sola (`coda_lavoro`), non più solo quando si richiama `trascrivi`.
- **`timeline_alternative`** (KeyError 'nome_clip' in 3 reel su 3): accetta le voci di `analizza_parlato` (`clip`, `battuta`, `segmenti_s`), la clip intera senza tempi, i nomi senza estensione; controlla tutto PRIMA di creare la timeline (niente timeline vuote che bloccano il secondo tentativo).
- **`sostituisci_clip` sui WAV** ("Non leggo la durata", 3 volte; 77 timeline archiviate dai ripieghi): durata da Frames, poi Duration, poi dal file con ffprobe.
- **Musica sotto la voce** (preparata a mano 3 volte): nuovo `prepara_audio` (musica N dB sotto la voce mentre si parla, risalita nelle pause, tasca a 1,5 kHz sul parlato, intaglio sugli SFX), WAV in "CLAUDE mix vN", misurato.
- **Sottotitoli e loghi** (11 rifatti): `correggi_parole` (testo giusto sui tempi di whisper, con l'elenco dei cambi) e `rigenera_overlay` (lo script del reel gira SUL MAC, già a 2160x3840, in background, versione nuova `_vN`); `stato_overlay(importa=True)` importa e sostituisce in un passo. Niente file grandi da spostare.
- **Force sizing / Force debayer / audio 320** (prima "da spuntare a mano"): scritti con un preset XML importato (`ImportRenderPreset` + `LoadRenderPreset`) e RILETTI dal preset esportato prima di ogni master (`deliver.py`); se la rilettura non conferma, il render non parte. Provato dal vivo l'8 dic 2026 su Resolve 21.2 (progetto PROVA: da spente ad accese, audio da 256 a 320).
- **Master** (REEL 028 e TruccaBimbi usciti fuori dal Toolkit): `render_sicuro` non chiede più il controllo a vista del Deliver; senza formato usa lo standard master di Diego (MP4 H.264 High 2160x3840 ~120 Mbit/s Rec.709, fps della timeline) e controlla il file da solo a fine render (`controllo_automatico`: risoluzione, fps, tag bt709, AAC 48 kHz, -14 LUFS ±0,5, -1 dBTP).
- **WhatsApp** (fatta a mano 2 volte): nuovo `export_whatsapp` dal master (sotto 16 MB, picco sotto -1 dBTP, 720x1280, misurato).
- **Altri errori dai registri:** `segna_modifica_color` con "C7541" vs "C7541.MP4" (28 min); `monta_sequenza` con nome senza estensione e nome già usato (12 min, ora `_v2`); bin "Master/Clip" in `analizza_parlato` (2 volte); `avvio_reel` non dà più "cartella media non verificabile" a ogni avvio (9 volte); OCR "Jii," non blocca più (`dubbi`); `pulisci_progetto` tiene trascrizioni e sorgenti e riporta i nomi delle clip tolte (prima [null, null]); percorso `_claude/trascrizioni/_claude/trascrizioni` corretto; `importa_asset` decodifica gli overlay corti e li converte in ProRes se Resolve non li legge bene (render fermo 2 volte); punch-in accetta "zoom" e rileva i visi da solo.

## Novità 0.2.18 (6 dic 2026, primo reel Mister Holiday)

- `avvio_reel(fps_diversi_confermati=...)` vale anche per tutto il progetto, quindi per le timeline ancora da creare (`timeline_alternative`, `monta_sequenza`). Nel progetto nuovo Disneyland Paris, senza timeline, la conferma dei 30 fps con girato a 25p non veniva registrata e le riprese restavano bloccate.

## Novità 0.2.17 (6 dic 2026, errori del REEL 021 Prato Pescheria)

- `avvio_reel` controlla le impostazioni del progetto e le riporta come `avvisi_impostazioni`, da far decidere a Diego:
  - fps della timeline diversi dallo standard di export (25);
  - cache di render spenta (con Fusion e Film Look Creator serve "smart");
  - loudness meter tarato su -23 invece di -14;
  - timeline a 1080x1920 con master 4K: gli overlay in codice vanno preparati a 2160x3840.
- Girato e timeline a fps diversi: `inserisci_clip` e `monta_sequenza` si BLOCCANO finché Diego non decide. Se accetta, `avvio_reel(fps_diversi_confermati=<sue parole>)`. Nel REEL 021 l'avviso c'era, ma si è montato lo stesso: girato 25p su timeline a 30, master a 30 fps con un frame doppio ogni 5.
- `stato_render` ricorda il risultato. Una chiamata interrotta dal ponte aveva già chiuso il render di prova e tolto il job dalla coda: la chiamata successiva rispondeva "bloccato" con il file finito lì. Se il job non c'è più ma il file è stato scritto dopo l'avvio e non cresce, il render è considerato completato.
- `importa_asset` rifiuta un file già presente nel media pool. L'overlay riscritto con lo stesso nome in Resolve restava vecchio (cache): la nuova versione va salvata con un nome nuovo (`_v2`, `_C2`) e messa in timeline con `sostituisci_clip`.
- `pulisci_progetto` toglie dal media pool le clip dei file spostati nel Cestino (`clip_tolte_dal_media_pool`). Nel REEL 021 erano rimaste offline e si sono tolte a mano.
- `elenca_file_creati` mostra in `in_claude_da_pulire` cosa toglierebbe la pulizia. Prima elencava 17 render registrati, la pulizia ne ha tolti 83.
- `mappa_zone` cerca anche dove c'è scritto qualcosa senza leggerlo (Apple Vision, zone di testo su un ritaglio ingrandito). Il logo PRATO ricamato sulla felpa ora diventa un riquadro "scritta" (viola nelle anteprime). Nuovo `foglio_fascia`: un'unica immagine con la fascia dei sottotitoli di ogni fotogramma analizzato, da guardare prima di montare.
- Nuovo `apri_pagina`: cambia pagina via API e verifica. I click in background sul pulsante Deliver e sulla scheda Audio venivano ignorati.
- Nuovo `registra_skill_caricate`: registra le skill caricate davvero e risponde con le mancanti rispetto al protocollo. `render_sicuro` riporta le skill non registrate (`skill_non_registrate`). Dopo una compattazione della chat vanno ricaricate e registrate di nuovo.

## Novità 0.2.16 (6 dic 2026, errori del REEL 004 Palazzo41)

- `inserisci_clip` accetta le immagini fisse (PNG della safe zone, loghi, foto). Prima la safe zone su V7 per tutta la timeline era bloccata con "durata 150 invece di 1": la fine veniva tagliata al singolo frame della sorgente.
  - Se Resolve permette di impostare la durata standard delle immagini, il comando la imposta per quell'inserimento e poi la rimette com'era.
  - Altrimenti la clip resta al posto giusto con la durata standard e il comando risponde `da_allungare`, indicando fino a quale timecode trascinare il bordo nella pagina Edit. L'API di Resolve non cambia la durata di un'immagine fissa.
- `render_sicuro` e `render_di_prova` riportano Resolve sulla pagina da cui erano partiti, e `stato_render` dice in che pagina è (`pagina_resolve`). Prima Resolve restava sul Deliver e i click pensati per la pagina Color finivano nelle impostazioni di render.
- `verifica_render_prova` dà i numeri di ogni fotogramma estratto: luma 1°/50°/99° percentile, saturazione media e pixel al limite, sulla scala 0-1023 degli scope.
  - Con `serie_da_s`/`serie_a_s` misura tutti i fotogrammi di un tratto e segnala quelli in bianco e nero, bianchi o neri.
  - Il flash B/N della clip 14 si era dovuto controllare a mano con ffmpeg sul Mac: aveva il contrasto ma non la desaturazione.
- Nuovo `controllo_sfx`, e dentro `chiudi_audio`: per ogni SFX misura di quanti dB emerge sopra la musica nell'attacco.
  - Sotto i 3 dB l'SFX è segnalato come coperto, e il cancello audio non si chiude.
  - L'Audio Assistant ha messo di nuovo gli SFX a −15, come il 15 e il 16 novembre, e il master era a −14 LUFS con whoosh e shutter coperti: da −2,1 a +3,2 dB sui colpi.

## Novità 0.2.11 (30 nov 2026, WhisperX e Beat This! da GitHub)

- Nuova cartella `cloud/` con due script che girano nel cloud di Claude, perché sul Mac Intel con Python 3.14 torch non si installa. Si installano con `bash cloud/installa.sh`, e `istruzioni_cloud` riporta la procedura. Le prove sono in `cloud/README.md`.
- `cloud/battute.py` calcola battiti e primo battito di ogni battuta con Beat This! (CPJKU, ISMIR 2024, MIT), in versione ONNX senza torch. È verificato identico al modello originale.
- `cloud/allinea_parole.py` calcola i tempi di ogni parola con WhisperX (allineamento forzato wav2vec2, modello italiano da HuggingFace), partendo dal testo già trascritto.
- `analizza_brano` ha il nuovo parametro `battiti_json`:
  - dà un secondo parere sul BPM, calcolato sulle battute regolari di Beat This!. Sulle 4 basi Artlist di prova i due metodi concordano entro 0,2 BPM;
  - sceglie il primo battito della battuta con i voti di Beat This!;
  - se le due griglie sono sfasate risponde `griglie_da_verificare_all_ascolto` e allega i battiti di Beat This!: prima di tagliare si ascolta e sceglie Diego. Su una base di prova con l'hi-hat in levare la griglia del Toolkit si era agganciata ai levari.
- Nuovo `tempi_parole_allineati`:
  - legge l'allineamento di WhisperX, con i tempi anche in frame;
  - chiude l'ultima parola sulla voce vera;
  - con `confronta_con` elenca le parole che differiscono di oltre 2 frame dalla trascrizione di whisper. Su C6995 di Piero Angela whisper metteva "Oggi" a 0,00 s, WhisperX a 1,20 s, con la voce vera da 1,17 s.
- `trascrivi` usa la GPU quando trova `~/whisper.cpp`, il whisper.cpp con Metal compilato il 30 nov 2026, che ha trascritto giusto il campione sulla Radeon Pro 580X. Se il testo esce sospetto, la trascrizione si rifà da sola su CPU.

## Novità 0.2.10 (30 nov 2026, errori trovati sul REEL 019 Prato Pescheria Immacolata)

- `trascrivi`:
  - la correzione degli attacchi sull'audio non scattava mai (leggeva male il file audio: "attacchi_corretti_sull_audio: 0" su ogni clip). Ora funziona.
  - la prima frase si riporta sull'attacco vero della voce (whisper metteva "Qui" a 0,0 s con la voce a 0,6 s), gli stacchi dentro il parlato si agganciano alle pause vere entro ±0,1 s e l'ultima parola si chiude dove finisce la voce.
  - le trascrizioni girano in coda, una alla volta: lanciate insieme sul Mac rallentavano tutte (23 s diventati 4 minuti). La risposta dice "in_coda" e la posizione.
  - i file `.trascrizione.json/.stato` vanno in `<reel>/_claude/trascrizioni`, mai più accanto al girato.
- `mappa_zone`: nuovo `frame` per analizzare inizio, metà e fine di ogni riga di sottotitolo (`frame_righe_sottotitoli`), così un logo che si sposta nella fascia non sfugge. Le tracce video sopra quella analizzata si spengono durante l'analisi e si riaccendono, e `testi_da_ignorare` toglie le nostre righe dall'OCR.
- `piano_sottotitoli`: sottotitoli SEMPRE centrati (regola del 29 nov 2026). Se un viso o un logo entra nella fascia la riga si accorcia, mai spostata di lato. Nuovo `y_centro_px` per l'altezza scelta con Diego.
- Nuovi `misura_tracce_audio` e `stato_misure_tracce`: misurano voce, musica, SFX e mix su copie temporanee della timeline (video spento, solo le clip del gruppo), un render alla volta, registrano da sé le misure nel cancello audio e cancellano le copie. Non serve più leggere il Loudness Meter a mano.
- Nuovo `suggerisci_limiter` (e dentro `chiudi_audio`): dal mix misurato dice Input Gain e Ceiling del Limiter Fairlight sul Bus 1 per −14 LUFS / −1 dBTP.
- `elenca_file_creati`: nuova voce `non_usati_nel_reel` (overlay vecchi in GRAFICHE, trascrizioni accanto al girato, `SFX/CLAUDE mix` superati che nessuna timeline usa). `sposta_nel_cestino` accetta anche questi.
- Nuovo `elimina_timeline_copie`: cancella solo BACKUP, `_archived_vNN` e copie di misura, mai la timeline corrente, col via di Diego.
- `salva_progetto` scrive una voce automatica nel passaggio: `leggi_passaggio` non resta mai vuoto (e indica a parte l'ultimo scritto a mano).
- `stato_timeline(compatto=True)`: clip video complete e tracce audio riassunte, stessa impronta.

## Novità 0.2.9 (29 nov 2026, errori trovati sul REEL 026 Nico Pierri Feste)

- `render_sicuro`/`render_di_prova`: a render completato e verificato il job si toglie dalla coda del Deliver (`coda_svuotata`). Prima restava lì e un "Render All" rifaceva l'export sopra il master. Se il render fallisce il job resta per la diagnosi.
- `render_sicuro`: nuovi `multipass` e `audio_kbps`. A fine render il file viene confrontato con risoluzione, profilo, bitrate video massimo e bitrate audio chiesti: se non torna l'esito è `da_guardare` con `diverso_dal_richiesto`. Tra le spunte manuali si aggiunge Entropy Mode.
- `verifica_render_prova`: i fotogrammi di controllo vanno in `<reel>/_claude/frame/<file>/`, mai più cartelle `*_frame` nella radice del reel.
- Nuovo `pulisci_progetto`: pulisce solo `<reel>/_claude` del progetto aperto, col via di Diego. Cestino di default, cancellazione definitiva solo con `definitivo=True`. Rifiuta se un file di `_claude` è usato in una timeline. Riporta file e MB liberati.
- `mappa_zone`/`controllo_grafiche`: l'OCR ignora le scritte con meno di 3 lettere o cifre e i riquadri alti più di 300 px (lampade e cornici lette come "i)}" o come una "I" alta 1.280 px davano falsi "fuori safe zone" e azzeravano le fasce libere).
- `uniformita_color`/`color_completa`: light leak, endcard, loghi, file in GRAFICHE e clip con composite diverso da Normal non entrano nella mediana; sono elencati in `grafiche_escluse`.
- `elenca_file_creati`: solo il progetto aperto, con totale, MB per cartella e massimo 200 voci (prima restituiva lo storico di tutti i progetti, 565.000 caratteri). `tutti=True` per l'elenco completo.
- `avvio_reel`: la cartella media si segnala solo se non contiene i file della timeline (prima l'avviso usciva sempre).
- `sostituisci_clip`: il confronto finale è tra la timeline di prima e quella finale, senza contare la copia d'appoggio (riportava 50 → 51 clip).
- Nuovi `codifica_overlay` e `stato_overlay`: sequenza PNG con alfa (`nome_00000.png`…) in ProRes 4444 con trasparenza, codificata sul Mac in background (niente limite dei 10 s degli script). Uscita di default `<reel>/GRAFICHE`, mai sovrascrive un overlay esistente; a fine codifica controlla alfa, frame, fps e dimensioni e, se richiesto, importa nel media pool.

## Novità 0.2.8 (23 nov 2026, errori trovati sul REEL 017 Prato Pescheria)

- `render_di_prova` con `solo_audio`: spegnere "Export Video" lo lasciava spento nel Deliver e il render video dopo usciva senza immagine (l'API non riesce a rimetterlo, si è dovuto spuntare a mano). Ora il "solo audio" è un render video leggero 540x960 con audio PCM: la spunta non si tocca mai e l'audio si misura uguale. Anche `render_sicuro` con `solo_audio` fa così e poi estrae il WAV nella cartella indicata.
- `sostituisci_clip`: la clip nuova arrivava senza i nodi della vecchia (i sottotitoli v2/v3 avevano perso il CST e l'arancio era tornato giallo) e senza trasformazioni. Ora la grade si copia (CopyGrades, passando da una copia d'appoggio su una traccia temporanea che poi viene tolta) e si rimettono Pan/Tilt/Zoom/Crop/Opacità/Composite. Se la grade non si copia, lo dice in `attenzione`.
- `render_sicuro`: `cartella` vuota = radice del reel (il master del REEL 017 era finito sul Desktop perché lo diceva il prompt); avviso se la cartella è fuori dal progetto. Nuovi `profilo` (es. Main10), `tag_colore`, `tag_gamma`; il preset H.264 Master non viene più caricato quando si indica formato/codec. Ricorda le spunte che l'API non scrive (Force sizing/debayer, keyframe, normalizzazione audio spenta).
- `controllo_consegna`: riporta profilo, pix_fmt, bit colore, bitrate video/totale, codec/bitrate/frequenza/canali audio e, se richiesti, li controlla (codec_video, bit_colore, bitrate_min/max_kbps, codec_audio, audio_kbps, frequenza_audio, fps). Tolleranza LUFS ±0,5.
- `trascrivi`: le parole che whisper schiaccia sullo stesso istante (REEL 017: "Eccoli i nostri" tutte a 17,20 s con durata zero, "spiedini" in 0,14 s) si ridistribuiscono sul tratto vero, almeno 50 ms a lettera, in proporzione alle lettere.
- `mappa_zone`: risponde entro ~50 s; se le clip sono tante torna "parziale" con `continua_da` e si richiama con `da_clip` senza rifare le clip già analizzate (la prima chiamata su 12 clip era scaduta oltre gli 80 s del ponte).
- `color_completa`/`uniformita_color`: la pelle si misura dentro i visi riconosciuti (carne, legno o foglie color pelle davano falsi allarmi); soglia bruciati all'1% per non fermarsi sui piccoli riflessi.
- Nuovo `colori_overlay`: confronta i colori di un overlay con alfa (sottotitoli, telefoni, loghi) con il render di prova negli stessi punti e, se il CST di timeline li cambia, indica il rimedio (nodo CST Rec.709/Gamma 2.2 -> DWG/DI sulla clip dell'overlay).

## Novità 0.2.7 (22 nov 2026, bug trovati sul reel Esosomi di Anna Lanzo)

- **Connessione unica a Resolve** (causa di più errori): ogni comando apriva una connessione nuova a ogni chiamata e gli oggetti presi da connessioni diverse non si parlano. Per questo `inserisci_clip` rispondeva "rifiutato con tutte le convenzioni" e `backup_timeline` lasciava corrente la copia. Provato sul Mac: con la stessa connessione l'inserimento riesce, con due connessioni no. Ora la connessione si apre una volta e si riusa finché risponde.
- `backup_timeline`: Resolve sposta la timeline corrente sulla copia appena creata. Ora si torna sull'originale e si verifica il nome; se non torna, il comando si ferma invece di dire "ok".
- `inserisci_clip`: con `nome_timeline` diverso dalla corrente, la rende corrente prima di inserire (AppendToTimeline scrive sempre nella corrente). Il confronto prima/dopo usa l'id della clip: una clip uguale già sulla stessa traccia non risulta più "spostata".
- `color_completa`: oltre ai controlli scope registrati, misura un frame per clip e blocca se trova più dell'1% di pixel bruciati o una pelle (misurata dentro i visi riconosciuti) più chiara/scura o di tinta diversa dal resto del montato. Il 22 nov aveva detto "completa" con provetta, cellule e visi di C5516/C5520 sovraesposti, e se n'è accorto Diego. Un'eccezione voluta (es. fondo crema di una grafica) si scrive in `registra_controllo_scope` con `eccezione`.
- `uniformita_color`: misura anche la luminanza della pelle (Y media e 99° percentile) e segnala le clip con la pelle più chiara o più scura di 15 punti rispetto alla mediana.
- `registra_controllo_scope`: accetta anche una parte unica del nome della clip; se non la trova, elenca le clip della timeline.
- `render_di_prova`: il file va in `<progetto>/_claude` (o in `cartella`), dove si può aprire e misurare. Prima finiva nella Libreria del toolkit e il render andava rifatto.
- `trascrivi`: dopo ogni pausa corregge sull'audio vero l'attacco della prima parola (whisper era in ritardo fino a 0,3 s). Riporta quante parole ha corretto.
- `importa_asset`: la descrizione ora dice che importa anche dalle cartelle dei progetti (overlay in `_claude`), come già faceva il codice.

## Novità 0.2.6 (21 nov 2026, bug trovati su SIMEL 005)

- `applica_effetto` punch_in: il Center restava uguale al pivot e spostava tutta l'immagine. Ora il Center sta al centro, lo zoom si fa attorno al Pivot, con motion blur (qualità 10, otturatore 180°).
- `applica_effetto` whip/shake e `transizione` whip: la curva sul Center (un punto) non si animava e lasciava il quadro spostato per tutta la clip. Ora il movimento è scritto nella comp con un XYPath, come nel whip approvato da Diego: uscita che accelera negli ultimi frame, entrata che frena nei primi, bordi a specchio, blur direzionale e motion blur. `durata_frame` = frame totali, metà per lato (8 = 4+4).
- `trascrivi`: whisper gira su CPU (`-ng`), perché con Metal sulla Radeon dell'iMac dava testo spazzatura (NON CONFERMATO finché non si riprova). Una trascrizione senza parole vere risponde "sospetto".
- `livelli_nei_punti`: riporta l'impronta dell'audio; con `confronto` misura la differenza col secondo file e si ferma se i due audio sono identici (succedeva quando il mute via API non era stato applicato).
- `render_sicuro` / `render_di_prova`: se il file finito non ha la traccia video, errore chiaro invece di "ok".

## Novità 0.2.5 (21 nov 2026)

- `analizza_parlato`: UN comando per tutto il bin del girato. Dà il testo di ogni clip (trascrizione AI di Resolve: 15 clip in meno di 45 s, contro circa 4 minuti di whisper nel cloud) e i tagli calibrati con le code intere. Flusso del parlato: `analizza_parlato` → ordine e riprese doppie a Diego → `monta_sequenza` → `fotogrammi_ai_tagli`. Niente seconde trascrizioni di controllo.

## Novità 0.2.4 (21 nov 2026, SIMEL 005)

- `proposta_tagli`: code delle parole intere. La fine di ogni tratto arriva dove il livello scende al fondo stanza (+18 dB) per 80 ms, non al primo calo sotto -30 dB che troncava le parole ("luce", "di sì"). Calibrato sulle correzioni di Diego al montaggio SIMEL 005: scarto medio 1,7 frame. Legge anche mp4/mov e restituisce i frame.
- `monta_sequenza`: timeline nuova con più clip in fila, ogni inserimento verificato.

## Novità 0.2.3 (20 nov 2026, dopo REEL 003 Piero Angela)

- `render_sicuro`: Export Video e Export Audio sempre impostati (prima il Deliver ricordava "video spento" dall'ultimo render audio e uscivano file solo audio); parametri formato, codec, larghezza, altezza per il 4K MP4; i render lunghi rispondono "in_corso" entro ~55 s e si seguono con `stato_render` (prima superavano il limite di 80 s del collegamento); se non parte riprova da Edit con un job nuovo.
- `inserisci_clip`: la fine viene troncata alla lunghezza vera della clip; se Resolve rifiuta, prova le altre convenzioni prima di arrendersi.
- `sostituisci_clip`: nuova versione di un overlay nella stessa traccia e posizione.
- `trascrivi`: whisper gira in background; si richiama con lo stesso file finché dà il testo; accetta anche mov/mp4.
- `uniformita_color`: misura ogni clip in un punto dove è davvero visibile (non sotto un B-roll); le clip coperte del tutto sono elencate a parte. Restituisce etichette e id.
- `registra_controllo_scope` / `segna_modifica_color`: accettano id, etichetta `V1_003_nome` o nome (con nomi doppi le registra tutte e avvisa).
- `importa_asset`: anche dalle cartelle dei progetti (overlay in `REEL xxx/_claude`).
- Export dei frame: secondo tentativo da Edit.
- `stato_color`: avviso sui progetti YRGB non gestiti (esposizione con Offset in "Use timeline", non Gain in Linear).

## Cosa resta nella UI di Resolve (non esiste nell'API)

- Lettura degli scope; ruote, curve, qualifier, riduzione rumore: pagina Color, controllo dello schermo, poi `registra_controllo_scope`.
- Transizioni native di Resolve.
- Fader delle tracce e Loudness Meter di Fairlight; AI Audio Assistant.

## Installazione

1. Scarica `ResolveToolkit-x.y.z.pkg` da Releases (o dagli Artifacts di GitHub Actions).
2. Il pacchetto non è firmato: tasto destro sul file > Apri > Apri.
3. Riavvia Claude Desktop: compare `resolve-toolkit`.
4. Log: `~/Library/Logs/ResolveToolkit/installazione.log`.

Requisiti: Resolve Studio aperto, Preferenze > Generale > "External scripting using" = Local, Python 3.10+, ffmpeg (vendor di Tokiro 01, Homebrew, `/usr/local/bin` o `RESOLVE_TOOLKIT_FFMPEG`).

## Primo collaudo dal vivo

1. `sondaggio_api`, poi `avvio_reel` su un progetto di prova.
2. `inserisci_clip` di una clip corta (si calibra da solo), controllo a schermo.
3. `applica_effetto` punch_in + `render_di_prova` + `verifica_render_prova`: l'effetto si vede nel render?
4. `mappa_zone`: rileva visi e scritte? Apple Vision attivo?
5. `stato_color`: legge nodi ed etichette?
6. `analizza_brano` su una base Artlist col BPM noto.

## Sviluppo

```
pip install "mcp>=1.2" numpy pillow librosa soundfile opencv-python-headless pytest
python -m pytest -q tests
```
