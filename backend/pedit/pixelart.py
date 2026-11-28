"""Pixel art: la griglia di celle di un livello ``pixel``.

Il contenuto e' testo: una stringa per riga, un carattere per cella, e una
tavolozza carattere -> colore. Un agente lo scrive e lo rilegge come ASCII art
senza dover leggere coordinate dai pixel, e il documento resta JSON leggibile.
``.`` (e lo spazio, in ingresso) e' una cella vuota.

Qui ci sono solo funzioni sulla griglia: le modifiche al documento passano da
``Store``, che chiama queste.
"""

from __future__ import annotations

from collections import deque

import numpy as np
from PIL import Image

from . import effects as fx
from .model import Pixels

VUOTO = "."
# caratteri per i colori nuovi, nell'ordine: lettere, cifre, simboli. Niente
# virgolette ne' barre rovesce: dentro un JSON si leggono male
CARATTERI = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#@$%&*+=-~^!?/|<>()[]{}:;,_"
MAX_LATO = 512
ANCORE = {"top_left": (0, 0), "top": (0.5, 0), "top_right": (1, 0), "left": (0, 0.5), "center": (0.5, 0.5),
          "right": (1, 0.5), "bottom_left": (0, 1), "bottom": (0.5, 1), "bottom_right": (1, 1)}


class PixelError(ValueError):
    pass


# --------------------------------------------------------------------------
# colori e tavolozza
# --------------------------------------------------------------------------


def colore(c: str) -> str | None:
    """Un colore in forma unica: ``#rrggbb`` (o ``#rrggbbaa`` se non opaco); None = trasparente."""
    try:
        r, g, b, a = fx.parse_color(c)
    except fx.EffectError as exc:
        raise PixelError(str(exc)) from exc
    if a == 0:
        return None
    return f"#{r:02x}{g:02x}{b:02x}" + (f"{a:02x}" if a < 255 else "")


def _vuoto(c: object) -> bool:
    return c is None or (isinstance(c, str) and c.strip().lower() in ("", ".", "transparent", "none", "erase"))


def tavolozza(palette: dict | None) -> dict[str, str]:
    """Controlla e normalizza una tavolozza ``{carattere: colore}``."""
    out: dict[str, str] = {}
    for k, v in (palette or {}).items():
        if not isinstance(k, str) or len(k) != 1 or k in (VUOTO, " "):
            raise PixelError(f"palette keys are single characters other than '.' and space, got {k!r}")
        c = colore(v)
        if c is None:
            raise PixelError(f"palette {k!r}: a transparent color is the empty cell '.', not a palette entry")
        out[k] = c
    return out


def chiave(px: Pixels, c: str | None) -> str:
    """Il carattere della tavolozza per ``c`` (carattere gia' in tavolozza o colore).

    Un colore nuovo prende il primo carattere libero: la tavolozza cresce da sola.
    """
    if _vuoto(c):
        return VUOTO
    if len(c) == 1:
        if c in px.palette:
            return c
        raise PixelError(f"{c!r} is not in the palette ({''.join(px.palette) or 'empty'}): pass a color like #ff0000")
    norm = colore(c)
    if norm is None:
        return VUOTO
    for k, v in px.palette.items():
        if colore(v) == norm:
            return k
    libero = next((ch for ch in CARATTERI if ch not in px.palette), None)
    if libero is None:
        raise PixelError(f"the palette is full ({len(px.palette)} colors): reuse a color or set_pixels palette")
    px.palette[libero] = norm
    return libero


# --------------------------------------------------------------------------
# griglia
# --------------------------------------------------------------------------


def griglia(px: Pixels) -> list[list[str]]:
    """Le righe come matrice ``[y][x]``, sempre ``height`` x ``width``."""
    out = []
    for y in range(px.height):
        r = px.rows[y] if y < len(px.rows) else ""
        r = r.replace(" ", VUOTO)[:px.width].ljust(px.width, VUOTO)
        out.append(list(r))
    return out


def scrivi(px: Pixels, g: list[list[str]]) -> None:
    """Rimette la matrice nelle righe; le righe vuote in fondo restano corte."""
    px.rows = ["".join(r) for r in g]


def lati(width: int, height: int) -> tuple[int, int]:
    w, h = int(width), int(height)
    if not (1 <= w <= MAX_LATO and 1 <= h <= MAX_LATO):
        raise PixelError(f"a pixel grid is 1..{MAX_LATO} cells per side, got {w}x{h}")
    return w, h


