"""La finestra "Apri / Salva" del sistema, per scegliere file dalla UI web.

Il browser non da' il percorso dei file che si scelgono: per aprire un documento
(che ritrova i suoi asset accanto a se'), importare una foto senza copiarla o
allegarla alla chat serve il percorso vero. L'editor gira sul computer di chi lo
usa, quindi la finestra la apre il server: tkinter (libreria standard) in un
processo a parte, cosi' non si intreccia col ciclo del server ne' coi suoi thread.

Dove tkinter manca (Python senza Tk, Linux senza schermo) ``disponibile()`` e'
falso e la UI ripiega sul selettore del browser.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

IMMAGINI = "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif"

TIPI = {
    "open": [("Images and pedit documents", IMMAGINI + " *.json"), ("Images", IMMAGINI),
             ("pedit documents", "*.json"), ("All files", "*.*")],
    "import": [("Images", IMMAGINI), ("All files", "*.*")],
    "file": [("All files", "*.*"), ("Images", IMMAGINI)],
    "save": [("pedit document", "*.json")],
    "export": [("PNG", "*.png"), ("JPEG", "*.jpg *.jpeg"), ("WebP", "*.webp"), ("TIFF", "*.tif *.tiff"),
               ("All files", "*.*")],
}
TITOLI = {"open": "Open a photo or a pedit document", "import": "Import images as layers",
          "file": "Attach files to the chat", "save": "Save document as", "export": "Export image as"}
MULTI = {"import", "file"}

_SCRIPT = r"""
import json, sys
try:
    import tkinter as tk
    from tkinter import filedialog
except Exception:
    sys.exit(3)
a = json.loads(sys.argv[1])
r = tk.Tk()
r.withdraw()
try:
    r.attributes("-topmost", True)
except Exception:
    pass
r.update()
kw = {"parent": r, "title": a["titolo"], "filetypes": [tuple(t) for t in a["tipi"]]}
if a.get("cartella"):
    kw["initialdir"] = a["cartella"]
if a["modo"] in ("save", "export"):
    p = filedialog.asksaveasfilename(initialfile=a.get("nome") or "", defaultextension=a.get("estensione") or "", **kw)
    out = [p] if p else []
elif a["multi"]:
    out = list(filedialog.askopenfilenames(**kw))
else:
    p = filedialog.askopenfilename(**kw)
    out = [p] if p else []
r.destroy()
print(json.dumps(out))
"""


class NonDisponibile(RuntimeError):
    """Niente finestra di sistema qui: la UI usa il selettore del browser."""


def disponibile() -> bool:
    if os.environ.get("PEDIT_NO_DIALOG"):
        return False
    if importlib.util.find_spec("tkinter") is None:
        return False
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    return True


def _esegui(argomenti: dict, timeout: float) -> list[str]:
    """Il processo con la finestra; sostituita nei test."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _SCRIPT, json.dumps(argomenti)],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise NonDisponibile("the file dialog did not answer") from exc
    if r.returncode != 0:
        righe = (r.stderr or "").strip().splitlines()
        raise NonDisponibile(righe[-1] if righe else "the system file dialog is not available")
    try:
        return [str(x) for x in json.loads(r.stdout.strip().splitlines()[-1])]
    except (ValueError, IndexError) as exc:
        raise NonDisponibile("the file dialog gave an unreadable answer") from exc


def scegli(modo: str, cartella: str | None = None, nome: str | None = None,
           timeout: float = 900) -> list[str]:
    """Percorsi scelti (lista vuota se si annulla)."""
    if modo not in TIPI:
        raise ValueError(f"unknown dialog mode {modo!r}; available: {', '.join(TIPI)}")
    if not disponibile():
        raise NonDisponibile("the system file dialog is not available here")
    if cartella and not Path(cartella).is_dir():
        cartella = str(Path(cartella).parent) if Path(cartella).parent.is_dir() else None
    estensione = ".json" if modo == "save" else (Path(nome).suffix if modo == "export" and nome else "")
    scelti = _esegui({"modo": modo, "multi": modo in MULTI, "titolo": TITOLI[modo], "tipi": TIPI[modo],
                      "cartella": cartella, "nome": nome, "estensione": estensione}, timeout)
    return [str(Path(p)) for p in scelti if p]
