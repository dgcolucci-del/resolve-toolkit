# Script per il cloud di Claude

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
