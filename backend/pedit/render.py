"""Documento -> pixel.

Il render e' una funzione pura del documento: niente stato, niente casualita'
(il rumore ha il suo seme). L'anteprima nella UI, l'immagine che guarda
l'agente e il file esportato escono da qui, quindi quello che si vede e' quello
che si esporta.

Ogni livello si disegna su una tela trasparente grande quanto il documento,
poi: filtri -> maschera -> stili -> opacita' -> fusione con cio' che sta sotto.
Un livello di regolazione invece prende il composito sotto di lui, ci applica
i suoi filtri e lo rimescola attraverso la propria maschera.

``scale`` serve alle anteprime: si renderizza tutto piu' piccolo, e le
lunghezze in pixel (sfocature, ombre, contorni, testo) scalano con lui.

Velocita', senza cambiare i pixel:

- un livello e' una *tessera* (array, x, y): solo il rettangolo che occupa, e
  solo quello si fonde;
- le operazioni che guardano un pixel per volta vanno a fasce di righe, che
  stanno nella cache del processore, su piu' thread;
- contenuti, tessere e composito sotto il livello che si sta modificando
  restano in memoria (``_Memoria``, limitata in byte). La chiave e' l'impronta
  di cio' che li determina, file compresi: il render resta una funzione pura.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import effects as fx
from . import pixelart
from .model import IMAGE_EXTS, PLACED_TYPES, Layer, Project, TextStyle, to_dict

# --------------------------------------------------------------------------
# memoria di lavoro e fasce
# --------------------------------------------------------------------------

MB = 1024 * 1024


class _Memoria:
    """Cache LRU limitata in byte, usabile da piu' thread. I valori non si modificano mai."""

    def __init__(self, massimo: int):
        self.massimo = massimo
        self._voci: "OrderedDict[Any, tuple[Any, int]]" = OrderedDict()
        self._byte = 0
        self._lock = threading.Lock()

    def prendi(self, chiave: Any) -> Any:
        with self._lock:
            v = self._voci.get(chiave)
            if v is None:
                return None
            self._voci.move_to_end(chiave)
            return v[0]

    def metti(self, chiave: Any, valore: Any, byte: int) -> None:
        # una voce enorme (un export a piena risoluzione) caccerebbe tutte le altre
        if byte > self.massimo // 2:
            return
        with self._lock:
            vecchia = self._voci.pop(chiave, None)
            if vecchia is not None:
                self._byte -= vecchia[1]
            self._voci[chiave] = (valore, byte)
            self._byte += byte
            while self._byte > self.massimo:
                _, (_, tolti) = self._voci.popitem(last=False)
                self._byte -= tolti

    def svuota(self) -> None:
        with self._lock:
            self._voci.clear()
            self._byte = 0


_FILE = _Memoria(512 * MB)        # immagini aperte dal disco
_CONTENUTI = _Memoria(256 * MB)   # contenuto di un livello alla scala giusta, prima di posarlo
_TESSERE = _Memoria(384 * MB)     # livelli finiti, maschera e stili compresi
_PREFISSI = _Memoria(256 * MB)    # composito sotto il livello che si sta modificando


def svuota_memoria() -> None:
    for m in (_FILE, _CONTENUTI, _TESSERE, _PREFISSI):
        m.svuota()
    _ULTIME.clear()


