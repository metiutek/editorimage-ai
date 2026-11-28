"""Il web per l'editor: cercare cose, leggere pagine, prendere immagini.

Ricerca di immagini:

- ``openverse``: api.openverse.org, centinaia di milioni di immagini con
  licenza libera (Creative Commons, pubblico dominio), con autore e licenza;
- ``wikimedia``: Wikimedia Commons, utile per luoghi, persone note, oggetti;
- ``brave``: Brave Search, immagini da tutto il web. Vuole la chiave
  dell'utente (servizio ``brave`` in ``cloud``) e la licenza non e' nota.

``auto`` interroga insieme quelle pronte e alterna i risultati; se una non
risponde entro ``ATTESA_S`` restano quelli delle altre. Ogni risultato porta
licenza, autore e pagina d'origine quando si sanno.

Ricerca di testo (``search_web``): Brave Search con la chiave, altrimenti
Wikipedia (riassunto e immagine principale di ogni voce, senza chiave).
Niente pagine di risultati "lette" di nascosto: solo API pubbliche.

``read_page`` legge una pagina qualunque: titolo, descrizione, testo e le
immagini che contiene, con indirizzi assoluti pronti per ``download``.

``download`` scarica un'immagine da un indirizzo http(s): niente indirizzi
locali o di rete privata (il server della UI non deve diventare un ponte verso
la rete di casa), nemmeno passando da un rinvio, tetto alla dimensione, e il
file deve essere un'immagine che Pillow sa aprire.

Come in ``cloud``, tutto l'HTTP passa da ``_http``: i test la sostituiscono.
"""

from __future__ import annotations

import io
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from itertools import zip_longest

import certifi
from PIL import Image, ImageDraw, ImageOps

from . import __version__, cloud
from .model import IMAGE_EXTS

FONTI = ("auto", "openverse", "wikimedia", "brave")
FONTI_TESTO = ("auto", "wikipedia", "brave")
MAX_BYTES = 40 * 1024 * 1024
MAX_PAGINA = 5 * 1024 * 1024
MAX_PIXEL = 100_000_000
ATTESA_S = 12.0
UA = f"pedit/{__version__} (image editor; https://github.com/metiutek/editorimage-ai)"
BRAVE = "https://api.search.brave.com/res/v1"


class WebError(RuntimeError):
    pass


class _Rinvio(urllib.request.HTTPRedirectHandler):
    """Un rinvio non deve portare dove ``download`` non andrebbe."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _controlla_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _contesto_ssl() -> ssl.SSLContext:
    """Certificati del sistema piu' quelli di certifi: su Windows un certificato
    scaduto nell'archivio di sistema basta a far fallire siti come Wikimedia."""
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(certifi.where())
    return ctx


_opener = urllib.request.build_opener(_Rinvio, urllib.request.HTTPSHandler(context=_contesto_ssl()))


