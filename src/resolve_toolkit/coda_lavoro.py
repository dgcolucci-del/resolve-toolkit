"""Fa avanzare da sola la coda delle trascrizioni (0.2.19).

4 e 6 dic 2026 (Tessa, Prato Feste): la coda avanzava SOLO quando qualcuno richiamava trascrivi; 15 e 6 clip
sono rimaste "in coda" e sono state annullate dopo 10 e 19 minuti. Questo processo parte da solo quando in coda
c'è qualcosa, avvia una trascrizione dopo l'altra e si chiude quando la coda è vuota.
Uso: python -m resolve_toolkit.coda_lavoro
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

PAUSA_S = 3.0
MAX_ORE = 3.0


def _file_pid() -> str:
    from .lavoro import CARTELLA
    os.makedirs(CARTELLA, exist_ok=True)
    return os.path.join(CARTELLA, "coda_lavoro.pid")


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def in_esecuzione() -> int | None:
    try:
        pid = int(open(_file_pid()).read().strip())
    except (OSError, ValueError):
        return None
    return pid if _vivo(pid) else None


def assicura() -> dict:
    """Avvia il processo se non gira già. Ritorna {"pid", "avviato"}."""
    pid = in_esecuzione()
    if pid:
        return {"pid": pid, "avviato": False}
    from .lavoro import CARTELLA
    log = open(os.path.join(CARTELLA, "coda_lavoro.log"), "a")
    proc = subprocess.Popen([sys.executable, "-m", "resolve_toolkit.coda_lavoro"], stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=True)
    return {"pid": proc.pid, "avviato": True}


def ciclo() -> None:
    from . import montaggio
    with open(_file_pid(), "w") as f:
        f.write(str(os.getpid()))
    t0 = time.time()
    try:
        while time.time() - t0 < MAX_ORE * 3600:
            coda = montaggio._avanza_coda()
            if not coda:
                break
            time.sleep(PAUSA_S)
    finally:
        try:
            if open(_file_pid()).read().strip() == str(os.getpid()):
                os.remove(_file_pid())
        except OSError:
            pass


if __name__ == "__main__":
    ciclo()