_FASCIA = 64
_OPERAI = max(1, min(6, (os.cpu_count() or 2) // 2))
_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()


def _a_fasce(fn: Callable[[slice], None], h: int, w: int) -> None:
    """``fn(righe)`` su fasce di righe, in parallelo se l'area lo merita.

    ``fn`` non deve chiamare a sua volta ``_a_fasce``: gli operai sono pochi e si
    aspetterebbero fra loro.
    """
    global _pool
    fasce = [slice(y, min(y + _FASCIA, h)) for y in range(0, h, _FASCIA)]
    if h * w < 150_000 or _OPERAI == 1 or len(fasce) == 1:
        for f in fasce:
            fn(f)
        return
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(_OPERAI, thread_name_prefix="pedit-render")
    for _ in _pool.map(fn, fasce):
        pass


# --------------------------------------------------------------------------
# asset su disco (con cache)
# --------------------------------------------------------------------------


def resolve(path: str, base_dir: str | None) -> Path:
    p = Path(path)
    if not p.is_absolute() and base_dir:
        p = Path(base_dir) / p
    return p


def _chiave_file(p: Path) -> tuple:
    st = p.stat()
    return (str(p), st.st_mtime_ns, st.st_size)


def load_image(path: str | Path) -> Image.Image:
    """Immagine RGBA, con la rotazione EXIF applicata. Tenuta in cache per mtime."""
    p = Path(path)
    try:
        key = _chiave_file(p)
    except OSError as exc:
        raise FileNotFoundError(f"image not found: {p}") from exc
    img = _FILE.prendi(key)
    if img is None:
        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im)
            img = im.convert("RGBA")
        _FILE.metti(key, img, img.width * img.height * 4)
    return img


# --------------------------------------------------------------------------
# font
# --------------------------------------------------------------------------

_FAMIGLIE = {
    "sans": ["arial", "segoeui", "helvetica", "DejaVuSans", "LiberationSans-Regular", "Roboto-Regular"],
    "serif": ["times", "georgia", "DejaVuSerif", "LiberationSerif-Regular"],
    "mono": ["consola", "cour", "DejaVuSansMono", "LiberationMono-Regular"],
    "display": ["impact", "Anton-Regular", "BebasNeue-Regular", "arialbd", "DejaVuSans-Bold"],
    "handwriting": ["comic", "segoepr", "DejaVuSans"],
}
_VARIANTI = {
    # (bold, italic) -> suffissi tipici dei file di Windows e Linux
    (True, False): ["bd", "b", "-Bold", "Bold"],
    (False, True): ["i", "-Italic", "-Oblique", "Italic"],
    (True, True): ["bi", "z", "-BoldItalic", "-BoldOblique", "BoldItalic"],
}


def _cartelle_font() -> list[Path]:
    out = []
    if sys.platform == "win32":
        out.append(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            out.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        out += [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    else:
        out += [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".fonts",
                Path.home() / ".local/share/fonts"]
    out.append(Path(__file__).resolve().parent / "fonts")
    return [p for p in out if p.is_dir()]


_INDICE: dict[str, Path] | None = None


def _indice_font() -> dict[str, Path]:
    global _INDICE
    if _INDICE is None:
        idx: dict[str, Path] = {}
        for d in _cartelle_font():
            for f in d.rglob("*"):
                if f.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    idx.setdefault(f.stem.lower(), f)
        _INDICE = idx
    return _INDICE


def font_path(font: str, bold: bool = False, italic: bool = False) -> Path | None:
    """Famiglia ('sans', 'serif'...), nome di file ('arial') o percorso."""
    if font and Path(font).suffix.lower() in (".ttf", ".otf", ".ttc") and Path(font).is_file():
        return Path(font)
    idx = _indice_font()
    nomi = _FAMIGLIE.get(font, [font] + _FAMIGLIE["sans"])
    for nome in nomi:
        base = nome.lower()
        if bold or italic:
            for suf in _VARIANTI[(bold, italic)]:
                if (base + suf.lower()) in idx:
                    return idx[base + suf.lower()]
        if base in idx:
            return idx[base]
    return None


def list_fonts() -> list[str]:
    return sorted({*(_FAMIGLIE), *(k for k in _indice_font())})


def get_font(font: str, size: float, bold: bool = False, italic: bool = False) -> ImageFont.FreeTypeFont:
    size = max(1, int(round(size)))
    p = font_path(font, bold, italic)
    if p is not None:
        try:
            return ImageFont.truetype(str(p), size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def _a_capo(testo: str, font, max_w: float, draw: ImageDraw.ImageDraw) -> str:
    if max_w <= 0:
        return testo
    righe = []
    for par in testo.split("\n"):
        cur = ""
        for parola in par.split(" "):
            prova = (cur + " " + parola).strip()
            if cur and draw.textlength(prova, font=font) > max_w:
                righe.append(cur)
                cur = parola
            else:
                cur = prova
        righe.append(cur)
    return "\n".join(righe)


# --------------------------------------------------------------------------
# contenuto dei livelli, gia' alla scala giusta
# --------------------------------------------------------------------------


def _text_image(layer: Layer, k: float) -> tuple[Image.Image, tuple[float, float]]:
    """Il testo si disegna direttamente alla dimensione finale: niente sgranature."""
    st = layer.style
    font = get_font(st.font, st.size * k, st.bold, st.italic)
    stroke = int(round(st.stroke_width * k))
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    testo = _a_capo(layer.text or "", font, st.max_width * k, tmp)
    spacing = max(0, int(round((st.line_spacing - 1.0) * st.size * k)))
    box = tmp.multiline_textbbox((0, 0), testo, font=font, spacing=spacing, align=st.align,
                                 stroke_width=stroke)
    # con piu' righe centrate il riquadro cade su mezzi pixel: si allarga ai pixel interi
    x0, y0 = math.floor(box[0]), math.floor(box[1])
    w, h = max(1, math.ceil(box[2]) - x0), max(1, math.ceil(box[3]) - y0)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.multiline_text((-x0, -y0), testo, font=font, fill=fx.parse_color(st.color),
                     spacing=spacing, align=st.align, stroke_width=stroke,
                     stroke_fill=fx.parse_color(st.stroke_color))
    return img, (w / k, h / k)


def text_size(layer: Layer) -> tuple[float, float]:
    """Ingombro del testo in pixel del documento (alla scala del livello)."""
    return _misura_testo(layer.text or "", json.dumps(to_dict(layer.style), sort_keys=True))


@lru_cache(maxsize=512)
def _misura_testo(testo: str, stile: str) -> tuple[float, float]:
    # lo stile come JSON: un dataclass modificabile non puo' fare da chiave
    ly = Layer(id="", type="text", text=testo, style=TextStyle(**json.loads(stile)))
    return _text_image(ly, 1.0)[1]


def _shape_image(layer: Layer, k: float) -> tuple[Image.Image, tuple[float, float]]:
    sh = layer.shape
    sw = sh.stroke_width * k if sh.stroke else 0.0
    pad = int(math.ceil(sw / 2)) + 1
    w, h = max(1, int(round(sh.w * k))), max(1, int(round(sh.h * k)))
    # 4x e poi giu': bordi lisci senza dipendere dall'antialias di ImageDraw
    ss = 4
    img = Image.new("RGBA", ((w + 2 * pad) * ss, (h + 2 * pad) * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fill = fx.parse_color(sh.fill) if sh.fill else None
    outline = fx.parse_color(sh.stroke) if sh.stroke and sw > 0 else None
    width = int(round(sw * ss)) if outline else 0
    box = [pad * ss, pad * ss, (pad + w) * ss - 1, (pad + h) * ss - 1]
    if sh.kind == "rect":
        r = sh.radius * k * ss
        if r > 0:
            d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)
        else:
            d.rectangle(box, fill=fill, outline=outline, width=width)
    elif sh.kind == "ellipse":
        d.ellipse(box, fill=fill, outline=outline, width=width)
    elif sh.kind in ("line", "polygon"):
        pts = sh.points or [[0, 0], [sh.w, sh.h]]
        xy = [((pad + px * k) * ss, (pad + py * k) * ss) for px, py in pts]
        if sh.kind == "line":
            col = outline or fill or (255, 255, 255, 255)
            d.line(xy, fill=col, width=max(1, int(round(max(sw, 2 * k) * ss))), joint="curve")
        else:
            d.polygon(xy, fill=fill, outline=outline, width=width)
    img = img.resize((w + 2 * pad, h + 2 * pad), Image.Resampling.LANCZOS)
    # il padding (per il contorno) e' simmetrico: centrando l'immagine sul centro
    # della forma, la forma cade esattamente in x, y
    return img, (sh.w, sh.h)


def _pixel_image(layer: Layer, k: float) -> tuple[Image.Image, tuple[float, float]]:
    """Una cella = un pixel, poi ingrandita senza interpolare: i quadratini restano netti."""
    px = layer.pixels
    nat = (px.width * px.cell, px.height * px.cell)
    img = Image.fromarray(pixelart.to_rgba(px), "RGBA")
    w, h = max(1, int(round(nat[0] * k))), max(1, int(round(nat[1] * k)))
    return img.resize((w, h), Image.Resampling.NEAREST), nat


def _image_content(layer: Layer, project: Project, base_dir: str | None,
                   k: float) -> tuple[Image.Image, tuple[float, float]]:
    a = project.asset(layer.asset)
    img = load_image(resolve(a.path, base_dir))
    if layer.crop:
        x, y, w, h = (int(round(v)) for v in layer.crop)
        img = img.crop((x, y, x + w, y + h))
    w0, h0 = img.size
    tw, th = max(1, int(round(w0 * k))), max(1, int(round(h0 * k)))
    if (tw, th) != (w0, h0):
        img = img.resize((tw, th), Image.Resampling.LANCZOS if k < 1 else Image.Resampling.BICUBIC)
    return img, (float(w0), float(h0))


def content_size(layer: Layer, project: Project, base_dir: str | None = None) -> tuple[float, float]:
    """Dimensione del contenuto in pixel del documento, gia' moltiplicata per ``scale``."""
    if layer.type == "image":
        a = project.asset(layer.asset)
        if layer.crop:
            w, h = layer.crop[2], layer.crop[3]
        else:
            w, h = a.width, a.height
    elif layer.type == "text":
        w, h = text_size(layer)
    elif layer.type == "shape":
        w, h = layer.shape.w, layer.shape.h
    elif layer.type == "pixel":
        px = layer.pixels
        w, h = px.width * px.cell, px.height * px.cell
    else:
        return float(project.width), float(project.height)
    return w * layer.scale, h * layer.scale


def _fill_image(layer: Layer, W: int, H: int) -> Image.Image:
    f = layer.fill
    c1 = np.array(fx.parse_color(f.color), np.float32) / 255
    if f.kind == "solid":
        arr = np.broadcast_to(c1, (H, W, 4)).copy()
        return fx.to_pil(arr)
    c2 = np.array(fx.parse_color(f.color2), np.float32) / 255
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    if f.kind == "linear":
        ang = math.radians(f.angle)
        dx, dy = math.sin(ang), -math.cos(ang)    # 90 = da sinistra a destra, 180 = dall'alto in basso
        proj = (xx - W / 2) * dx + (yy - H / 2) * dy
        half = abs(W / 2 * dx) + abs(H / 2 * dy)
        t = np.clip(proj / max(2 * half, 1e-6) + 0.5, 0, 1)
    else:
        cx, cy = f.cx * W, f.cy * H
        r = math.hypot(max(cx, W - cx), max(cy, H - cy))
        t = np.clip(np.hypot(xx - cx, yy - cy) / max(r, 1e-6), 0, 1)
    arr = c1 * (1 - t[..., None]) + c2 * t[..., None]
    return fx.to_pil(arr.astype(np.float32))


Riquadro = tuple[int, int, int, int]
# un livello posato: pixel e angolo sulla tela. Non si modifica: puo' stare in cache
Tessera = tuple[np.ndarray, int, int]


def _taglia(x0: float, y0: float, x1: float, y1: float, W: int, H: int) -> Riquadro | None:
    """Riquadro intero dentro la tela, o None se ne resta fuori."""
    a, b = max(0, math.floor(x0)), max(0, math.floor(y0))
    c, d = min(W, math.ceil(x1)), min(H, math.ceil(y1))
    return (a, b, c, d) if c > a and d > b else None


def _stroke_tile(st, W: int, H: int, s: float) -> Tessera | None:
    """Copertura di una pennellata (0..1), durezza e opacita' comprese, sul suo riquadro."""
    size = max(1.0, st.size * s)
    pts = [(px * s, py * s) for px, py in st.points]
    soft = (1 - st.hardness) * size / 2
    # la sfocatura di Pillow arriva a circa 3 raggi
    pad = size / 2 + 2 + (3 * soft + 4 if soft > 0.3 else 0)
    r = _taglia(min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad,
                max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad, W, H)
    if r is None:
        return None
    x0, y0, x1, y1 = r
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    d = ImageDraw.Draw(m)
    pts = [(x - x0, y - y0) for x, y in pts]
    if len(pts) > 1:
        d.line(pts, fill=255, width=max(1, int(round(size))), joint="curve")
    for x, y in {pts[0], pts[-1]}:
        d.ellipse([x - size / 2, y - size / 2, x + size / 2, y + size / 2], fill=255)
    if soft > 0.3:
        m = m.filter(ImageFilter.GaussianBlur(soft))
    return np.asarray(m, np.float32) / 255 * st.opacity, x0, y0


def _stroke_alpha(st, W: int, H: int, s: float) -> np.ndarray:
    """La pennellata su tutta la tela."""
    out = np.zeros((H, W), np.float32)
    t = _stroke_tile(st, W, H, s)
    if t is not None:
        a, x, y = t
        out[y:y + a.shape[0], x:x + a.shape[1]] = a
    return out


def _finestra(arr: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    """Copia di ``arr[y:y+h, x:x+w]``; fuori dalla tela e' trasparente."""
    H, W = arr.shape[:2]
    out = np.zeros((h, w, arr.shape[2]), arr.dtype)
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 > x0 and y1 > y0:
        out[y0 - y:y1 - y, x0 - x:x1 - x] = arr[y0:y1, x0:x1]
    return out


def _stringi(t: Tessera) -> Tessera | None:
    """Toglie i bordi trasparenti di una tessera; None se non resta niente."""
    arr, x, y = t
    pieni = arr[..., 3] > 0
    righe = np.flatnonzero(pieni.any(axis=1))
    if not len(righe):
        return None
    colonne = np.flatnonzero(pieni.any(axis=0))
    y0, y1, x0, x1 = int(righe[0]), int(righe[-1]) + 1, int(colonne[0]), int(colonne[-1]) + 1
    return arr[y0:y1, x0:x1], x + x0, y + y0


def _allarga(t: Tessera, pad: int | None, W: int, H: int) -> Tessera:
    """Tessera con ``pad`` pixel trasparenti in piu' per lato, dentro la tela (None = tutta la tela)."""
    arr, x, y = t
    h, w = arr.shape[:2]
    if pad is None:
        x0, y0, x1, y1 = 0, 0, W, H
    else:
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
    if (x0, y0, x1, y1) == (x, y, x + w, y + h):
        return t
    out = np.zeros((y1 - y0, x1 - x0, 4), np.float32)
    out[y - y0:y - y0 + h, x - x0:x - x0 + w] = arr
    return out, x0, y0


def _sfoca(arr: np.ndarray, r: float) -> np.ndarray:
    if r <= 0.3:
        return arr
    # la bassa frequenza perdona gli 8 bit: basta Pillow
    im = Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r)), np.float32) / 255


def _clone_top(st, sotto: np.ndarray, t: Tessera, s: float) -> np.ndarray:
    """I pixel del timbro: ``sotto`` spostato di ``clone``; con heal, rifusi sulla luce d'arrivo."""
    a, x0, y0 = t
    h, w = a.shape
    H, W = sotto.shape[:2]
    dx, dy = (int(round(v * s)) for v in st.clone)
    r = max(1.0, st.size * s / 3) if st.heal else 0.0
    # con heal serve un po' di contorno, perche' la sfocatura veda i vicini veri
    pad = math.ceil(3 * r) + 4 if st.heal else 0
    ex0, ey0, ex1, ey1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x0 + w + pad), min(H, y0 + h + pad)
    src = _finestra(sotto, ex0 + dx, ey0 + dy, ex1 - ex0, ey1 - ey0)
    if st.heal:
        # bassa frequenza dalla zona di arrivo, dettaglio dalla sorgente
        qui = sotto[ey0:ey1, ex0:ex1, :3]
        src[..., :3] = np.clip(src[..., :3] + _sfoca(qui, r) - _sfoca(src[..., :3], r), 0, 1)
    top = src[y0 - ey0:y0 - ey0 + h, x0 - ex0:x0 - ex0 + w]
    top[..., 3] *= a
    return top


def _quant(arr: np.ndarray) -> np.ndarray:
    """Passa dagli 8 bit, come un'immagine: i livelli hanno tutti la stessa precisione."""
    out = np.empty_like(arr)

    def fascia(r: slice) -> None:
        np.divide((np.clip(arr[r], 0, 1) * 255.0 + 0.5).astype(np.uint8), 255.0, out=out[r], dtype=np.float32)
    _a_fasce(fascia, *arr.shape[:2])
    return out


def _paint_tile(layer: Layer, W: int, H: int, s: float, sotto: np.ndarray | None = None) -> Tessera | None:
    """Pennellate in ordine; ``erase`` toglie alpha a cio' che e' gia' dipinto.

    Una pennellata ``clone`` copia da ``sotto`` (il composito sotto il livello);
    senza ``sotto`` non disegna niente.
    """
    strokes = [st for st in layer.strokes if st.points]
    canvas = None
    fatte = 0
    chiave = None
    if strokes and not has_clone(layer):
        # chi dipinge aggiunge una pennellata per volta: si riparte da quelle di prima
        impronte = [json.dumps(to_dict(st), sort_keys=True) for st in strokes]
        chiave = ("paint", W, H, s, tuple(impronte))
        pronta = _CONTENUTI.prendi(("paint", W, H, s, tuple(impronte[:-1]))) if len(strokes) > 1 else None
        if pronta is not None:
            canvas, fatte = pronta.copy(), len(strokes) - 1
    if canvas is None:
        canvas = np.zeros((H, W, 4), np.float32)
    for st in strokes[fatte:]:
        t = _stroke_tile(st, W, H, s)
        if t is None:
            continue
        a, x, y = t
        zona = canvas[y:y + a.shape[0], x:x + a.shape[1]]
        if st.erase:
            zona[..., 3] *= 1 - a
            continue
        if st.clone:
            if sotto is None:
                continue
            top = _clone_top(st, sotto, t, s)
        else:
            col = np.array(fx.parse_color(st.color), np.float32) / 255
            top = np.empty_like(zona)
            top[..., :3] = col[:3]
            top[..., 3] = a * col[3]
        zona[:] = fx._over(top, zona)
    if chiave is not None:
        _CONTENUTI.metti(chiave, canvas, canvas.nbytes)
    t = _stringi((canvas, 0, 0))
    return None if t is None else (_quant(t[0]), t[1], t[2])


def has_clone(layer: Layer) -> bool:
    return layer.type == "paint" and any(st.clone for st in layer.strokes)


# --------------------------------------------------------------------------
# posizionamento e maschere
# --------------------------------------------------------------------------


def _trasforma(img: Image.Image, layer: Layer, native: tuple[float, float],
               s: float) -> tuple[Image.Image, int, int]:
    """Ribalta e ruota ``img`` (gia' scalato); restituisce anche dove cade il suo angolo sulla tela."""
    if layer.flip_h:
        img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if layer.flip_v:
        img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    if layer.rotation % 360:
        # positivo = orario, come in Photoshop; PIL ruota in senso antiorario
        resample = Image.Resampling.NEAREST if layer.type == "pixel" else Image.Resampling.BICUBIC
        img = img.rotate(-layer.rotation, resample=resample, expand=True)
    cx = (layer.x + native[0] * layer.scale / 2) * s
    cy = (layer.y + native[1] * layer.scale / 2) * s
    return img, int(round(cx - img.width / 2)), int(round(cy - img.height / 2))


def _mask_array(layer: Layer, project: Project, base_dir: str | None, s: float, W: int, H: int,
                native: tuple[float, float] | None, content_px: tuple[int, int] | None) -> np.ndarray | None:
    m = layer.mask
    if m is None:
        return None
    if m.kind in ("rect", "ellipse"):
        im = Image.new("L", (W, H), 0)
        x, y, w, h = (v * s for v in (m.box or [0, 0, project.width, project.height]))
        d = ImageDraw.Draw(im)
        (d.rectangle if m.kind == "rect" else d.ellipse)([x, y, x + w, y + h], fill=255)
    elif m.kind == "paint":
        im = Image.new("L", (W, H), int(round(255 * min(1.0, max(0.0, m.base)))))
    elif m.kind == "image":
        a = project.asset(m.asset)
        mim = load_image(resolve(a.path, base_dir))
        # una maschera RGBA usa il suo alpha se ce l'ha, altrimenti la luminanza
        alpha = mim.getchannel("A")
        mim = alpha if alpha.getextrema()[0] < 255 else mim.convert("L")
        if layer.type == "image" and layer.crop:
            cx, cy, cw, ch = (int(round(v)) for v in layer.crop)
            src_a = project.asset(layer.asset)
            if mim.size != (src_a.width, src_a.height):
                mim = mim.resize((src_a.width, src_a.height), Image.Resampling.BILINEAR)
            mim = mim.crop((cx, cy, cx + cw, cy + ch))
        if native is not None and content_px is not None and layer.type in PLACED_TYPES:
            mim = mim.resize(content_px, Image.Resampling.BILINEAR)
            mim, mx, my = _trasforma(mim, layer, native, s)
            im = Image.new("L", (W, H), 0)
            im.paste(mim, (mx, my))
        else:
            im = mim.resize((W, H), Image.Resampling.BILINEAR)
    else:
        return None
    if m.strokes:
        arr = np.asarray(im, np.float32) / 255   # la divisione ne fa gia' una copia
        for st in m.strokes:
            if not st.points:
                continue
            t = _stroke_tile(st, W, H, s)
            if t is None:
                continue
            a, tx, ty = t
            r, g, b, _ = fx.parse_color(st.color)
            # erase su una maschera = torna visibile, come il bianco
            v = 1.0 if st.erase else (r + g + b) / 765
            zona = arr[ty:ty + a.shape[0], tx:tx + a.shape[1]]
            zona[:] = zona * (1 - a) + v * a
        im = Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "L")
    if m.feather > 0:
        im = im.filter(ImageFilter.GaussianBlur(m.feather * s))
    arr = np.asarray(im, np.float32) / 255
    if m.invert:
        arr = 1 - arr
    return arr * m.density


# --------------------------------------------------------------------------
# fusioni (W3C compositing, alpha non premoltiplicato)
# --------------------------------------------------------------------------


def _lum(c: np.ndarray) -> np.ndarray:
    return 0.3 * c[..., 0:1] + 0.59 * c[..., 1:2] + 0.11 * c[..., 2:3]


def _clip_color(c: np.ndarray) -> np.ndarray:
    lu = _lum(c)
    n = c.min(axis=-1, keepdims=True)
    x = c.max(axis=-1, keepdims=True)
    c = np.where(n < 0, lu + (c - lu) * lu / np.maximum(lu - n, 1e-6), c)
    c = np.where(x > 1, lu + (c - lu) * (1 - lu) / np.maximum(x - lu, 1e-6), c)
    return c


def _set_lum(c: np.ndarray, lu: np.ndarray) -> np.ndarray:
    return _clip_color(c + (lu - _lum(c)))


def _sat(c: np.ndarray) -> np.ndarray:
    return c.max(axis=-1, keepdims=True) - c.min(axis=-1, keepdims=True)


def _set_sat(c: np.ndarray, s: np.ndarray) -> np.ndarray:
    """W3C SetSat: il massimo va a ``s``, il minimo a 0, il medio in proporzione."""
    n = c.min(axis=-1, keepdims=True)
    span = c.max(axis=-1, keepdims=True) - n
    return np.where(span > 1e-6, (c - n) * s / np.maximum(span, 1e-6), 0.0)


def _blend_fn(mode: str, cb: np.ndarray, cs: np.ndarray) -> np.ndarray:
    if mode in ("normal", "dissolve"):
        return cs
    if mode == "linear_burn":
        return np.maximum(0.0, cb + cs - 1)
    if mode == "divide":
        return np.where(cs <= 0, np.where(cb > 0, 1.0, 0.0), np.minimum(1.0, cb / np.maximum(cs, 1e-6)))
    if mode == "vivid_light":
        return np.where(cs <= 0.5, _blend_fn("color_burn", cb, 2 * cs), _blend_fn("color_dodge", cb, 2 * cs - 1))
    if mode == "linear_light":
        return np.clip(cb + 2 * cs - 1, 0, 1)
    if mode == "pin_light":
        return np.where(cs <= 0.5, np.minimum(cb, 2 * cs), np.maximum(cb, 2 * cs - 1))
    if mode == "hard_mix":
        return np.where(cb + cs >= 1, 1.0, 0.0)
    if mode in ("darker_color", "lighter_color"):
        prendi = _lum(cs) < _lum(cb) if mode == "darker_color" else _lum(cs) > _lum(cb)
        return np.where(prendi, cs, cb)
    if mode == "hue":
        return _set_lum(_set_sat(cs, _sat(cb)), _lum(cb))
    if mode == "saturation":
        return _set_lum(_set_sat(cb, _sat(cs)), _lum(cb))
    if mode == "color":
        return _set_lum(cs, _lum(cb))
    if mode == "luminosity":
        return _set_lum(cb, _lum(cs))
    if mode == "multiply":
        return cb * cs
    if mode == "screen":
        return cb + cs - cb * cs
    if mode == "overlay":
        return _blend_fn("hard_light", cs, cb)
    if mode == "hard_light":
        return np.where(cs <= 0.5, cb * 2 * cs, _blend_fn("screen", cb, 2 * cs - 1))
    if mode == "soft_light":
        d = np.where(cb <= 0.25, ((16 * cb - 12) * cb + 4) * cb, np.sqrt(np.clip(cb, 0, 1)))
        return np.where(cs <= 0.5, cb - (1 - 2 * cs) * cb * (1 - cb), cb + (2 * cs - 1) * (d - cb))
    if mode == "darken":
        return np.minimum(cb, cs)
    if mode == "lighten":
        return np.maximum(cb, cs)
    if mode == "difference":
        return np.abs(cb - cs)
    if mode == "exclusion":
        return cb + cs - 2 * cb * cs
    if mode == "color_dodge":
        return np.where(cs >= 1, 1.0, np.minimum(1.0, cb / np.maximum(1 - cs, 1e-6)))
    if mode == "color_burn":
        return np.where(cs <= 0, 0.0, 1 - np.minimum(1.0, (1 - cb) / np.maximum(cs, 1e-6)))
    if mode == "add":
        return np.minimum(1.0, cb + cs)
    if mode == "subtract":
        return np.maximum(0.0, cb - cs)
    raise ValueError(f"unknown blend mode {mode!r}")


def _dissolvi(alpha: np.ndarray) -> np.ndarray:
    """Dissolve: ogni pixel e' tutto o niente, con probabilita' = alpha. Seme fisso: render puro."""
    soglia = np.random.default_rng(1234).random(alpha.shape[:2], dtype=np.float32)[..., None]
    return (soglia < alpha).astype(np.float32)


def _fondi_fascia(b: np.ndarray, t: np.ndarray, mode: str, opacity: float) -> None:
    ab = b[..., 3:4]
    as_ = t[..., 3:4] * opacity
    if mode == "dissolve":
        as_ = _dissolvi(as_)
    cb, cs = b[..., :3], np.clip(t[..., :3], 0, 1)
    if mode in ("normal", "dissolve"):
        mixed = cs
    else:
        mixed = (1 - ab) * cs + ab * np.clip(_blend_fn(mode, cb, cs), 0, 1)
    if ab.min() >= 1:
        # sotto e' tutto opaco (il caso di quasi ogni foto): niente divisione
        b[..., :3] = as_ * mixed + (1 - as_) * cb
        return
    ao = as_ + ab * (1 - as_)
    co = as_ * mixed + ab * (1 - as_) * cb
    b[..., :3] = np.where(ao > 1e-6, co / np.maximum(ao, 1e-6), 0)
    b[..., 3:4] = ao


def _fondi(out: np.ndarray, t: Tessera | None, mode: str = "normal", opacity: float = 1.0) -> None:
    """Fonde una tessera su ``out``, sul posto e solo nel suo riquadro."""
    if t is None:
        return
    if mode == "dissolve":
        # la grana e' una sola per tutta la tela: non deve seguire il livello
        arr = _allarga(t, None, out.shape[1], out.shape[0])[0]
        _fondi_fascia(out, arr, mode, opacity)
        return
    arr, x, y = t
    h, w = arr.shape[:2]
    zona = out[y:y + h, x:x + w]
    _a_fasce(lambda r: _fondi_fascia(zona[r], arr[r], mode, opacity), h, w)


def blend(bottom: np.ndarray, top: np.ndarray, mode: str = "normal", opacity: float = 1.0) -> np.ndarray:
    out = np.array(bottom, np.float32)
    _fondi(out, (top, 0, 0), mode, opacity)
    return out


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------


def _margine(tipo: str, params: dict, s: float) -> int | None:
    """Quanti pixel oltre la sagoma puo' toccare un effetto. None = dipende da tutta la tela."""
    sp = fx.spec(tipo)
    if sp.get("puntuale") or tipo == "auto_contrast":   # auto_contrast misura solo la parte opaca
        return 0
    if tipo not in ("blur", "sharpen", "drop_shadow", "outer_glow", "stroke"):
        return None
    p = {**{k: v.get("default") for k, v in sp["params"].items()}, **params}
    if tipo == "stroke":
        return math.ceil(p["width"] * s) + 2
    r = p["blur"] if tipo == "drop_shadow" else p["radius"]
    out = math.ceil(3 * max(0.3, r * s)) + 4
    if tipo == "drop_shadow":
        out += math.ceil(max(abs(p["dx"]), abs(p["dy"])) * s) + 1
    return out


def _applica_effetti(t: Tessera, layer: Layer, kind: str, s: float, W: int, H: int) -> Tessera:
    for e in layer.effects:
        if not e.enabled or fx.spec(e.type)["kind"] != kind:
            continue
        arr, x, y = _allarga(t, _margine(e.type, e.params, s), W, H)
        t = (_effetto(arr, e, s), x, y)
    return t


def _effetto(arr: np.ndarray, e, s: float) -> np.ndarray:
    """Un effetto su un array: a fasce se guarda un pixel per volta."""
    if not fx.spec(e.type).get("puntuale"):
        return fx.apply(arr, e.type, e.params, scale=s)
    out = np.empty_like(arr)

    def fascia(r: slice) -> None:
        out[r] = fx.apply(arr[r], e.type, e.params, scale=s)
    _a_fasce(fascia, *arr.shape[:2])
    return out


# cio' che non cambia i pixel della tessera: nomi, e quello che conta solo quando si fonde
_FUORI_IMPRONTA = ("id", "name", "visible", "locked", "opacity", "blend", "clip", "collapsed")


def _file_usati(layer: Layer, project: Project, base_dir: str | None) -> list:
    out = []
    for ly in project.walk([layer]):
        for aid in (ly.asset, ly.mask.asset if ly.mask else None):
            if not aid:
                continue
            try:
                a = project.asset(aid)
                out.append([*_chiave_file(resolve(a.path, base_dir)), a.width, a.height])
            except (KeyError, OSError):
                out.append(None)   # manca: l'errore lo da' chi prova a leggerlo
    return out


def impronta(layer: Layer, project: Project, base_dir: str | None = None, tutto: bool = True) -> str:
    """Impronta di un livello: uguale impronta, uguali pixel. ``tutto=False``: solo il suo contenuto."""
    d = to_dict(layer)
    if not tutto:
        d = {k: v for k, v in d.items() if k not in _FUORI_IMPRONTA}
    return json.dumps([d, _file_usati(layer, project, base_dir)], sort_keys=True)


def _contenuto(layer: Layer, project: Project, base_dir: str | None,
               k: float) -> tuple[Image.Image, tuple[float, float]]:
    """Contenuto alla scala giusta: spostare o ruotare un livello non lo rifa'."""
    chi = {"image": layer.crop, "text": [layer.text, to_dict(layer.style)], "shape": to_dict(layer.shape),
           "pixel": to_dict(layer.pixels)}[layer.type]
    if layer.type == "image":
        a = project.asset(layer.asset)
        try:
            chi = [chi, *_chiave_file(resolve(a.path, base_dir))]
        except OSError as exc:
            raise FileNotFoundError(f"image not found: {resolve(a.path, base_dir)}") from exc
    chiave = (layer.type, k, json.dumps(chi, sort_keys=True))
    out = _CONTENUTI.prendi(chiave)
    if out is None:
        if layer.type == "image":
            out = _image_content(layer, project, base_dir, k)
        else:
            out = {"text": _text_image, "shape": _shape_image, "pixel": _pixel_image}[layer.type](layer, k)
        _CONTENUTI.metti(chiave, out, out[0].width * out[0].height * 4)
    return out


def _tessera(layer: Layer, project: Project, base_dir: str | None, s: float,
             W: int, H: int, sotto: np.ndarray | None = None) -> Tessera | None:
    """Il livello da solo, maschera e stili inclusi, sul rettangolo che occupa (None = non si vede).

    ``sotto`` e' il composito sotto il livello: serve al timbro clone.
    """
    if any(has_clone(x) for x in project.walk([layer])):
        return _fai_tessera(layer, project, base_dir, s, W, H, sotto)   # dipende da cio' che ha sotto
    chiave = (W, H, s, impronta(layer, project, base_dir, tutto=False))
    t = _TESSERE.prendi(chiave)
    if t is None:
        t = _fai_tessera(layer, project, base_dir, s, W, H, sotto) or ()
        # () = livello vuoto, da non confondere con "non c'e' in cache"
        if t and t[0].base is not None:
            t = (t[0].copy(), t[1], t[2])    # un ritaglio terrebbe in vita l'array intero
        _TESSERE.metti(chiave, t, t[0].nbytes if t else 64)
    return t or None


def _fai_tessera(layer: Layer, project: Project, base_dir: str | None, s: float,
                 W: int, H: int, sotto: np.ndarray | None) -> Tessera | None:
    native = None
    px = None
    t: Tessera | None
    if layer.type in PLACED_TYPES:
        img, native = _contenuto(layer, project, base_dir, layer.scale * s)
        px = img.size
        img, x, y = _trasforma(img, layer, native, s)
        r = _taglia(x, y, x + img.width, y + img.height, W, H)
        t = None if r is None else (fx.to_np(img.crop((r[0] - x, r[1] - y, r[2] - x, r[3] - y))), r[0], r[1])
    elif layer.type == "fill":
        t = (fx.to_np(_fill_image(layer, W, H)), 0, 0)
    elif layer.type == "paint":
        t = _paint_tile(layer, W, H, s, sotto)
    elif layer.type == "group":
        # gruppo isolato: i figli su trasparente, poi il gruppo come un livello solo
        t = _stringi((_componi(layer.children, project, base_dir, s, np.zeros((H, W, 4), np.float32)), 0, 0))
        t = None if t is None else (_quant(t[0]), t[1], t[2])
    else:
        raise ValueError(f"cannot draw a {layer.type} layer on its own")
    if t is None:
        return None
    t = _applica_effetti(t, layer, "filter", s, W, H)
    m = _mask_array(layer, project, base_dir, s, W, H, native, px)
    if m is not None:
        arr, x, y = t
        arr = arr.copy()
        arr[..., 3] *= m[y:y + arr.shape[0], x:x + arr.shape[1]]
        t = (arr, x, y)
    return _stringi(_applica_effetti(t, layer, "style", s, W, H))


def layer_canvas(layer: Layer, project: Project, base_dir: str | None, s: float,
                 W: int, H: int, sotto: np.ndarray | None = None) -> np.ndarray:
    """Il livello da solo, posato su una tela trasparente del documento, maschera e stili inclusi."""
    out = np.zeros((H, W, 4), np.float32)
    t = _tessera(layer, project, base_dir, s, W, H, sotto)
    if t is not None:
        arr, x, y = t
        out[y:y + arr.shape[0], x:x + arr.shape[1]] = arr
    return out


def _sfondo(project: Project, W: int, H: int, transparent: bool) -> np.ndarray:
    if transparent:
        return np.zeros((H, W, 4), np.float32)
    c = np.array(fx.parse_color(project.background), np.float32) / 255
    return np.broadcast_to(c, (H, W, 4)).copy()


def _regola(out: np.ndarray, layer: Layer, project: Project, base_dir: str | None, s: float,
            W: int, H: int) -> None:
    """Un livello di regolazione su ``out``, sul posto: filtri, poi rimescolato con maschera e opacita'."""
    effetti = [e for e in layer.effects if e.enabled]
    m = _mask_array(layer, project, base_dir, s, W, H, None, None)
    # i filtri che guardano i vicini (o tutta la tela) vogliono l'immagine intera
    intera = None
    if not all(fx.spec(e.type).get("puntuale") for e in effetti):
        intera = out.copy()
        for e in effetti:
            intera = _effetto(intera, e, s)

    def fascia(r: slice) -> None:
        zona = out[r]
        if intera is not None:
            adj = intera[r]
        else:
            adj = zona
            for e in effetti:
                adj = fx.apply(adj, e.type, e.params, scale=s)
        k = layer.opacity * (m[r][..., None] if m is not None else 1.0)
        if layer.blend in ("normal", "dissolve"):
            zona[..., :3] = zona[..., :3] * (1 - k) + adj[..., :3] * k
            return
        top = np.empty_like(zona)
        top[..., :3] = adj[..., :3]
        top[..., 3:4] = k * zona[..., 3:4]
        _fondi_fascia(zona, top, layer.blend, 1.0)

    if layer.blend == "dissolve":
        top = out.copy() if intera is None else intera
        if intera is None:
            for e in effetti:
                top = _effetto(top, e, s)
        top[..., 3] = layer.opacity * (m if m is not None else 1.0) * out[..., 3]
        _fondi(out, (top, 0, 0), "dissolve")
        return
    _a_fasce(fascia, H, W)


def _passante(out: np.ndarray, layer: Layer, project: Project, base_dir: str | None, s: float,
              W: int, H: int) -> np.ndarray:
    """Gruppo pass-through: i figli lavorano su ``out``; maschera e opacita' dosano il risultato."""
    m = _mask_array(layer, project, base_dir, s, W, H, None, None)
    if m is None and layer.opacity >= 1:
        return _componi(layer.children, project, base_dir, s, out)
    dopo = _componi(layer.children, project, base_dir, s, out.copy())
    k = layer.opacity * (m[..., None] if m is not None else 1.0)
    return out * (1 - k) + dopo * k


def _componi(layers: list[Layer], project: Project, base_dir: str | None, s: float,
             out: np.ndarray) -> np.ndarray:
    """Compone una lista di livelli (dal basso) sopra ``out``, che puo' venire modificato: conta il risultato.

    Una maschera di ritaglio e' una serie: la base e i livelli ``clip`` subito
    sopra si compongono fra loro dentro l'alpha della base, e la serie si fonde
    poi con il modo e l'opacita' della base, come in Photoshop.
    """
    H, W = out.shape[:2]
    i = 0
    while i < len(layers):
        base = layers[i]
        j = i + 1
        while j < len(layers) and layers[j].clip:
            j += 1
        agganciati = [x for x in layers[i + 1:j] if x.visible]
        if not base.visible:
            # una base nascosta nasconde tutta la sua serie
            i = j
            continue
        if base.type == "adjustment":
            # a una regolazione non si aggancia niente: i clip sopra contano come livelli normali
            _regola(out, base, project, base_dir, s, W, H)
            if agganciati:
                out = _componi([_sciolto(x) for x in agganciati], project, base_dir, s, out)
            i = j
            continue
        if base.type == "group" and base.blend == "pass_through" and not agganciati:
            out = _passante(out, base, project, base_dir, s, W, H)
            i = j
            continue
        t = _tessera(base, project, base_dir, s, W, H, sotto=out)
        if agganciati and t is not None:
            t = _serie(t, agganciati, project, base_dir, s, W, H)
        _fondi(out, t, "normal" if base.blend == "pass_through" else base.blend, base.opacity)
        i = j
    return out


def _serie(t: Tessera, agganciati: list[Layer], project: Project, base_dir: str | None, s: float,
           W: int, H: int) -> Tessera:
    """La base di un ritaglio con i suoi livelli ``clip`` dentro: colori loro, alpha della base."""
    if any(x.type == "adjustment" or x.blend == "dissolve" or has_clone(x) for x in agganciati):
        t = _allarga(t, None, W, H)   # questi ragionano su tutta la tela
    base, x0, y0 = t
    serie = base.copy()
    serie[..., 3] = 1.0
    h, w = serie.shape[:2]
    for x in agganciati:
        if x.type == "adjustment":
            _regola(serie, x, project, base_dir, s, W, H)
            continue
        c = _tessera(x, project, base_dir, s, W, H, sotto=serie)
        if c is None:
            continue
        arr, cx, cy = c
        r = _taglia(cx - x0, cy - y0, cx - x0 + arr.shape[1], cy - y0 + arr.shape[0], w, h)
        if r is None:
            continue
        ox, oy = cx - x0, cy - y0
        _fondi(serie, (arr[r[1] - oy:r[3] - oy, r[0] - ox:r[2] - ox], r[0], r[1]),
               "normal" if x.blend == "pass_through" else x.blend, x.opacity)
    serie[..., 3] = base[..., 3]
    return serie, x0, y0


def _sciolto(layer: Layer) -> Layer:
    x = copy.copy(layer)
    x.clip = False
    return x


# ultima fila di livelli renderizzata per ogni misura: dice dove si sta lavorando
_ULTIME: "OrderedDict[tuple, list[str]]" = OrderedDict()
_ULTIME_LOCK = threading.Lock()


def _riparti(project: Project, base_dir: str | None, scale: float, layers: list[Layer],
             out: np.ndarray, transparent: bool) -> np.ndarray:
    """Come ``_componi``, ma chi modifica sempre lo stesso livello non ricalcola quelli sotto."""
    H, W = out.shape[:2]
    testa = (W, H, scale, transparent, project.background)
    fila = [impronta(ly, project, base_dir) for ly in layers]
    with _ULTIME_LOCK:
        prima = _ULTIME.pop(testa, None)
        _ULTIME[testa] = fila
        while len(_ULTIME) > 8:
            _ULTIME.popitem(last=False)

    def valido(n: int) -> bool:
        # non si taglia fra una base e i livelli agganciati a lei
        return n == len(layers) or not layers[n].clip

    # il punto piu' alto da cui si puo' ripartire
    da = 0
    for n in range(len(layers), 0, -1):
        if valido(n):
            pronto = _PREFISSI.prendi((testa, tuple(fila[:n])))
            if pronto is not None:
                out, da = pronto.copy(), n
                break
    # dove si sta lavorando: il primo livello diverso dall'ultima volta. Fin li' si tiene
    taglio = 0
    if prima is not None and prima != fila:
        taglio = next((k for k, (a, b) in enumerate(zip(prima, fila)) if a != b), min(len(prima), len(fila)))
        while taglio > 0 and not valido(taglio):
            taglio -= 1
    if taglio > da:
        out = _componi(layers[da:taglio], project, base_dir, scale, out)
        _PREFISSI.metti((testa, tuple(fila[:taglio])), out.copy(), out.nbytes)
        da = taglio
    return _componi(layers[da:], project, base_dir, scale, out)


def composite(project: Project, base_dir: str | None = None, scale: float = 1.0,
              upto: int | None = None, transparent: bool = False, skip: set[str] | None = None) -> np.ndarray:
    """Composito dei livelli in cima ``[0, upto)`` come array float. ``skip``: id da saltare."""
    W = max(1, int(round(project.width * scale)))
    H = max(1, int(round(project.height * scale)))
    out = _sfondo(project, W, H, transparent)
    layers = project.layers if upto is None else project.layers[:upto]
    if skip:
        return _componi(_senza(layers, skip), project, base_dir, scale, out)
    if upto is not None:
        return _componi(layers, project, base_dir, scale, out)
    return _riparti(project, base_dir, scale, layers, out, transparent)


def _senza(layers: list[Layer], skip: set[str]) -> list[Layer]:
    """La lista senza i livelli ``skip``, anche dentro i gruppi. I clip di una base saltata cadono con lei."""
    out: list[Layer] = []
    caduta = False
    for ly in layers:
        if ly.clip and caduta:
            continue
        caduta = ly.id in skip
        if caduta:
            continue
        if ly.children and any(x.id in skip for x in _discendenti(ly)):
            ly = copy.copy(ly)
            ly.children = _senza(ly.children, skip)
        out.append(ly)
    return out


def _discendenti(ly: Layer):
    for c in ly.children:
        yield c
        yield from _discendenti(c)


def composite_below(project: Project, layer_id: str, base_dir: str | None = None, scale: float = 1.0,
                    transparent: bool = False) -> np.ndarray:
    """Cio' che vede un livello sotto di se', anche dentro un gruppo.

    Dentro un gruppo isolato si parte da trasparente; in uno pass-through da
    quello che c'e' sotto il gruppo.
    """
    W = max(1, int(round(project.width * scale)))
    H = max(1, int(round(project.height * scale)))
    out = _sfondo(project, W, H, transparent)
    catena = []
    cur: Layer | None = project.layer(layer_id)
    while cur is not None:
        catena.append(cur)
        cur = project.parent(cur.id)
    lista = project.layers
    for nodo in reversed(catena):
        i = next(k for k, ly in enumerate(lista) if ly is nodo)
        out = _componi(lista[:i], project, base_dir, scale, out)
        if nodo is not catena[0]:
            if nodo.blend != "pass_through":
                out = np.zeros_like(out)
            lista = nodo.children
    return out


def a_pil(arr: np.ndarray) -> Image.Image:
    out = np.empty(arr.shape, np.uint8)

    def fascia(r: slice) -> None:
        out[r] = np.clip(arr[r], 0, 1) * 255.0 + 0.5
    _a_fasce(fascia, *arr.shape[:2])
    return Image.fromarray(out, "RGBA")


def render(project: Project, base_dir: str | None = None, scale: float = 1.0,
           transparent: bool = False, upto: int | None = None) -> Image.Image:
    return a_pil(composite(project, base_dir, scale, upto=upto, transparent=transparent))


def render_width(project: Project, width: int, base_dir: str | None = None, **kw) -> Image.Image:
    """Anteprima larga ``width`` pixel (mai piu' grande dell'originale)."""
    s = min(1.0, width / max(project.width, 1))
    return render(project, base_dir, scale=s, **kw)


def layer_image(project: Project, layer_id: str, base_dir: str | None = None,
                scale: float = 1.0) -> Image.Image:
    """Un livello da solo su trasparente (regolazioni: l'effetto su cio' che sta sotto)."""
    layer = project.layer(layer_id)
    W = max(1, int(round(project.width * scale)))
    H = max(1, int(round(project.height * scale)))
    if layer.type == "adjustment":
        sotto = composite_below(project, layer.id, base_dir, scale)
        _regola(sotto, layer, project, base_dir, scale, W, H)
        return a_pil(sotto)
    sotto = composite_below(project, layer.id, base_dir, scale) if has_clone(layer) else None
    return a_pil(layer_canvas(layer, project, base_dir, scale, W, H, sotto=sotto))


def insieme(project: Project, ids: list[str], base_dir: str | None = None,
            scale: float = 1.0) -> tuple[Image.Image, Riquadro] | None:
    """Alcuni livelli da soli, uno sopra l'altro, ritagliati: cio' che la UI trascina con il mouse.

    Restituisce l'immagine e il suo riquadro sulla tela scalata; None se non si vede niente.
    """
    W = max(1, int(round(project.width * scale)))
    H = max(1, int(round(project.height * scale)))
    out = np.zeros((H, W, 4), np.float32)
    voluti = {project.layer(i).id for i in ids}
    dentro = {c.id for ly in project.walk() if ly.id in voluti for c in _discendenti(ly)}
    for ly in project.walk():
        if ly.id not in voluti or ly.id in dentro or ly.type == "adjustment":
            continue
        clone = any(has_clone(x) for x in project.walk([ly]))
        sotto = composite_below(project, ly.id, base_dir, scale) if clone else None
        _fondi(out, _tessera(ly, project, base_dir, scale, W, H, sotto), "normal", ly.opacity)
    t = _stringi((out, 0, 0))
    if t is None:
        return None
    arr, x, y = t
    return a_pil(arr), (x, y, arr.shape[1], arr.shape[0])


# --------------------------------------------------------------------------
# esportazione
# --------------------------------------------------------------------------

FORMATI = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".tif": "TIFF",
           ".tiff": "TIFF", ".bmp": "BMP", ".gif": "GIF"}
