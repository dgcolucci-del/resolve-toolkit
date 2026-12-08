import pytest


@pytest.fixture(autouse=True)
def video_presente(monkeypatch, request):
    """I render finti dei test sono file vuoti: di default fingiamo che abbiano la traccia video.
    I test con il marcatore `senza_video` vedono il controllo vero."""
    if request.node.get_closest_marker("senza_video") or request.node.get_closest_marker("file_veri"):
        return
    from resolve_toolkit import lavoro, operazioni
    monkeypatch.setattr(operazioni.audio, "formato", lambda path: {"codec_video": "h264"})
    if not request.node.get_closest_marker("file_veri"):
        # i file finti dei test non sono video veri: la decodifica di prova (0.2.19) si salta
        monkeypatch.setattr(lavoro, "prepara_per_resolve", lambda percorsi: (list(percorsi), []))
import os
os.environ.setdefault("RESOLVE_TOOLKIT_SENZA_CODA_LAVORO", "1")  # nei test la coda avanza solo a mano
