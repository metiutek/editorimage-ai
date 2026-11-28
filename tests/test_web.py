"""Il web: ricerca di immagini e di testo, lettura di pagine, scaricamento.

Niente rete: ``web._http`` e' sostituita da un finto server, e la risoluzione
dei nomi da una tabella fissa.
"""

import asyncio
import io
import json
import threading
import urllib.parse

import pytest
from mcp.server.mcpserver import Image as McpImage
from PIL import Image

from pedit import cloud, web
from pedit import mcp_server as ms
from pedit.store import EditError, Store


def _png(colore=(200, 30, 30), size=(64, 48), fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, colore).save(buf, fmt)
    return buf.getvalue()


JPEG = _png(fmt="JPEG")
ICO = _png(fmt="ICO", size=(32, 32))


OPENVERSE = {"results": [
    {"url": "https://img.example.org/cat.png", "thumbnail": "https://img.example.org/cat_t.png",
     "width": 64, "height": 48, "title": "Cat", "creator": "Ann", "license": "by", "license_version": "4.0",
     "foreign_landing_url": "https://flickr.example.org/cat"},
    {"url": "https://img.example.org/dog.png", "thumbnail": "https://img.example.org/missing.png",
     "width": 10, "height": 10, "title": "Dog", "creator": "", "license": "cc0"},
]}