def _http(url: str, timeout: float = 30.0, limite: int = MAX_BYTES,
          headers: dict | None = None) -> tuple[int, dict, bytes]:
    """L'unica uscita verso la rete. Legge al massimo ``limite`` byte (+1 per accorgersi del troppo)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", **(headers or {})})
    try:
        with _opener.open(req, timeout=timeout) as r:
            corpo = r.read(limite + 1)
            # alcuni siti comprimono anche senza che lo si chieda
            if (r.headers.get("Content-Encoding") or "").lower() in ("gzip", "x-gzip", "deflate"):
                try:
                    corpo = zlib.decompressobj(zlib.MAX_WBITS | 32).decompress(corpo, limite + 1)
                except zlib.error as exc:
                    raise WebError(f"{urllib.parse.urlsplit(url).netloc} sent a broken compressed body") from exc
            return r.status, dict(r.headers), corpo
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), b""
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise WebError(f"cannot reach {urllib.parse.urlsplit(url).netloc}: {exc}") from exc


def _controlla_url(url: str) -> None:
    """Solo http(s) verso indirizzi pubblici."""
    if not isinstance(url, str) or not url:
        raise WebError("url is empty")
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise WebError(f"only http(s) URLs are allowed, got {url[:80]!r}")
    try:
        indirizzi = {str(ipaddress.ip_address(p.hostname))}
    except ValueError:
        try:
            indirizzi = {i[4][0] for i in socket.getaddrinfo(p.hostname, None)}
        except OSError as exc:
            raise WebError(f"cannot resolve {p.hostname}: {exc}") from exc
    for a in indirizzi:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not ip.is_global:
            raise WebError(f"{p.hostname} is a local or private address: not allowed")


def _json(url: str, headers: dict | None = None) -> dict:
    host = urllib.parse.urlsplit(url).netloc
    stato, _, corpo = _http(url, timeout=ATTESA_S, limite=MAX_PAGINA, headers=headers)
    if stato in (401, 403, 422) and host == urllib.parse.urlsplit(BRAVE).netloc:
        raise WebError(f"Brave Search refused the key ({stato}): check it in AI models")
    if stato == 429:
        raise WebError(f"{host}: rate limit reached, retry later")
    if stato != 200:
        raise WebError(f"{host} answered {stato}")
    try:
        return json.loads(corpo)
    except ValueError as exc:
        raise WebError(f"{host} did not return JSON") from exc


def _testo(html: str | None, n: int = 120) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()[:n]


def _dominio(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.removeprefix("www.")


# --------------------------------------------------------------------------
# Brave: la chiave e' quella del servizio "brave" nelle impostazioni dei modelli
# --------------------------------------------------------------------------


def _chiave_brave() -> str:
    cfg = cloud.carica()
    return cloud._chiave(cloud.provider("brave"), cfg)


def brave_pronto() -> bool:
    return bool(_chiave_brave())


def _brave(percorso: str, parametri: dict) -> dict:
    chiave = _chiave_brave()
    if not chiave:
        raise WebError("Brave Search needs an API key: paste it in AI models (service Brave Search)")
    return _json(f"{BRAVE}/{percorso}?{urllib.parse.urlencode(parametri)}",
                 headers={"Accept": "application/json", "X-Subscription-Token": chiave})


# --------------------------------------------------------------------------
# immagini
# --------------------------------------------------------------------------


def _openverse(query: str, n: int) -> list[dict]:
    q = urllib.parse.urlencode({"q": query, "page_size": n, "mature": "false"})
    out = []
    for r in _json(f"https://api.openverse.org/v1/images/?{q}").get("results") or []:
        if not r.get("url"):
            continue
        lic = (r.get("license") or "").upper()
        if r.get("license_version"):
            lic += f" {r['license_version']}"
        out.append({"url": r["url"], "thumb": r.get("thumbnail") or r["url"],
                    "width": r.get("width") or 0, "height": r.get("height") or 0,
                    "title": (r.get("title") or "")[:120], "creator": (r.get("creator") or "")[:80],
                    "license": lic.strip(), "page": r.get("foreign_landing_url") or "", "source": "openverse"})
    return out


def _wikimedia(query: str, n: int) -> list[dict]:
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"filetype:bitmap {query}", "gsrlimit": n,
        "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 330})
    pagine = (_json(f"https://commons.wikimedia.org/w/api.php?{q}").get("query") or {}).get("pages") or {}
    out = []
    for pg in sorted(pagine.values(), key=lambda p: p.get("index", 0)):
        ii = (pg.get("imageinfo") or [{}])[0]
        if not ii.get("url"):
            continue
        meta = ii.get("extmetadata") or {}
        out.append({"url": ii["url"], "thumb": ii.get("thumburl") or ii["url"],
                    "width": ii.get("width") or 0, "height": ii.get("height") or 0,
                    "title": re.sub(r"^File:|\.\w+$", "", pg.get("title") or "")[:120],
                    "creator": _testo((meta.get("Artist") or {}).get("value")),
                    "license": _testo((meta.get("LicenseShortName") or {}).get("value")),
                    "page": ii.get("descriptionurl") or "", "source": "wikimedia"})
    return out


def _brave_immagini(query: str, n: int) -> list[dict]:
    out = []
    for r in _brave("images/search", {"q": query, "count": n, "safesearch": "strict"}).get("results") or []:
        prop = r.get("properties") or {}
        url = prop.get("url")
        if not url:
            continue
        pagina = r.get("url") or ""
        out.append({"url": url, "thumb": (r.get("thumbnail") or {}).get("src") or url,
                    "width": prop.get("width") or 0, "height": prop.get("height") or 0,
                    "title": (r.get("title") or "")[:120], "creator": _dominio(pagina or url),
                    "license": "unknown: check the page", "page": pagina, "source": "brave"})
    return out


_CERCA_IMMAGINI = {"openverse": _openverse, "wikimedia": _wikimedia, "brave": _brave_immagini}


def search(query: str, count: int = 12, source: str = "auto") -> list[dict]:
    """Cerca immagini. Ritorna dizionari con url, thumb, width, height, title, creator, license, page."""
    query = (query or "").strip()
    if not query:
        raise WebError("query is empty")
    if source not in FONTI:
        raise WebError(f"source must be one of {', '.join(FONTI)}")
    n = max(1, min(int(count), 30))
    if source != "auto":
        return _CERCA_IMMAGINI[source](query, n)
    fonti = [_openverse, _wikimedia] + ([_brave_immagini] if brave_pronto() else [])
    with ThreadPoolExecutor(max_workers=len(fonti)) as ex:
        attese = [ex.submit(f, query, n) for f in fonti]
    liste, errori = [], []
    for a in attese:
        try:
            liste.append(a.result())
        except WebError as exc:
            errori.append(str(exc))
    if not liste:
        raise WebError("; ".join(errori))
    # alternate le fonti: ognuna mette in cima i suoi risultati migliori
    misti = [r for gruppo in zip_longest(*liste) for r in gruppo if r is not None]
    return misti[:n]


# --------------------------------------------------------------------------
# testo
# --------------------------------------------------------------------------


def _wikipedia(query: str, n: int, lang: str) -> list[dict]:
    if not re.fullmatch(r"[a-z]{2,3}(-[a-z]+)?", lang or ""):
        raise WebError("lang must be a Wikipedia language code like en, it, de")
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": n,
        "prop": "extracts|pageimages|info", "exintro": 1, "explaintext": 1, "exsentences": 3,
        "exlimit": n, "piprop": "original", "pilimit": n, "inprop": "url", "redirects": 1})
    pagine = (_json(f"https://{lang}.wikipedia.org/w/api.php?{q}").get("query") or {}).get("pages") or {}
    out = []
    for pg in sorted(pagine.values(), key=lambda p: p.get("index", 0)):
        r = {"title": pg.get("title") or "", "url": pg.get("fullurl") or "",
             "snippet": _testo(pg.get("extract"), 500), "source": "wikipedia"}
        if (pg.get("original") or {}).get("source"):
            r["image"] = pg["original"]["source"]
        out.append(r)
    return out


def _brave_testo(query: str, n: int, lang: str) -> list[dict]:
    j = _brave("web/search", {"q": query, "count": n, "search_lang": lang or "en", "safesearch": "moderate"})
    out = []
    for r in ((j.get("web") or {}).get("results") or [])[:n]:
        v = {"title": _testo(r.get("title")), "url": r.get("url") or "",
             "snippet": _testo(r.get("description"), 500), "source": "brave"}
        if (r.get("thumbnail") or {}).get("original"):
            v["image"] = r["thumbnail"]["original"]
        out.append(v)
    return out


def search_web(query: str, count: int = 8, source: str = "auto", lang: str = "en") -> list[dict]:
    """Ricerca di testo: title, url, snippet (e image quando la pagina ne ha una principale)."""
    query = (query or "").strip()
    if not query:
        raise WebError("query is empty")
    if source not in FONTI_TESTO:
        raise WebError(f"source must be one of {', '.join(FONTI_TESTO)}")
    n = max(1, min(int(count), 20))
    if source == "auto":
        source = "brave" if brave_pronto() else "wikipedia"
    return (_brave_testo if source == "brave" else _wikipedia)(query, n, lang)


# --------------------------------------------------------------------------
# pagine
# --------------------------------------------------------------------------


class _Pagina(HTMLParser):
    """Titolo, descrizione, testo leggibile e immagini di una pagina HTML."""

    SALTA = {"script", "style", "noscript", "svg", "template", "nav", "footer", "form", "iframe", "header", "aside"}
    BLOCCHI = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "figcaption"}
    CONTENUTO = {"main", "article"}

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.titolo, self.descrizione = base, "", ""
        self.pezzi: list[str] = []
        self.pezzi_main: list[str] = []  # il testo dentro <main>/<article>, se la pagina li usa
        self._main = 0
        self.immagini: list[dict] = []
        self._visti: set[str] = set()
        self._salta = 0
        self._in_titolo = False

    def _immagine(self, src: str | None, alt: str = "", principale: bool = False, w: str | None = None,
                  h: str | None = None) -> None:
        if not src or src.startswith("data:"):
            return
        url = urllib.parse.urljoin(self.base, src.strip())
        if not url.startswith(("http://", "https://")) or url in self._visti:
            return
        if re.search(r"\.svg(\?|$)", url, re.I):
            return
        try:  # pixel di tracciamento e icone
            if (w and int(w) < 48) or (h and int(h) < 48):
                return
        except ValueError:
            pass
        self._visti.add(url)
        voce = {"url": url, "alt": _testo(alt, 100)}
        if principale:
            self.immagini.insert(0, voce)
        else:
            self.immagini.append(voce)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SALTA:
            self._salta += 1
        elif tag == "title":
            self._in_titolo = True
        elif tag == "meta":
            chiave = (a.get("property") or a.get("name") or "").lower()
            if chiave in ("og:image", "twitter:image", "og:image:url"):
                self._immagine(a.get("content"), "main image", principale=True)
            elif chiave in ("description", "og:description") and not self.descrizione:
                self.descrizione = _testo(a.get("content"), 300)
        elif tag == "img":
            src = a.get("src") or a.get("data-src") or a.get("data-original")
            if a.get("srcset") or a.get("data-srcset"):
                # la variante piu' grande del srcset
                varianti = [v.strip().split() for v in (a.get("srcset") or a.get("data-srcset")).split(",")]
                def misura(v):
                    try:
                        return float(v[1].rstrip("wx")) if len(v) > 1 else 1.0
                    except ValueError:
                        return 0.0
                migliore = max((v for v in varianti if v), key=misura, default=None)
                src = migliore[0] if migliore else src
            self._immagine(src, a.get("alt") or "", w=a.get("width"), h=a.get("height"))
        elif tag in self.CONTENUTO:
            self._main += 1
            self._scrivi("\n")
        elif tag in self.BLOCCHI:
            self._scrivi("\n")

    def handle_endtag(self, tag):
        if tag in self.SALTA and self._salta:
            self._salta -= 1
        elif tag == "title":
            self._in_titolo = False
        elif tag in self.CONTENUTO and self._main:
            self._scrivi("\n")
            self._main -= 1
        elif tag in self.BLOCCHI:
            self._scrivi("\n")

    def _scrivi(self, t: str) -> None:
        self.pezzi.append(t)
        if self._main:
            self.pezzi_main.append(t)

    def handle_data(self, data):
        if self._in_titolo:
            self.titolo += data
        elif not self._salta:
            self._scrivi(data)

    @staticmethod
    def _righe(pezzi: list[str]) -> str:
        righe = (re.sub(r"[ \t\r\f\v]+", " ", r).strip() for r in "".join(pezzi).split("\n"))
        return "\n".join(r for r in righe if r)

    def testo(self) -> str:
        """Il contenuto principale se la pagina lo dichiara (e non e' quasi vuoto), altrimenti tutto."""
        principale = self._righe(self.pezzi_main)
        return principale if len(principale) >= 200 else self._righe(self.pezzi)


def read_page(url: str, max_chars: int = 4000, max_images: int = 40) -> dict:
    """Legge una pagina web: titolo, descrizione, testo (tagliato a ``max_chars``) e immagini."""
    _controlla_url(url)
    stato, h, corpo = _http(url, timeout=30.0, limite=MAX_PAGINA)
    if stato != 200:
        raise WebError(f"page not available ({stato}): {url[:120]}")
    tipo = next((v for k, v in h.items() if k.lower() == "content-type"), "").lower()
    if tipo.startswith("image/"):
        raise WebError("this URL is an image, not a page: use it directly with add_image(url=...)")
    if tipo and "html" not in tipo and "xml" not in tipo and not tipo.startswith("text/"):
        raise WebError(f"not a web page ({tipo.split(';')[0]}): {url[:120]}")
    # charset dall'header, se no dal <meta charset> della pagina
    cs = re.search(r"charset=([\w-]+)", tipo) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", corpo[:4096], re.I)
    if cs and isinstance(cs.group(1), bytes):
        cs = re.match(r"([\w-]+)", cs.group(1).decode("ascii"))
    try:
        html = corpo[:MAX_PAGINA].decode(cs.group(1) if cs else "utf-8", "replace")
    except LookupError:
        html = corpo[:MAX_PAGINA].decode("utf-8", "replace")
    p = _Pagina(url)
    p.feed(html)
    p.close()
    testo = p.testo()
    max_chars = max(200, min(int(max_chars), 20000))
    out = {"url": url, "title": _testo(p.titolo, 200), "description": p.descrizione,
           "text": testo[:max_chars], "images": p.immagini[:max(0, int(max_images))]}
    if len(testo) > max_chars:
        out["truncated"] = f"{len(testo)} chars in all"
    return out


# --------------------------------------------------------------------------
# scaricare e guardare
# --------------------------------------------------------------------------


def _apri(dati: bytes, url: str) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(dati))
        if im.width * im.height > MAX_PIXEL:
            raise WebError(f"image too large ({im.width}x{im.height})")
        im.load()
    except (OSError, Image.DecompressionBombError) as exc:
        aiuto = " (if it is a web page, read_webpage lists its images)" if b"<html" in dati[:2048].lower() else ""
        raise WebError(f"not an image Pillow can read: {url[:120]}{aiuto}") from exc
    im = ImageOps.exif_transpose(im)
    return im.convert("RGBA" if im.mode in ("RGBA", "LA", "P", "PA") else "RGB")


