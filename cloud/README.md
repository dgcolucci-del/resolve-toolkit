# Script per il cloud di Claude e per il Linux del Mac

**Dal 1° dicembre 2026 si usano sul Mac, non nel cloud.** Nel Linux interno del Mac di Diego, in `Tokiro 01/Progetti Video 2026/vendor/ml`, ci sono:
- un ambiente Python con numpy e onnxruntime;
- gli script `battute.py` e `allinea_parole.py`;
- in `modelli/`, il modello italiano di allineamento in ONNX (generato con `esporta_w2v_onnx.py`) e il modello di Beat This!.

Tutto resta installato tra una chat e l'altra, e non serve torch:

    cd "$HOME/mnt/Progetti Video 2026/vendor/ml" && export HOME="$PWD/home" BEAT_THIS_MODELLI="$PWD/modelli/beat_this"
    venv/bin/python allinea_parole.py CLIP.wav --json CLIP.trascrizione.json --onnx modelli/w2v_it.onnx -o OUT.json
    venv/bin/python battute.py BRANO.wav --bpm-artlist N -o battute.json

Prove sul Mac:

| Script | Prova | Tempo | RAM |
|---|---|---|---|
| `allinea_parole.py` | C6995, tempi identici a WhisperX | 3,3 s | 1,4 GB |
| `battute.py` | Maison House, 109,99 BPM contro 110 di Artlist | 8 s | 0,8 GB |

Perché non torch sul Mac:
- lo spazio temporaneo del Linux è di 3 GB;
- download.pytorch.org è bloccato;
- sulle cartelle collegate i file non si possono sostituire.

Per lo stesso motivo il modello si copia su Tokiro con `device_commit_files`, a pezzi da meno di 400 MB.

Il Toolkit gira sul Mac di Diego, che è un Intel con Python 3.14. Lì torch, WhisperX e onnxruntime non si installano. Questi due script girano quindi nel cloud di Claude. Il Toolkit legge i loro risultati, che sono file JSON.

Il cloud si azzera a ogni chat. A ogni chat va rifatta l'installazione con `bash cloud/installa.sh`, che richiede qualche minuto. Il comando `istruzioni_cloud` del Toolkit riporta la stessa procedura.

| Script | Cosa fa | Il Toolkit lo legge con |
|---|---|---|
| `battute.py` | Calcola battiti e primo battito di ogni battuta con Beat This! (CPJKU, ISMIR 2024, licenza MIT). Usa l'export ONNX `musetric/beat-this-onnx` a una revisione fissata. | `analizza_brano(file, bpm_artlist, battiti_json)` |
| `allinea_parole.py` | Trova i tempi di ogni parola con WhisperX (allineamento forzato wav2vec2) su un testo già trascritto. | `tempi_parole_allineati(file_json, file_audio)` |

## Prove del 30 novembre 2026

**Beat This! in ONNX contro il modello PyTorch originale**

Su 4 basi Artlist, il 100% dei battiti coincide entro 20 ms. Lo spettrogramma calcolato con numpy differisce al massimo di 1,1e-4 da quello di torchaudio.

**BPM da Beat This!, calcolato sulle battute regolari**

| Base | Beat This! | Artlist | Griglia del Toolkit |
|---|---|---|---|
| War Drums | 117,02 | 117 | 117,42 |
| Get Funky | 95,01 | 95 | 95,0 |
| Copacabana Trap | 82,04 | 81 | 82,0 |
| Maison House | 110,09 | 110 | 109,95 |

Su Copacabana Trap i due metodi concordano su 82, mentre Artlist dichiara 81.

**Posizione dei battiti**

- Su una base di prova con l'hi-hat in levare, la griglia del Toolkit si è agganciata ai levari. Beat This! invece stava sui battiti veri.
- Su Maison House le due griglie sono sfasate di 143 ms. Non è dimostrato quale delle due sia giusta. In questi casi `analizza_brano` risponde `griglie_da_verificare_all_ascolto`: prima di tagliare si ascolta e decide Diego.
- I battiti grezzi di Beat This! a volte raddoppiano il tempo, cioè segnano anche le suddivisioni. Per questo il BPM si calcola dalle battute regolari e non dai battiti.

**WhisperX in italiano** (Piero Angela, C6995)

| Parola | whisper.cpp | WhisperX | Voce vera |
|---|---|---|---|
| "Oggi" (prima parola) | 0,00 s | 1,20 s | da 1,17 s |

Il modello di allineamento predefinito per l'italiano si scarica da download.pytorch.org, che dal cloud è bloccato. Si usa al suo posto `jonatasgrosman/wav2vec2-large-xlsr-53-italian` da HuggingFace.

WhisperX divide il testo in frasi con NLTK `punkt_tab`, che dal cloud non si scarica. Lo script lo sostituisce con "una frase per segmento", perché i segmenti sono già tagliati sulle pause.