WIKIMEDIA = {"query": {"pages": {"7": {"index": 1, "title": "File:Colosseum.jpg", "imageinfo": [{
    "url": "https://img.example.org/colosseum.png", "thumburl": "https://img.example.org/cat_t.png",
    "width": 64, "height": 48, "descriptionurl": "https://commons.example.org/Colosseum",
    "extmetadata": {"Artist": {"value": "<a href='x'>Bob</a>"}, "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]}}}}


BRAVE_IMG = {"results": [{"title": "Fox", "url": "https://blog.example.org/fox",
                          "thumbnail": {"src": "https://img.example.org/fox_t.png"},
                          "properties": {"url": "https://img.example.org/fox.png", "width": 64, "height": 48}}]}

BRAVE_WEB = {"web": {"results": [{"title": "Acme <strong>logo</strong>", "url": "https://acme.example.org/brand",
                                  "description": "The Acme logo is <strong>red</strong> and white.",
                                  "thumbnail": {"original": "https://img.example.org/acme.png"}}]}}

WIKIPEDIA = {"query": {"pages": {"1": {"index": 1, "title": "Colosseum",
                                       "fullurl": "https://en.wikipedia.org/wiki/Colosseum",
                                       "extract": "The Colosseum is an elliptical amphitheatre in Rome.",
                                       "original": {"source": "https://img.example.org/colosseum.png"}},
                                 "2": {"index": 2, "title": "Flavian dynasty",
                                       "fullurl": "https://en.wikipedia.org/wiki/Flavian_dynasty",
                                       "extract": "Roman emperors."}}}}

PAGINA = b"""<html><head><title>Acme - Brand</title>
<meta name="description" content="Brand assets of Acme">
<meta property="og:image" content="/media/hero.png">
<script>var x = "<img src='nope.png'>";</script><style>p{color:red}</style></head>
<body><nav>Menu Home</nav><h1>Our brand</h1><p>The logo is red &amp; white.</p>
<img src="logo.png" alt="Acme logo" width="400"><img src="pixel.gif" width="1" height="1">
<img src="data:image/png;base64,AAAA"><img src="icon.svg"><img src="logo.png">
<img srcset="small.jpg 320w, big.jpg 1600w" alt="Team"></body></html>"""


@pytest.fixture
def rete(monkeypatch):
    """Finto web: registra le richieste."""
    stato = {"chiamate": []}
    web._RECENTI.clear()

    def http(url, timeout=30.0, limite=web.MAX_BYTES, headers=None):
        stato["chiamate"].append(url)
        stato["header"] = headers or {}
        host = urllib.parse.urlsplit(url).netloc
        if host == "api.search.brave.com":
            if (headers or {}).get("X-Subscription-Token") != "BSA-good":
                return 401, {}, b""
            return 200, {}, json.dumps(BRAVE_IMG if "/images/" in url else BRAVE_WEB).encode()
        if host == "en.wikipedia.org":
            return 200, {}, json.dumps(WIKIPEDIA).encode()
        if host == "acme.example.org" and url.endswith("/brand"):
            return 200, {"Content-Type": "text/html; charset=utf-8"}, PAGINA
        if url.endswith("photo.jpg") and host == "site.example.org":
            return 200, {"Content-Type": "image/jpeg"}, _png()
        if host == "api.openverse.org":
            return 200, {}, json.dumps(OPENVERSE).encode()
        if host == "commons.wikimedia.org":
            return 200, {}, json.dumps(WIKIMEDIA).encode()
        if url.endswith(".jpg") and host == "img.example.org":
            return 200, {}, JPEG
        if url.endswith(".ico"):
            return 200, {}, ICO
        if host == "latin1.example.org":
            return 200, {"Content-Type": "text/html"}, \
                '<html><head><meta charset="iso-8859-1"><title>Caff\u00e8</title></head></html>'.encode("latin-1")
        if url.endswith("missing.png"):
            return 404, {}, b""
        if url.endswith("text.png"):
            return 200, {}, b"<html>not an image</html>"
        return 200, {}, _png()

    def risolvi(host, *_a, **_k):
        ip = {"localhost": "127.0.0.1", "router.lan": "192.168.1.1"}.get(host, "93.184.215.14")
        return [(2, 1, 6, "", (ip, 0))]

    monkeypatch.setattr(web, "_http", http)
    monkeypatch.setattr(web.socket, "getaddrinfo", risolvi)
    return stato


def test_search_openverse_has_license_and_author(rete):
    r = web.search("cat", count=5, source="openverse")
    assert [x["title"] for x in r] == ["Cat", "Dog"]
    assert r[0]["license"] == "BY 4.0" and r[0]["creator"] == "Ann" and r[0]["source"] == "openverse"
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(rete["chiamate"][0]).query)
    assert q["q"] == ["cat"] and q["page_size"] == ["5"]


def test_search_auto_mixes_both_sources(rete):
    r = web.search("cat", count=3)
    assert [x["source"] for x in r] == ["openverse", "wikimedia", "openverse"]
    w = r[1]
    assert w["title"] == "Colosseum" and w["creator"] == "Bob" and w["license"] == "CC BY-SA 4.0"


def test_search_auto_survives_one_source_down(rete, monkeypatch):
    def giu(*_a, **_k):
        raise web.WebError("cannot reach api.openverse.org: timed out")
    monkeypatch.setattr(web, "_openverse", giu)
    assert [x["source"] for x in web.search("colosseum")] == ["wikimedia"]
    monkeypatch.setattr(web, "_wikimedia", giu)
    with pytest.raises(web.WebError, match="cannot reach"):
        web.search("colosseum")


def test_search_validates(rete):
    with pytest.raises(web.WebError):
        web.search("  ")
    with pytest.raises(web.WebError):
        web.search("cat", source="google")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://img.example.org/a.png",
                                 "http://localhost:8770/x.png", "http://router.lan/a.png",
                                 "http://10.0.0.5/a.png", "https://[::1]/a.png"])
def test_download_refuses_local_and_odd_urls(rete, url):
    with pytest.raises(web.WebError):
        web.download(url)
    assert not any(c == url for c in rete["chiamate"])


def test_download_refuses_non_images_and_too_big(rete):
    with pytest.raises(web.WebError, match="not an image"):
        web.download("https://img.example.org/text.png")
    with pytest.raises(web.WebError, match="larger"):
        web.download("https://img.example.org/cat.png", limite=10)
    with pytest.raises(web.WebError, match="404"):
        web.download("https://img.example.org/missing.png")


def test_add_image_from_url_is_a_new_asset_with_source(rete, tmp_path):
    s = Store.create(name="t", width=400, height=200, path=str(tmp_path / "d.json"))
    v = s.add_image(url="https://img.example.org/cat.png", credit="BY 4.0, Ann", fit="none", x=0, y=0)
    a = s.project.asset(v["asset"])
    assert (a.width, a.height) == (64, 48) and a.name == "cat"
    assert a.source == "https://img.example.org/cat.png | BY 4.0, Ann"
    assert s.summary()["assets"][0]["source"].startswith("https://img.example.org/cat.png")
    # il file sta negli asset del documento, e il render lo vede
    from pedit import render
    assert render.render(s.project, s.base_dir).convert("RGB").getpixel((10, 10)) == (200, 30, 30)
    # e sopravvive a salvataggio e riapertura
    s2 = Store.open(str(tmp_path / "d.json"))
    assert s2.project.asset(v["asset"]).source == a.source


def test_add_image_bad_url_leaves_document_untouched(rete, store):
    with pytest.raises(EditError, match="private"):
        store.add_image(url="http://router.lan/a.png")
    assert store.project.layers == [] and store.project.assets == [] and store.undo is not None


def test_mcp_search_images_contact_sheet_and_add(rete, tmp_path):
    ms._current[0] = None
    ms.project_create(path=str(tmp_path / "d.json"), width=300, height=200)
    res = asyncio.run(ms.search_images(query="cat", source="openverse"))
    assert isinstance(res[0], McpImage)
    foglio = Image.open(io.BytesIO(res[0].data))
    assert foglio.size == (800, 200)  # 4 colonne x 1 riga, anche se una miniatura manca
    dati = json.loads(res[1])
    assert dati["results"][0]["credit"] == "BY 4.0, Ann" and dati["results"][1]["n"] == 1
    sola = asyncio.run(ms.search_images(query="cat", look=False))
    assert isinstance(sola, dict) and [r["from"] for r in sola["results"]] == ["openverse", "wikimedia", "openverse"]
    ly = asyncio.run(ms.add_image(url=dati["results"][0]["url"], credit=dati["results"][0]["credit"]))
    assert ly["type"] == "image"
    assert "search_images" in ms._FUORI_BATCH and "search_images" in ms.ISTRUZIONI
    ms._current[0] = None


# --------------------------------------------------------------------------
# Brave (con la chiave dell'utente), Wikipedia, pagine
# --------------------------------------------------------------------------


@pytest.fixture
def brave(monkeypatch):
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    cloud.imposta("brave", chiave="BSA-good")


def test_brave_is_a_service_with_a_key_like_the_others(monkeypatch):
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    b = next(p for p in cloud.stato()["providers"] if p["id"] == "brave")
    assert not b["pronto"] and b["fa"] == ["search"]
    assert not web.brave_pronto()
    cloud.imposta("brave", chiave="BSA-good")
    assert web.brave_pronto() and "BSA-good" not in json.dumps(cloud.stato())


def test_auto_without_brave_does_not_call_it(rete, monkeypatch):
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    web.search("fox")
    assert not any("brave" in c for c in rete["chiamate"])
    assert web.search_web("colosseum")[0]["source"] == "wikipedia"


def test_brave_images_join_auto_when_ready(rete, brave):
    r = web.search("fox", count=6)
    assert {x["source"] for x in r} == {"openverse", "wikimedia", "brave"}
    b = next(x for x in r if x["source"] == "brave")
    assert b["url"] == "https://img.example.org/fox.png" and b["creator"] == "blog.example.org"
    assert "unknown" in b["license"]


def test_brave_needs_a_key_and_says_so(rete, monkeypatch):
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    with pytest.raises(web.WebError, match="AI models"):
        web.search("fox", source="brave")
    cloud.imposta("brave", chiave="BSA-bad")
    with pytest.raises(web.WebError, match="refused the key"):
        web.search_web("fox", source="brave")


def test_search_web_brave_strips_html(rete, brave):
    r = web.search_web("acme logo")
    assert r == [{"title": "Acme logo", "url": "https://acme.example.org/brand",
                  "snippet": "The Acme logo is red and white.", "source": "brave",
                  "image": "https://img.example.org/acme.png"}]


def test_search_web_wikipedia(rete):
    r = web.search_web("colosseum", source="wikipedia", lang="en")
    assert r[0]["title"] == "Colosseum" and r[0]["image"] == "https://img.example.org/colosseum.png"
    assert "amphitheatre" in r[0]["snippet"] and "image" not in r[1]
    with pytest.raises(web.WebError, match="lang"):
        web.search_web("x", source="wikipedia", lang="../evil")


def test_read_page_text_and_images(rete):
    r = web.read_page("https://acme.example.org/brand")
    assert r["title"] == "Acme - Brand" and r["description"] == "Brand assets of Acme"
    assert "The logo is red & white." in r["text"] and "Our brand" in r["text"]
    assert "Menu" not in r["text"] and "var x" not in r["text"] and "color:red" not in r["text"]
    urls = [i["url"] for i in r["images"]]
    # immagine principale prima, indirizzi assoluti, niente pixel/svg/data/doppioni, srcset al massimo
    assert urls == ["https://acme.example.org/media/hero.png", "https://acme.example.org/logo.png",
                    "https://acme.example.org/big.jpg"]
    assert r["images"][1]["alt"] == "Acme logo"


def test_read_page_prefers_main_content():
    corpo = "Real article text. " * 20
    p = web._Pagina("https://x.example.org/")
    p.feed(f"<body><header>Languages: Afrikaans Deutsch</header><div>Sidebar junk</div>"
           f"<main><h1>Fox</h1><p>{corpo}</p></main></body>")
    assert p.testo().startswith("Fox\nReal article text.") and "junk" not in p.testo()
    corto = web._Pagina("https://x.example.org/")
    corto.feed("<body><div>Lots of text here</div><main>tiny</main></body>")
    assert "Lots of text" in corto.testo()


def test_http_unpacks_gzip_sent_without_asking(monkeypatch):
    import gzip

    class Risposta:
        status = 200
        headers = {"Content-Encoding": "gzip", "Content-Type": "text/html"}

        def __init__(self):
            self.dati = gzip.compress(b"<html><title>Hi</title></html>")

        def read(self, n):
            return self.dati[:n]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(web._opener, "open", lambda req, timeout: Risposta())
    stato, _, corpo = web._http("https://x.example.org/")
    assert stato == 200 and corpo == b"<html><title>Hi</title></html>"


def test_read_page_refuses_images_and_private_hosts(rete):
    with pytest.raises(web.WebError, match="add_image"):
        web.read_page("https://site.example.org/photo.jpg")
    with pytest.raises(web.WebError, match="private"):
        web.read_page("http://router.lan/")


def test_mcp_web_search_and_read_webpage(rete):
    r = asyncio.run(ms.web_search(query="colosseum"))
    assert r["results"][0]["url"] == "https://en.wikipedia.org/wiki/Colosseum"
    p = asyncio.run(ms.read_webpage(url="https://acme.example.org/brand"))
    assert p["images"][0] == {"n": 0, "url": "https://acme.example.org/media/hero.png", "alt": "main image"}
    con = asyncio.run(ms.read_webpage(url="https://acme.example.org/brand", look=True))
    assert isinstance(con[0], McpImage)
    with pytest.raises(Exception, match="private"):
        asyncio.run(ms.read_webpage(url="http://localhost:8770/"))
    for nome in ("web_search", "read_webpage", "search_images"):
        assert nome in ms._FUORI_BATCH and nome in ms.ISTRUZIONI


def test_api_web_endpoints(rete, tmp_path):
    from fastapi.testclient import TestClient

    from pedit import api
    api.S.store = None
    with TestClient(api.app) as c:
        r = c.get("/api/web/images", params={"q": "cat", "source": "openverse"})
        assert r.status_code == 200 and r.json()["results"][0]["title"] == "Cat"
        r = c.get("/api/web/page", params={"url": "https://acme.example.org/brand"})
        assert r.status_code == 200 and len(r.json()["images"]) == 3
        assert c.get("/api/web/page", params={"url": "http://localhost/"}).status_code == 400
        c.post("/api/project/create", json={"width": 200, "height": 100, "path": str(tmp_path / "d.json")})
        r = c.post("/api/op/add_image", json={"url": "https://img.example.org/cat.png", "credit": "CC0"})
        assert r.status_code == 200 and r.json()["result"]["type"] == "image"
    api.S.store = None


def test_web_asset_keeps_the_original_file(rete, store):
    v = store.add_image(url="https://img.example.org/Caff%C3%A8_latte.jpg")
    a = store.project.asset(v["asset"])
    assert a.name == "Caff\u00e8_latte" and a.path.endswith(".jpg") and (a.width, a.height) == (64, 48)
    from pedit import render
    assert render.resolve(a.path, store.base_dir).read_bytes() == JPEG
    # un formato che l'editor non apre come asset diventa PNG
    v = store.add_image(url="https://img.example.org/favicon.ico")
    assert store.project.asset(v["asset"]).path.endswith(".png")


def test_fetch_file_is_cached_briefly(rete):
    web.fetch_file("https://img.example.org/a.jpg")
    web.fetch_file("https://img.example.org/a.jpg")
    assert rete["chiamate"].count("https://img.example.org/a.jpg") == 1
    for i in range(web._RECENTI_N + 1):
        web.fetch_file(f"https://img.example.org/{i}.jpg")
    assert len(web._RECENTI) == web._RECENTI_N and "https://img.example.org/a.jpg" not in web._RECENTI


def test_api_downloads_before_taking_the_lock(rete, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from pedit import api
    api.S.store = None
    with TestClient(api.app) as c:
        c.post("/api/project/create", json={"width": 200, "height": 100, "path": str(tmp_path / "d.json")})
        visto = []
        vero = web.fetch_file

        def libero() -> bool:
            # da un altro thread: l'RLock e' rientrante per chi lo tiene
            esito = []

            def prova():
                ok = api.S.lock.acquire(blocking=False)
                esito.append(ok)
                if ok:
                    api.S.lock.release()
            th = threading.Thread(target=prova)
            th.start()
            th.join()
            return esito[0]

        def spia(url):
            visto.append(not libero())
            return vero(url)

        monkeypatch.setattr(web, "fetch_file", spia)
        r = c.post("/api/op/add_image", json={"url": "https://img.example.org/b.jpg"})
        assert r.status_code == 200
        assert visto[0] is False  # il primo, fuori dal lucchetto; il secondo (in Store) e' in cache
        assert rete["chiamate"].count("https://img.example.org/b.jpg") == 1
        r = c.post("/api/op/add_image", json={"url": "http://router.lan/x.jpg"})
        assert r.status_code == 400 and "private" in r.json()["detail"]
    api.S.store = None


def test_read_page_charset_from_meta(rete):
    assert web.read_page("https://latin1.example.org/")["title"] == "Caff\u00e8"