def _scarica(url: str, limite: int, timeout: float) -> bytes:
    _controlla_url(url)
    stato, _, dati = _http(url, timeout=timeout, limite=limite)
    if stato != 200:
        raise WebError(f"download failed ({stato}): {url[:120]}")
    if len(dati) > limite:
        raise WebError(f"file larger than {limite // (1024 * 1024)} MB: {url[:120]}")
    return dati


def download(url: str, limite: int = MAX_BYTES, timeout: float = 60.0) -> Image.Image:
    """Scarica un'immagine da un indirizzo pubblico http(s)."""
    return _apri(_scarica(url, limite, timeout), url)


# formato di Pillow -> estensione del file salvato tale e quale
_ESTENSIONI = {"JPEG": ".jpg", "MPO": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "BMP": ".bmp",
               "TIFF": ".tif", "AVIF": ".avif"}
# gli ultimi file presi: l'API della UI li scarica fuori dal lucchetto del documento,
# poi Store li ritrova qui senza riscaricarli
_RECENTI: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()
_RECENTI_LOCK = threading.Lock()
_RECENTI_N, _RECENTI_S = 3, 300.0


def fetch_file(url: str) -> tuple[bytes, str]:
    """Il file originale di un'immagine web e la sua estensione, da salvare senza ricodificarlo.

    Un formato che l'editor non apre come asset (ICO, PSD...) diventa PNG.
    """
    adesso = time.monotonic()
    with _RECENTI_LOCK:
        v = _RECENTI.get(url)
        if v and adesso - v[0] < _RECENTI_S:
            return v[1], v[2]
    dati = _scarica(url, MAX_BYTES, 60.0)
    im = _apri(dati, url)
    with Image.open(io.BytesIO(dati)) as originale:
        ext = _ESTENSIONI.get(originale.format or "", "")
    if ext not in IMAGE_EXTS:
        buf = io.BytesIO()
        im.save(buf, "PNG")
        dati, ext = buf.getvalue(), ".png"
    with _RECENTI_LOCK:
        _RECENTI[url] = (adesso, dati, ext)
        _RECENTI.move_to_end(url)
        while len(_RECENTI) > _RECENTI_N:
            _RECENTI.popitem(last=False)
    return dati, ext


def contact_sheet(risultati: list[dict], lato: int = 200, colonne: int = 4) -> Image.Image | None:
    """Provini numerati dei risultati (le miniature scaricate in parallelo); None se nessuna arriva."""
    def prendi(r):
        try:
            return download(r.get("thumb") or r["url"], limite=8 * 1024 * 1024, timeout=ATTESA_S)
        except WebError:
            return None

    with ThreadPoolExecutor(max_workers=8) as ex:
        miniature = list(ex.map(prendi, risultati))
    if not any(miniature):
        return None
    righe = (len(risultati) + colonne - 1) // colonne
    foglio = Image.new("RGB", (colonne * lato, righe * lato), (40, 40, 40))
    d = ImageDraw.Draw(foglio)
    for i, im in enumerate(miniature):
        x, y = (i % colonne) * lato, (i // colonne) * lato
        if im is not None:
            im = im.convert("RGB")
            im.thumbnail((lato - 6, lato - 6))
            foglio.paste(im, (x + (lato - im.width) // 2, y + (lato - im.height) // 2))
        d.rectangle((x + 2, y + 2, x + 30, y + 22), fill=(0, 0, 0))
        d.text((x + 7, y + 6), str(i), fill=(255, 255, 0))
    return foglio
