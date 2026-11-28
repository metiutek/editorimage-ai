"""Look gia' tarati: una catena di filtri con un nome al posto di venti parametri.

Un look non e' una scatola chiusa: applicato diventa effetti normali (o un
livello di regolazione), quindi ogni parametro resta modificabile e un Ctrl+Z
lo toglie tutto.

Oltre a quelli qui sotto ci sono i look dell'utente, in ``~/.pedit/looks.json``
(``PEDIT_HOME``): li crea l'agente con ``create_look`` o la UI salvando gli
effetti di un livello. Sono l'equivalente degli stili personali di vedit: un
gusto ricorrente diventa un nome. Stanno sulla macchina, non nel documento.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

LOOKS: dict[str, dict] = {
    "cinematic": {
        "desc": "Teal shadows, warm highlights, gentle contrast",
        "effects": [
            {"type": "curves", "params": {"rgb": [[0, 12], [64, 58], [192, 200], [255, 248]],
                                          "b": [[0, 30], [128, 128], [255, 225]],
                                          "r": [[0, 0], [128, 130], [255, 255]]}},
            {"type": "saturation", "params": {"amount": -0.1}},
            {"type": "vignette", "params": {"amount": 0.35, "softness": 0.6}},
        ]},
    "black_white": {
        "desc": "Contrasty black and white",
        "effects": [{"type": "grayscale", "params": {"amount": 1.0}},
                    {"type": "contrast", "params": {"amount": 0.25}}]},
    "warm": {"desc": "Golden hour warmth",
             "effects": [{"type": "temperature", "params": {"amount": 0.45}},
                         {"type": "vibrance", "params": {"amount": 0.2}}]},
    "cool": {"desc": "Cold, clean blue cast",
             "effects": [{"type": "temperature", "params": {"amount": -0.4}},
                         {"type": "contrast", "params": {"amount": 0.1}}]},
    "faded_film": {
        "desc": "Lifted blacks, soft contrast, grain",
        "effects": [{"type": "levels", "params": {"out_black": 28, "out_white": 238}},
                    {"type": "saturation", "params": {"amount": -0.2}},
                    {"type": "noise", "params": {"amount": 0.12, "mono": True}}]},
    "vivid": {"desc": "Punchy colors for social",
              "effects": [{"type": "vibrance", "params": {"amount": 0.5}},
                          {"type": "contrast", "params": {"amount": 0.2}},
                          {"type": "sharpen", "params": {"amount": 0.5}}]},
    "matte": {"desc": "Flat matte with muted colors",
              "effects": [{"type": "curves", "params": {"rgb": [[0, 35], [128, 128], [255, 230]]}},
                          {"type": "saturation", "params": {"amount": -0.25}}]},
    "vintage": {"desc": "Sepia-tinted, faded and vignetted",
                "effects": [{"type": "sepia", "params": {"amount": 0.55}},
                            {"type": "levels", "params": {"out_black": 20}},
                            {"type": "vignette", "params": {"amount": 0.5}},
                            {"type": "noise", "params": {"amount": 0.1}}]},
    "dramatic": {"desc": "Deep shadows, strong local contrast",
                 "effects": [{"type": "contrast", "params": {"amount": 0.45}},
                             {"type": "shadows_highlights", "params": {"shadows": -0.2, "highlights": 0.4}},
                             {"type": "saturation", "params": {"amount": -0.15}},
                             {"type": "vignette", "params": {"amount": 0.55}}]},
    "clean_portrait": {"desc": "Soft skin-friendly brightening",
                       "effects": [{"type": "shadows_highlights", "params": {"shadows": 0.25}},
                                   {"type": "vibrance", "params": {"amount": 0.15}},
                                   {"type": "temperature", "params": {"amount": 0.1}}]},
}


MAX_EFFETTI = 24


def _file() -> Path:
    return Path(os.environ.get("PEDIT_HOME") or (Path.home() / ".pedit")) / "looks.json"


def utente() -> dict[str, dict]:
    """I look salvati dall'utente; un file rotto vale come vuoto."""
    try:
        dati = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in dati.items() if isinstance(v, dict) and isinstance(v.get("effects"), list)}


def tutti() -> dict[str, dict]:
    """Quelli pronti e quelli dell'utente; un nome dell'utente non copre uno pronto."""
    return {**{k: {**v, "user": True} for k, v in utente().items() if k not in LOOKS}, **LOOKS}


def trova(name: str) -> dict:
    looks = tutti()
    if name not in looks:
        raise ValueError(f"unknown look {name!r}; available: {', '.join(looks)}")
    return looks[name]


def nome_valido(name: str) -> str:
    n = re.sub(r"[^a-z0-9_]+", "_", (name or "").strip().lower()).strip("_")[:40]
    if not n:
        raise ValueError("the look needs a name (letters, digits, _)")
    return n


def salva(name: str, effects: list[dict], desc: str = "") -> dict:
    """Crea o aggiorna un look dell'utente. Gli effetti si validano qui: un look
    rotto si scopre adesso, non quando lo si applica."""
    from . import effects as fx

    n = nome_valido(name)
    if n in LOOKS:
        raise ValueError(f"{n!r} is a built-in look: choose another name")
    if not effects:
        raise ValueError("a look needs at least one effect")
    if len(effects) > MAX_EFFETTI:
        raise ValueError(f"at most {MAX_EFFETTI} effects in a look")
    catena = []
    for e in effects:
        if not isinstance(e, dict) or "type" not in e:
            raise ValueError("each effect is {\"type\": ..., \"params\": {...}}")
        if fx.REGISTRY.get(e["type"], {}).get("kind") != "filter":
            raise ValueError(f"{e['type']!r} is not a filter: a look is a chain of filters (no styles)")
        catena.append({"type": e["type"], "params": fx.validate(e["type"], e.get("params") or {})})
    dati = utente()
    dati[n] = {"desc": (desc or "").strip()[:200] or "Your look", "effects": catena}
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"~{f.name}")
    tmp.write_text(json.dumps(dati, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return {"name": n, "effects": [e["type"] for e in catena]}


def elimina(name: str) -> dict:
    dati = utente()
    if name in LOOKS:
        raise ValueError(f"{name!r} is a built-in look and cannot be deleted")
    if name not in dati:
        raise ValueError(f"no look of yours named {name!r}")
    del dati[name]
    f = _file()
    tmp = f.with_name(f"~{f.name}")
    tmp.write_text(json.dumps(dati, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return {"deleted": name}


def describe() -> list[dict]:
    return [{"name": k, "desc": v["desc"], "effects": [e["type"] for e in v["effects"]],
             **({"user": True} if v.get("user") else {})}
            for k, v in tutti().items()]