def blocco(rows: list[str] | str) -> list[str]:
    """Righe in ingresso: lista di stringhe o un testo con a capo."""
    if isinstance(rows, str):
        rows = rows.split("\n")
    if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
        raise PixelError("rows must be a list of strings, one character per cell")
    return [r.replace(" ", VUOTO) for r in rows]


def traduci(px: Pixels, rows: list[str], palette: dict | None) -> list[str]:
    """Righe scritte con una tavolozza propria -> righe nei caratteri del livello."""
    pal = tavolozza(palette)
    mappa: dict[str, str] = {}
    for k, v in pal.items():
        gia = next((c for c, x in px.palette.items() if colore(x) == v), None)
        if gia is not None:
            mappa[k] = gia
        elif k not in px.palette:
            # il carattere scelto da chi disegna resta suo: rileggendo ritrova la sua ASCII art
            px.palette[k] = v
            mappa[k] = k
        else:
            mappa[k] = chiave(px, v)
    ignoti = sorted({ch for r in rows for ch in r if ch != VUOTO and ch not in mappa and ch not in px.palette})
    if ignoti:
        raise PixelError(f"characters {''.join(ignoti)!r} are not in the palette: add them to palette={{char: color}}")
    return ["".join(mappa.get(ch, ch) for ch in r) for r in rows]


def incolla(px: Pixels, rows: list[str], x: int = 0, y: int = 0, over: bool = False) -> tuple[int, int]:
    """Copia un blocco di righe (gia' tradotte) con l'angolo in cella (x, y).

    ``over``: le celle vuote del blocco lasciano com'e' cio' che c'e' sotto.
    Restituisce (celle cambiate, celle fuori dalla griglia).
    """
    g = griglia(px)
    cambiate = fuori = 0
    for j, r in enumerate(rows):
        for i, ch in enumerate(r):
            if over and ch == VUOTO:
                continue
            cx, cy = x + i, y + j
            if not (0 <= cx < px.width and 0 <= cy < px.height):
                fuori += 1
                continue
            if g[cy][cx] != ch:
                g[cy][cx] = ch
                cambiate += 1
    scrivi(px, g)
    return cambiate, fuori


def _cella(p: object) -> tuple[int, int]:
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise PixelError("cells are [x, y] (column, row; 0, 0 = top left)")
    return int(round(float(p[0]))), int(round(float(p[1])))


def _box(b: object) -> tuple[int, int, int, int]:
    if not isinstance(b, (list, tuple)) or len(b) != 4:
        raise PixelError("a box is [x, y, w, h] in cells")
    x, y, w, h = (int(round(float(v))) for v in b)
    if w <= 0 or h <= 0:
        raise PixelError("box w and h must be positive")
    return x, y, w, h


def celle_linea(points: list) -> list[tuple[int, int]]:
    """Polilinea di celle (Bresenham), senza buchi fra un punto e l'altro."""
    pts = [_cella(p) for p in points]
    if not pts:
        raise PixelError("line needs at least one [x, y]")
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
        err = dx + dy
        x, y = x0, y0
        while (x, y) != (x1, y1):
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x += sx
            if e2 <= dx:
                err += dx
                y += sy
            out.append((x, y))
    return out


def celle_rett(box: list, filled: bool = True) -> list[tuple[int, int]]:
    x, y, w, h = _box(box)
    return [(i, j) for j in range(y, y + h) for i in range(x, x + w)
            if filled or i in (x, x + w - 1) or j in (y, y + h - 1)]


def celle_ellisse(box: list, filled: bool = True) -> list[tuple[int, int]]:
    """Ellisse inscritta nel riquadro; il contorno e' spesso una cella, senza buchi."""
    x, y, w, h = _box(box)
    cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2

    def dentro(i: int, j: int) -> bool:
        return ((i + 0.5 - cx) / rx) ** 2 + ((j + 0.5 - cy) / ry) ** 2 <= 1.0 + 1e-9

    tutte = [(i, j) for j in range(y, y + h) for i in range(x, x + w) if dentro(i, j)]
    if filled:
        return tutte
    return [(i, j) for i, j in tutte
            if not all(dentro(a, b) for a, b in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)))]