if ".avif" in IMAGE_EXTS:
    FORMATI[".avif"] = "AVIF"


def save_image(img: Image.Image, path: str | Path, quality: int = 92, background: str = "#ffffff",
               dpi: int | None = None) -> Path:
    p = Path(path)
    fmt = FORMATI.get(p.suffix.lower())
    if fmt is None:
        raise ValueError(f"unsupported format {p.suffix!r}; use {', '.join(FORMATI)}")
    p.parent.mkdir(parents=True, exist_ok=True)
    out = img
    if fmt in ("JPEG", "BMP"):
        # niente alpha: si appoggia su uno sfondo pieno
        bg = Image.new("RGBA", img.size, fx.parse_color(background) if background != "transparent"
                       else (255, 255, 255, 255))
        out = Image.alpha_composite(bg, img.convert("RGBA")).convert("RGB")
    kw: dict = {}
    if fmt in ("JPEG", "WEBP", "AVIF"):
        kw["quality"] = int(quality)
    if fmt == "JPEG":
        kw["optimize"] = True
    if dpi and fmt in ("JPEG", "PNG", "TIFF"):
        kw["dpi"] = (dpi, dpi)
    tmp = p.with_name(f"~{p.stem}.tmp{p.suffix}")
    out.save(tmp, fmt, **kw)
    os.replace(tmp, p)
    return p