def celle_riempi(px: Pixels, at: list) -> list[tuple[int, int]]:
    """Secchiello: le celle uguali a quella di partenza e collegate (4 vicini)."""
    x0, y0 = _cella(at)
    if not (0 <= x0 < px.width and 0 <= y0 < px.height):
        raise PixelError(f"flood start {x0},{y0} is outside the {px.width}x{px.height} grid")
    g = griglia(px)
    k = g[y0][x0]
    visti = {(x0, y0)}
    coda = deque([(x0, y0)])
    while coda:
        x, y = coda.popleft()
        for a, b in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= a < px.width and 0 <= b < px.height and (a, b) not in visti and g[b][a] == k:
                visti.add((a, b))
                coda.append((a, b))
    return sorted(visti, key=lambda c: (c[1], c[0]))


def metti(px: Pixels, celle: list[tuple[int, int]], k: str) -> tuple[int, int]:
    """Le celle diventano ``k``. Restituisce (cambiate, fuori dalla griglia)."""
    g = griglia(px)
    cambiate = fuori = 0
    for x, y in celle:
        if not (0 <= x < px.width and 0 <= y < px.height):
            fuori += 1
            continue
        if g[y][x] != k:
            g[y][x] = k
            cambiate += 1
    scrivi(px, g)
    return cambiate, fuori


def sostituisci(px: Pixels, da: str, a: str) -> int:
    g = griglia(px)
    n = 0
    for r in g:
        for i, ch in enumerate(r):
            if ch == da and ch != a:
                r[i] = a
                n += 1
    scrivi(px, g)
    return n


def ridimensiona(px: Pixels, width: int, height: int, anchor: str = "top_left") -> None:
    """Cambia le celle della griglia senza scalare il disegno (come resize_canvas)."""
    if anchor not in ANCORE:
        raise PixelError(f"anchor: {', '.join(ANCORE)}")
    w, h = lati(width, height)
    fx_, fy_ = ANCORE[anchor]
    dx, dy = int(round((w - px.width) * fx_)), int(round((h - px.height) * fy_))
    vecchia = griglia(px)
    g = [[VUOTO] * w for _ in range(h)]
    for y, r in enumerate(vecchia):
        for x, ch in enumerate(r):
            if 0 <= x + dx < w and 0 <= y + dy < h:
                g[y + dy][x + dx] = ch
    px.width, px.height = w, h
    scrivi(px, g)


def leggi(px: Pixels, box: list | None = None) -> list[str]:
    g = griglia(px)
    if box is None:
        return ["".join(r) for r in g]
    x, y, w, h = _box(box)
    return ["".join(g[j][i] if 0 <= i < px.width and 0 <= j < px.height else VUOTO for i in range(x, x + w))
            for j in range(y, y + h)]


def piene(px: Pixels) -> int:
    return sum(1 for r in griglia(px) for ch in r if ch != VUOTO)


def usati(px: Pixels) -> dict[str, int]:
    """Quante celle per carattere: per capire quali colori ci sono davvero."""
    n: dict[str, int] = {}
    for r in griglia(px):
        for ch in r:
            if ch != VUOTO:
                n[ch] = n.get(ch, 0) + 1
    return n


# --------------------------------------------------------------------------
# pixel
# --------------------------------------------------------------------------


def to_rgba(px: Pixels) -> np.ndarray:
    """Una cella = un pixel, ``height`` x ``width`` x 4 in uint8."""
    lut = {k: fx.parse_color(v) for k, v in px.palette.items()}
    arr = np.zeros((px.height, px.width, 4), np.uint8)
    for y, r in enumerate(griglia(px)):
        for x, ch in enumerate(r):
            c = lut.get(ch)
            if c is not None:
                arr[y, x] = c
    return arr


def da_immagine(img: Image.Image, width: int, height: int, colors: int = 16) -> tuple[dict[str, str], list[str]]:
    """Un'immagine ridotta a ``width`` x ``height`` celle e ``colors`` colori (niente retinatura)."""
    w, h = lati(width, height)
    colors = max(2, min(int(colors), len(CARATTERI)))
    small = np.asarray(img.convert("RGBA").resize((w, h), Image.Resampling.BOX))
    pieno = small[..., 3] >= 128
    rgb = Image.fromarray(np.ascontiguousarray(small[..., :3]), "RGB")
    q = rgb.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    idx = np.asarray(q)
    pal = q.getpalette() or []
    usati_ = sorted({int(i) for i in idx[pieno].ravel()})
    car = {i: CARATTERI[n] for n, i in enumerate(usati_)}
    palette = {car[i]: "#{:02x}{:02x}{:02x}".format(*pal[3 * i:3 * i + 3]) for i in usati_}
    rows = ["".join(car[int(idx[y, x])] if pieno[y, x] else VUOTO for x in range(w)) for y in range(h)]
    return palette, rows
