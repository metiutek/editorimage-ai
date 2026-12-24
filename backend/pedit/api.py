"""API REST/WebSocket per l'interfaccia web, piu' il server MCP su ``/mcp``.

Nessuna modifica al documento nasce qui: ``/api/op/{nome}`` chiama il metodo
omonimo di ``Store``, lo stesso che chiamano l'agente MCP e l'assistente.
Qui ci sono solo trasporto, anteprime in cache, la chat salvata accanto al
documento e l'attesa delle risposte dell'utente (ask_user, conferma dell'export).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from . import __version__, ai, analyze, cloud, conversazioni, domande, estensioni, finestre, llm, memoria, presets, render, web
from . import chat as chat_mod
from . import effects as fx
from .model import BLEND_MODES, IMAGE_EXTS, Project
from .store import PRESETS, EditError, Store


def _frontend_dir() -> Path:
    """UI compilata: dentro il pacchetto se installato da pip, altrimenti frontend/dist."""
    dentro = Path(__file__).resolve().parent / "webui"
    if (dentro / "index.html").is_file():
        return dentro
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


FRONTEND = _frontend_dir()

# operazioni di editing esposte alla UI (nomi dei metodi di Store)
OPS = {
    "set_document", "import_images", "remove_asset",
    "add_image", "add_text", "add_shape", "add_fill", "add_adjustment", "add_paint_layer",
    "paint_stroke", "remove_stroke", "set_layer", "set_transform", "nudge_layers", "align_layer", "set_text",
    "set_shape", "set_fill", "move_layer", "duplicate_layer", "remove_layer",
    "add_effect", "update_effect", "remove_effect", "move_effect", "apply_look",
    "set_mask", "update_mask", "remove_mask",
    "crop_canvas", "resize_canvas", "resize_image", "rasterize_layer", "merge_down", "flatten",
    "remove_background", "inpaint", "generate_image", "upscale", "auto_enhance", "match_color",
    "group_layers", "add_group", "ungroup", "mask_stroke", "remove_mask_stroke",
    "expand_canvas", "edit_image", "describe_image",
    "copy_layers", "paste_layers",
    "add_pixel_layer", "pixel_draw", "pixel_paint", "set_pixels",
    "snapshot", "snapshots", "restore_snapshot", "delete_snapshot", "compare_versions",
    "undo", "redo",
}
# dentro un blocco (/api/batch) niente che abbia una storia sua o che duri minuti
OPS_BLOCCO = OPS - {"undo", "redo", "snapshot", "snapshots", "restore_snapshot", "delete_snapshot",
                    "compare_versions", "describe_image", "generate_image", "edit_image", "expand_canvas",
                    "inpaint", "upscale", "remove_background"}
MAX_CACHE = 192 * 1024 * 1024   # byte di anteprime gia' codificate


class Session:
    """Documento aperto + ascoltatori. Una sola sessione per processo."""

    def __init__(self) -> None:
        self.store: Store | None = None
        self.listeners: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = threading.RLock()
        # conversazione con l'assistente nel formato del motore (tool_use/tool_result
        # da rimandare intatti) e la stessa come la mostra la chat: insieme si
        # salvano nell'archivio (conversazioni.py) e tornano quando si riapre il documento
        self.chat: dict = {}
        self.vista: list[dict] = []
        self.chat_id: str = conversazioni.nuovo_id()
        # il file a cui appartiene la conversazione: il documento o la foto aperta
        self.chat_doc: str | None = None
        self.turno = threading.Event()   # un turno della chat in corso
        # "ferma" premuto nella chat: il turno in corso si interrompe al primo passo utile
        self.fermo = threading.Event()
        # domanda in attesa di risposta nel browser (ask_user, conferma export)
        self.domanda: dict | None = None
        self.porta: int | None = None
        self.seq = 0
        self._rev: tuple | None = None
        self._cache: "OrderedDict[tuple, Any]" = OrderedDict()
        self._cache_lock = threading.Lock()
        # un'anteprima per volta: mentre una si calcola le richieste superate si accodano,
        # e quando tocca a loro trovano gia' pronta quella nuova
        self.lock_render = threading.Lock()
        self.lock_livelli = threading.Lock()

    def need(self) -> Store:
        if self.store is None:
            raise HTTPException(400, "no document open")
        return self.store

    def publish(self, event: dict) -> None:
        if event.get("type") == "project":
            self.seq += 1
            event = {**event, "seq": self.seq}
        if self.loop is None:
            return
        for q in list(self.listeners):
            try:
                self.loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:   # ciclo chiuso (server fermato): nessuno ascolta piu'
                return

    def revision(self) -> str:
        """Impronta del contenuto: uno stato e il suo undo ritrovano le stesse anteprime."""
        st = self.store
        if st is None:
            return "0"
        r = self._rev
        if r and r[0] is st and r[1] is st.project and r[2] == st.version:
            return r[3]
        # la copia prima del numero di versione: se cambia nel mezzo si rifa' al prossimo giro
        prj, ver = st.project, st.version
        blob = json.dumps(st.copia().to_dict(), sort_keys=True).encode()
        rev = hashlib.sha1(blob).hexdigest()[:16]
        self._rev = (st, prj, ver, rev)
        return rev

    def state(self) -> dict:
        with self.lock:
            st = self.store
            rev = self.revision()
            prj = st.summary("full") if st else None
            if st:
                self._impronte(prj["layers"], st, rev)
            return {"project": prj, "path": st.path if st else None,
                    "revision": rev, "seq": self.seq,
                    # cambia quando cambia documento: la chat ricarica la sua conversazione
                    "chat_id": self.chat_id}

    def _impronte(self, viste: list[dict], st: Store, rev: str) -> None:
        """``rev`` di ogni livello: la sua miniatura si richiede solo quando cambia lui."""
        for v in viste:
            v["rev"] = self.impronta_livello(st.project, v["id"], st.base_dir, rev)
            if v.get("children"):
                self._impronte(v["children"], st, rev)

    @staticmethod
    def impronta_livello(project: Project, layer_id: str, base: str | None, rev: str) -> str:
        ly = project.layer(layer_id)
        if any(render.has_clone(x) for x in project.walk([ly])):
            return rev   # il timbro clone copia da cio' che sta sotto: conta tutto il documento
        chi = render.impronta(ly, project, base, tutto=False) + f"{project.width}x{project.height}"
        return hashlib.sha1(chi.encode()).hexdigest()[:12]

    def snapshot(self) -> tuple[Project, str | None, str]:
        """Copia del documento da renderizzare fuori dal lock, con la sua impronta."""
        with self.lock:
            st = self.need()
            return st.copia(), st.base_dir, self.revision()

    def cached(self, key: tuple, make) -> Any:
        with self._cache_lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        data = make()
        with self._cache_lock:
            self._cache[key] = data
            tot = sum(_peso(v) for v in self._cache.values())
            while tot > MAX_CACHE and len(self._cache) > 1:
                tot -= _peso(self._cache.popitem(last=False)[1])
        return data


def _peso(v: Any) -> int:
    return len(v[0] if isinstance(v, tuple) else v) if v else 0


S = Session()


def attach(store: Store, origine: str | None = None) -> None:
    """La UI lavora su questo Store (anche quello dell'agente MCP: open_ui).

    ``origine`` e' il file aperto quando non e' il documento stesso (una foto):
    riaprendo la stessa foto torna la stessa conversazione."""
    if S.store is not None and S.store is not store:
        S.store.on_change = None
    nuovo = S.store is not store
    S.store = store
    store.on_change = lambda: S.publish({"type": "project"})
    if nuovo and S.turno.is_set():
        S.chat_doc = store.path or origine   # l'assistente apre un altro documento: la chat lo segue
    elif nuovo:
        carica_chat(store.path or origine)   # ogni documento ritrova la sua conversazione
    S.publish({"type": "project"})


# --------------------------------------------------------------------------
# server MCP montato su /mcp
# --------------------------------------------------------------------------


class _PonteMcp:
    def __init__(self) -> None:
        self.app = None

    async def __call__(self, scope, receive, send):
        if self.app is None:
            await JSONResponse({"detail": "MCP server not running"}, status_code=503)(scope, receive, send)
            return
        await self.app(scope, receive, send)


_mcp = _PonteMcp()
MCP_ATTIVO = False


@asynccontextmanager
async def _vita(_app):
    global MCP_ATTIVO
    S.loop = asyncio.get_running_loop()
    try:
        from mcp.server.transport_security import TransportSecuritySettings

        from . import mcp_server

        sub = mcp_server.mcp.streamable_http_app(
            streamable_http_path="/", stateless_http=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    except Exception:  # noqa: BLE001 - senza MCP l'interfaccia funziona lo stesso
        sub = None
    if sub is None:
        yield
        return
    async with sub.router.lifespan_context(sub):
        _mcp.app = sub
        MCP_ATTIVO = True
        try:
            yield
        finally:
            MCP_ATTIVO = False
            _mcp.app = None


app = FastAPI(title="pedit", lifespan=_vita)
app.mount("/mcp", _mcp)

_host_consentiti: set[str] = set()
_LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _nome_host(valore: str) -> str:
    valore = valore.strip().lower()
    if valore.startswith("["):
        return valore.split("]")[0] + "]"
    return valore.rsplit(":", 1)[0] if valore.count(":") == 1 else valore


@app.middleware("http")
async def _solo_locale(request: Request, call_next):
    """L'API legge e scrive file ovunque: niente DNS rebinding, niente richieste da altri siti."""
    if _host_consentiti:
        if _nome_host(request.headers.get("host", "")) not in _host_consentiti:
            return JSONResponse({"detail": "non-local request refused"}, status_code=403)
        origin = request.headers.get("origin")
        if origin is not None and _nome_host(origin.split("://", 1)[-1]) not in _host_consentiti:
            return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
    return await call_next(request)


def mcp_url() -> str | None:
    if not MCP_ATTIVO or not S.porta:
        return None
    return f"http://127.0.0.1:{S.porta}/mcp/"


# --------------------------------------------------------------------------
# stato e documento
# --------------------------------------------------------------------------


def _cartella_immagini() -> str:
    home = Path.home()
    for nome in ("Pictures", "Immagini", "Images"):
        if (home / nome).is_dir():
            return str(home / nome)
    return str(home)


@app.get("/api/state")
def state() -> dict:
    return {
        **S.state(),
        "version": __version__,
        "home": _cartella_immagini(),
        "effects": fx.describe(),
        "looks": presets.describe(),
        "presets": {k: list(v) for k, v in PRESETS.items()},
        "blend_modes": list(BLEND_MODES),
        "formats": sorted(render.FORMATI),
        "fonts": ["sans", "serif", "mono", "display", "handwriting"],
        "chat": llm.stato(),
        "dialogo": finestre.disponibile(),
        "ai": ai.status(check_comfy=False),
        "mcp": mcp_url(),
    }


@app.get("/api/project")
def project_state() -> dict:
    return S.state()


class CreateBody(BaseModel):
    name: str = "untitled"
    preset: str | None = None
    width: int | None = None
    height: int | None = None
    background: str = "#ffffff"
    path: str | None = None
    from_image: str | None = None


class PathBody(BaseModel):
    path: str | None = None


@app.post("/api/project/create")
def project_create(body: CreateBody) -> dict:
    try:
        attach(Store.create(**body.model_dump()))
    except (EditError, OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return S.state()


@app.post("/api/project/open")
def project_open(body: PathBody) -> dict:
    if not body.path:
        raise HTTPException(400, "path missing")
    try:
        attach(Store.open(body.path), origine=body.path)
    except (EditError, OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return S.state()


@app.post("/api/project/save")
def project_save(body: PathBody) -> dict:
    st = S.need()
    try:
        with S.lock:
            path = st.save(body.path)
    except (EditError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    S.chat_doc = path
    salva_chat()   # un documento appena salvato si porta dietro la sua chat
    S.publish({"type": "project"})
    return {"path": path, **S.state()}


def _plain(x: Any) -> Any:
    try:
        json.dumps(x)
        return x
    except TypeError:
        return str(x)


def _frase(exc: BaseException) -> str:
    return str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)


@app.post("/api/op/{name}")
def op(name: str, body: dict | None = None) -> dict:
    """Esegue un'operazione di Store e restituisce lo stato aggiornato."""
    if name not in OPS:
        raise HTTPException(404, f"unknown operation: {name}")
    st = S.need()
    try:
        if name == "add_image" and (body or {}).get("url") and not body.get("asset") and not body.get("path"):
            # il download fuori dal lucchetto: il resto dell'editor non aspetta la rete
            try:
                web.fetch_file(body["url"])
            except web.WebError as exc:
                raise EditError(str(exc)) from exc
        with S.lock:
            result = getattr(st, name)(**dict(body or {}))
    except TypeError as exc:
        raise HTTPException(400, f"invalid arguments for {name}: {exc}") from exc
    except (EditError, ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, _frase(exc)) from exc
    return {"result": _plain(result), **S.state()}


class BloccoBody(BaseModel):
    ops: list[dict]


@app.post("/api/batch")
def blocco(body: BloccoBody) -> dict:
    """Piu' operazioni ``{"op", "args"}`` come una sola: un undo, tutto o niente."""
    st = S.need()
    if not body.ops:
        raise HTTPException(400, "no operations")
    risultati = []
    try:
        with S.lock, st.batch():
            for o in body.ops:
                nome = o.get("op")
                if nome not in OPS_BLOCCO:
                    raise EditError(f"{nome!r} cannot be used in a batch")
                try:
                    risultati.append(_plain(getattr(st, nome)(**dict(o.get("args") or {}))))
                except TypeError as exc:
                    raise EditError(f"invalid arguments for {nome}: {exc}") from exc
    except (EditError, ValueError, KeyError, OSError) as exc:
        raise HTTPException(400, _frase(exc)) from exc
    return {"result": risultati, **S.state()}


# --------------------------------------------------------------------------
# anteprime
# --------------------------------------------------------------------------


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def _bmp(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    return buf.getvalue()


def _immagine(data: bytes, attuale: bool, intestazioni: dict | None = None) -> Response:
    """``attuale``: l'indirizzo dice proprio questa impronta, quindi il browser puo' tenersela."""
    return Response(data, media_type="image/bmp" if data[:2] == b"BM" else "image/png",
                    headers={"Cache-Control": "private, max-age=86400, immutable" if attuale else "no-store",
                             **(intestazioni or {})})


@app.get("/api/render")
def render_doc(w: int = 1200, rev: str = "", skip: str = "", fast: bool = False) -> Response:
    """Il documento renderizzato, largo al massimo ``w`` (trasparenza conservata).

    ``skip``: id di livelli da lasciare fuori (lo sfondo mentre si trascinano).
    ``fast``: se l'immagine e' opaca va senza compressione, che qui costa piu' del viaggio.
    """
    w = max(32, min(int(w), 8000))
    via = {x for x in skip.split(",") if x}
    try:
        with S.lock_render:
            snap, base, ora = S.snapshot()

            def fai() -> bytes:
                s = min(1.0, w / max(snap.width, 1))
                img = render.a_pil(render.composite(snap, base, scale=s, skip=via,
                                                    transparent=snap.background == "transparent"))
                return _bmp(img) if fast and img.getextrema()[3][0] == 255 else _png(img)

            data = S.cached(("doc", ora, w, tuple(sorted(via)), fast), fai)
    except (OSError, KeyError, ValueError) as exc:
        raise HTTPException(400, _frase(exc)) from exc
    return _immagine(data, rev == ora)


@app.get("/api/ghost")
def fantasma(ids: str, w: int = 1200, rev: str = "") -> Response:
    """Alcuni livelli da soli, ritagliati: la UI li muove sotto il mouse. Il riquadro (in pixel
    del documento) sta nell'intestazione ``X-Pedit-Box``; 204 se non si vede niente."""
    chi = tuple(x for x in ids.split(",") if x)
    try:
        with S.lock_livelli:
            snap, base, ora = S.snapshot()
            s = min(1.0, max(32, min(int(w), 8000)) / max(snap.width, 1))

            def fai():
                r = render.insieme(snap, list(chi), base, scale=s)
                return (b"", "") if r is None else (_png(r[0]), ",".join(f"{v / s:.3f}" for v in r[1]))

            data, box = S.cached(("ghost", ora, chi, w), fai)
    except (OSError, KeyError, ValueError) as exc:
        raise HTTPException(400, _frase(exc)) from exc
    return _immagine(data, rev == ora, {"X-Pedit-Box": box}) if data else Response(status_code=204)


@app.get("/api/layer/{layer_id}/thumb")
def layer_thumb(layer_id: str, size: int = 64, rev: str = "") -> Response:
    size = max(16, min(int(size), 512))
    try:
        with S.lock_livelli:
            snap, base, doc = S.snapshot()
            ora = S.impronta_livello(snap, layer_id, base, doc)

            def fai() -> bytes:
                ly = snap.layer(layer_id)
                s = min(1.0, size * 2 / max(snap.width, snap.height, 1))
                if ly.type == "adjustment":
                    img = Image.new("RGBA", (size, size), (90, 90, 110, 255))
                else:
                    img = render.layer_image(snap, ly.id, base, scale=s)
                    img.thumbnail((size, size))
                return _png(img)

            return _immagine(S.cached(("thumb", ora, layer_id, size), fai), rev == ora)
    except (KeyError, OSError) as exc:
        raise HTTPException(404, _frase(exc)) from exc


@app.get("/api/asset/{asset_id}")
def asset_file(asset_id: str, size: int = 0):
    st = S.need()
    try:
        a = st.project.asset(asset_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    p = render.resolve(a.path, st.base_dir)
    if not p.is_file():
        raise HTTPException(404, "file missing")
    if size:
        img = render.load_image(p).copy()
        img.thumbnail((size, size))
        return Response(_png(img), media_type="image/png")
    return FileResponse(p)


@app.get("/api/analyze")
def analyze_doc(layer: str | None = None) -> dict:
    snap, base, _ = S.snapshot()
    k = min(1.0, 1000 / max(snap.width, 1))
    if layer:
        arr = fx.to_np(render.layer_image(snap, layer, base, scale=k))
    else:
        arr = render.composite(snap, base, scale=k)
    return analyze.stats(arr)


@app.get("/api/review")
def review_doc() -> dict:
    snap, base, _ = S.snapshot()
    w = analyze.review(snap, base)
    return {"ok": not w, "warnings": w}


@app.get("/api/ai")
def ai_status() -> dict:
    return ai.status()


# --------------------------------------------------------------------------
# web: cercare immagini, leggere una pagina (niente modifiche: per aggiungerne
# una la UI chiama l'operazione add_image con url)
# --------------------------------------------------------------------------


@app.get("/api/web/images")
def web_immagini(q: str, source: str = "auto", count: int = 24) -> dict:
    try:
        return {"results": web.search(q, count, source), "brave": web.brave_pronto()}
    except web.WebError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/web/page")
def web_pagina(url: str) -> dict:
    try:
        return web.read_page(url, max_chars=500, max_images=60)
    except web.WebError as exc:
        raise HTTPException(400, str(exc)) from exc


# --------------------------------------------------------------------------
# file: sfoglia, importa, carica, esporta
# --------------------------------------------------------------------------


@app.get("/api/browse")
def browse(path: str | None = None, tutti: bool = False) -> dict:
    """Una cartella del disco: immagini e documenti (``tutti``: ogni file, per la chat)."""
    p = Path(path or _cartella_immagini())
    if not p.is_dir():
        p = p.parent if p.parent.is_dir() else Path.home()
    voci = []
    try:
        for f in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if f.name.startswith("."):
                continue
            if f.is_dir():
                voci.append({"name": f.name, "path": str(f), "dir": True})
            elif tutti or f.suffix.lower() in IMAGE_EXTS or f.suffix.lower() == ".json":
                est = f.suffix.lower()
                voci.append({"name": f.name, "path": str(f), "dir": False,
                             "kind": "doc" if est == ".json" else "image" if est in IMAGE_EXTS else "file"})
    except OSError as exc:
        raise HTTPException(400, str(exc)) from exc
    # os.path.exists e non Path.exists: fino a Python 3.13 Path.exists solleva
    # OSError (WinError 1005) su un disco con un file system che Windows non legge
    radici = [f"{d}:\\" for d in "CDEFGH" if os.name == "nt" and os.path.exists(f"{d}:\\")] or ["/"]
    return {"path": str(p.resolve()), "parent": str(p.resolve().parent), "entries": voci, "roots": radici}


class DialogoBody(BaseModel):
    mode: str
    folder: str | None = None
    name: str | None = None


@app.post("/api/dialogo")
def dialogo(body: DialogoBody) -> dict:
    """La finestra Apri/Salva del sistema (finestre.py); 501 se qui non c'e'."""
    cartella = body.folder or (S.store.base_dir if S.store else None) or _cartella_immagini()
    try:
        return {"paths": finestre.scegli(body.mode, cartella, body.name)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except finestre.NonDisponibile as exc:
        raise HTTPException(501, str(exc)) from exc


class ImportBody(BaseModel):
    paths: list[str]
    add: bool = True


@app.post("/api/import")
def importa(body: ImportBody) -> dict:
    st = S.need()
    try:
        with S.lock, st.batch():
            for path in body.paths:
                if body.add:
                    st.add_image(path=path, name=Path(path).stem)
                else:
                    st.import_images([path])
    except (EditError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return S.state()


@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...), add: str = Form("1")) -> dict:
    """File trascinati nel browser: copiati nella cartella degli asset (il browser non da' il percorso)."""
    st = S.need()
    dest = st.assets_dir() / "uploads"
    dest.mkdir(parents=True, exist_ok=True)
    salvati = []
    for f in files:
        nome = Path(f.filename or "image.png").name
        if Path(nome).suffix.lower() not in IMAGE_EXTS:
            continue
        # una cartella a testa: due file omonimi non si pestano, e il livello si chiama come il file
        target = dest / uuid.uuid4().hex[:8] / nome
        target.parent.mkdir(parents=True)
        with target.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        salvati.append(str(target))
    if not salvati:
        raise HTTPException(400, "no images in the upload")
    return await asyncio.to_thread(importa, ImportBody(paths=salvati, add=add == "1"))


class ExportBody(BaseModel):
    path: str
    quality: int = 92
    scale: float = 1.0
    transparent: bool = False


@app.post("/api/export")
def export(body: ExportBody) -> dict:
    st = S.need()
    try:
        return st.export_image(body.path, body.quality, body.scale, body.transparent)
    except (EditError, OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


# --------------------------------------------------------------------------
# domande all'utente (ask_user, conferma export)
# --------------------------------------------------------------------------


ATTESA_BROWSER = 20.0


def chiedi(lista, timeout: float = 1800.0) -> dict:
    """Mostra le domande nel browser e aspetta la risposta (o "ferma").

    Blocca chi chiama, quindi va usata da un thread: la chat gira gia' in uno,
    il server MCP ci passa con anyio.to_thread. Una domanda per volta: e' una
    persona sola a rispondere.
    """
    norm = domande.valida(lista)
    if not S.listeners:
        return {"annullata": True, "motivo": "no editor open"}
    if S.domanda is not None:
        return {"annullata": True, "motivo": "a question is already waiting for an answer"}
    qid = uuid.uuid4().hex[:10]
    evento = threading.Event()
    S.domanda = {"id": qid, "domande": norm, "evento": evento, "risposte": None}
    S.publish({"type": "domande", "id": qid, "domande": norm})
    scadenza = time.time() + timeout
    solo: float | None = None   # da quando non c'e' piu' un browser collegato
    try:
        while not evento.wait(0.25):
            if S.fermo.is_set():
                return {"annullata": True, "motivo": "the user stopped the assistant"}
            if time.time() > scadenza:
                return {"annullata": True, "motivo": "no answer"}
            # una pagina ricaricata torna in un attimo; un browser chiuso no
            if S.listeners:
                solo = None
            elif solo is None:
                solo = time.time()
            elif time.time() - solo > ATTESA_BROWSER:
                return {"annullata": True, "motivo": "the editor was closed before answering"}
        r = S.domanda["risposte"] or {}
        if r.get("__annulla__"):
            return {"annullata": True, "motivo": "the user closed the questions without answering"}
        return {"risposte": r}
    finally:
        S.domanda = None
        S.publish({"type": "domande_chiuse", "id": qid})


def conferma_export(path: str, timeout: float = 600) -> bool:
    """L'agente vuole scrivere un file: lo decide l'utente, nel browser."""
    if not S.listeners:
        return False
    return domande.approvato(chiedi(domande.conferma_export(path), timeout))


@app.get("/api/domanda")
def domanda_aperta() -> dict:
    d = S.domanda
    return {"domanda": {"id": d["id"], "domande": d["domande"]} if d else None}


class RispostaBody(BaseModel):
    risposte: dict


@app.post("/api/domanda/{qid}")
def domanda_rispondi(qid: str, body: RispostaBody) -> dict:
    d = S.domanda
    if d is None or d["id"] != qid:
        raise HTTPException(404, "no pending question with this id")
    d["risposte"] = body.risposte
    d["evento"].set()
    return {"ok": True}


# --------------------------------------------------------------------------
# assistente
# --------------------------------------------------------------------------


@app.get("/api/ai/services")
def ai_servizi() -> dict:
    return cloud.stato()


class ServizioBody(BaseModel):
    provider: str
    key: str | None = None
    models: dict | None = None
    url: str | None = None
    default: bool | None = None


@app.post("/api/ai/services")
def ai_servizi_imposta(body: ServizioBody) -> dict:
    try:
        return cloud.imposta(body.provider, body.key, body.models, body.url, body.default)
    except cloud.CloudError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/llm")
def llm_stato() -> dict:
    return llm.stato()


class RapidoBody(BaseModel):
    modello: str | None = None
    sforzo: str | None = None


@app.post("/api/llm/rapido")
def llm_rapido(body: RapidoBody) -> dict:
    """Modello e sforzo del motore attivo, dal menu della chat: la conversazione resta."""
    try:
        return llm.imposta_rapido(body.modello, body.sforzo)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


class AccessoBody(BaseModel):
    accesso: str | None = None
    server_spenti: list[str] | None = None


@app.get("/api/estensioni")
def estensioni_stato() -> dict:
    """Skill e server MCP dell'utente che l'assistente puo' usare, e il livello d'accesso."""
    return {**estensioni.stato(S.store.path if S.store else None), "accesso": llm.carica()["accesso"]}


@app.post("/api/estensioni")
def estensioni_imposta(body: AccessoBody) -> dict:
    try:
        llm.imposta_accesso(body.accesso, body.server_spenti)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return estensioni_stato()


@app.post("/api/estensioni/collega")
def estensioni_collega() -> dict:
    """Collega adesso i server MCP (anche quelli che prima non rispondevano)."""
    estensioni.GESTORE.collega(estensioni.server_attivi(S.store.path if S.store else None), riprova=True)
    return estensioni_stato()


class MemoriaBody(BaseModel):
    testo: str


@app.get("/api/memoria")
def memoria_leggi() -> dict:
    """La memoria comune a tutti i documenti (~/.pedit/MEMORIA.md)."""
    return {"file": str(memoria.percorso()), "testo": memoria.leggi()}


@app.put("/api/memoria")
def memoria_scrivi(body: MemoriaBody) -> dict:
    try:
        out = memoria.sostituisci(body.testo)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {**out, "testo": memoria.leggi()}


class LookBody(BaseModel):
    name: str
    layer: str | None = None
    effects: list[dict] | None = None
    desc: str = ""


@app.get("/api/looks")
def looks() -> dict:
    return {"looks": presets.describe()}


@app.post("/api/looks")
def look_crea(body: LookBody) -> dict:
    """Salva un look dell'utente: dai filtri di un livello o da una lista di effetti."""
    from . import mcp_server as ms

    try:
        if body.layer:
            ms._current[0] = S.need()
        ms.create_look(body.name, body.layer, body.effects, body.desc)
    except (EditError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return looks()


@app.delete("/api/looks/{name}")
def look_elimina(name: str) -> dict:
    try:
        presets.elimina(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return looks()


class LlmBody(BaseModel):
    provider: str
    key: str | None = None
    model: str | None = None
    url: str | None = None


@app.post("/api/llm")
def llm_imposta(body: LlmBody) -> dict:
    try:
        return llm.imposta(body.provider, body.key, body.model, body.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ChatBody(BaseModel):
    question: str
    refs: list[dict] = []


def carica_chat(documento: str | None = None) -> None:
    """L'ultima conversazione su questo documento, o una nuova."""
    cid = conversazioni.ultima_per(documento)
    S.chat_doc = documento
    if cid:
        stato, vista, _ = conversazioni.carica(cid)
        S.chat_id, S.chat, S.vista = cid, stato, vista
    else:
        S.chat_id, S.chat, S.vista = conversazioni.nuovo_id(), {}, []


def salva_chat(cid: str | None = None, stato: dict | None = None, vista: list | None = None) -> None:
    try:
        conversazioni.salva(cid or S.chat_id, S.chat_doc, S.chat if stato is None else stato,
                            S.vista if vista is None else vista)
    except OSError:
        pass   # cartella in sola lettura: la chat resta per questa sessione


def _in_vista(m: dict, ev: dict) -> None:
    """Lo stesso turno che costruisce la chat nel browser, per salvarlo."""
    t = ev.get("type")
    if t == "text":
        m["text"] += ev.get("text", "")
    elif t == "tool":
        # solo gli argomenti brevi: un elenco di punti intero non serve a rileggere la chat
        corti = {k: v for k, v in (ev.get("input") or {}).items()
                 if len(json.dumps(v, ensure_ascii=False, default=str)) <= 300}
        m["tools"].append({"name": ev.get("name"), "state": "run", "input": corti})
    elif t in ("tool_done", "tool_error"):
        for x in reversed(m["tools"]):
            if x["name"] == ev.get("name") and x["state"] == "run":
                x["state"] = "ok" if t == "tool_done" else "err"
                if ev.get("message"):
                    x["message"] = ev["message"]
                break
    elif t == "error":
        m["error"] = ev.get("message")
    elif t == "stopped":
        for x in m["tools"]:
            if x["state"] == "run":
                x["state"] = "err"
        m["note"] = "Stopped. The changes already made stay: Ctrl+Z to undo them."


@app.get("/api/chat/storia")
def chat_storia() -> dict:
    """La conversazione aperta, come la mostra la chat."""
    return {"id": S.chat_id, "vista": S.vista, "in_corso": S.turno.is_set()}


@app.get("/api/chat/conversazioni")
def chat_elenco() -> dict:
    """Tutte le conversazioni salvate, dalla piu' recente."""
    return {"corrente": S.chat_id, "conversazioni": conversazioni.elenco()}


class ConversazioneBody(BaseModel):
    id: str


def _non_durante_un_turno() -> None:
    if S.turno.is_set():
        raise HTTPException(409, "the assistant is still working: stop it or wait")


@app.post("/api/chat/apri")
def chat_apri(body: ConversazioneBody) -> dict:
    """Riprende una conversazione dell'archivio: da qui in poi continua quella."""
    _non_durante_un_turno()
    try:
        stato, vista, documento = conversazioni.carica(body.id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not vista and not stato:
        raise HTTPException(404, "conversation not found")
    S.chat_id, S.chat, S.vista = body.id, stato, vista
    # continua sul documento aperto; senza, resta del suo
    S.chat_doc = (S.store.path if S.store else None) or documento
    return chat_storia()


@app.delete("/api/chat/conversazioni/{cid}")
def chat_elimina(cid: str) -> dict:
    try:
        if cid == S.chat_id:
            _non_durante_un_turno()
            S.chat_id, S.chat, S.vista = conversazioni.nuovo_id(), {}, []
        conversazioni.elimina(cid)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return chat_elenco()


@app.post("/api/chat/allegato")
async def chat_allegato(files: list[UploadFile] = File(...)) -> dict:
    """File trascinati o scelti nel browser per la chat: copiati accanto al
    documento (il browser non da' il percorso), l'assistente li legge da li'."""
    st = S.need()
    dest = st.assets_dir() / "chat"
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for f in files:
        nome = Path(f.filename or "file").name or "file"
        target = dest / f"{uuid.uuid4().hex[:6]}_{nome}"
        with target.open("wb") as fo:
            shutil.copyfileobj(f.file, fo)
        out.append({"type": "file", "path": str(target), "name": nome})
    return {"refs": out}


@app.post("/api/chat")
def chat(body: ChatBody) -> StreamingResponse:
    """Un turno con l'assistente, in streaming (NDJSON).

    Gli strumenti che modificano passano sotto lo stesso lucchetto della UI: una
    modifica dell'assistente e una tua non si intrecciano a meta'. Domande,
    anteprime, ricerche e server MCP esterni restano fuori: aspettano altro.
    """
    st = S.need()
    S.fermo.clear()

    def run_op(name: str, args: dict):
        if name in chat_mod.SENZA_LOCK or name.startswith("mcp__"):
            return chat_mod.execute(st, name, args)
        with S.lock:
            return chat_mod.execute(st, name, args)

    if S.turno.is_set():
        raise HTTPException(409, "the assistant is already working on a message")
    # la conversazione di questo turno: se nel frattempo se ne apre un'altra, si salva questa
    cid, stato, vista = S.chat_id, S.chat, S.vista
    risposta: dict = {"role": "assistant", "text": "", "tools": []}

    def flusso():
        # qui e non prima: un flusso mai partito non lo lascerebbe acceso
        with S.lock:
            occupato = S.turno.is_set()
            S.turno.set()
        if occupato:
            yield json.dumps({"type": "error", "message": "the assistant is already working on a message"}) + "\n"
            return
        try:
            precedente = conversazioni.testo(vista)
            vista.append({"role": "user", "text": body.question, "refs": body.refs})
            vista.append(risposta)
            salva_chat(cid, stato, vista)   # la domanda resta anche se il turno si interrompe
            for ev in chat_mod.run(st, stato, body.question, body.refs, mcp_url(), S.fermo.is_set,
                                   run_op=run_op, precedente=precedente):
                _in_vista(risposta, ev)
                yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"
        except Exception as exc:  # noqa: BLE001 - l'errore va nella chat, non nel log del server
            risposta["error"] = str(exc)
            yield json.dumps({"type": "error", "message": str(exc)}) + "\n"
        finally:
            S.turno.clear()
            salva_chat(cid, stato, vista)

    return StreamingResponse(flusso(), media_type="application/x-ndjson")


@app.post("/api/chat/stop")
def chat_stop() -> dict:
    S.fermo.set()
    return {"ok": True}


@app.post("/api/chat/reset")
def chat_reset() -> dict:
    """Una conversazione nuova; quella di prima resta nell'archivio."""
    _non_durante_un_turno()
    salva_chat()
    S.chat_id, S.chat, S.vista = conversazioni.nuovo_id(), {}, []
    S.chat_doc = (S.store.path if S.store else None) or S.chat_doc
    return {"ok": True, "id": S.chat_id}


# --------------------------------------------------------------------------
# eventi
# --------------------------------------------------------------------------


@app.websocket("/ws")
async def ws(socket: WebSocket) -> None:
    origine = socket.headers.get("origin")
    if _host_consentiti and (
            _nome_host(socket.headers.get("host", "")) not in _host_consentiti
            or (origine is not None and _nome_host(origine.split("://", 1)[-1]) not in _host_consentiti)):
        await socket.close(code=1008)
        return
    await socket.accept()
    S.loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    S.listeners.add(q)

    async def manda() -> None:
        while True:
            await socket.send_json(await q.get())

    invio = asyncio.create_task(manda())
    try:
        # si ascolta anche se il browser non dice niente: e' cosi' che ci si accorge che e'
        # stato chiuso, e che una domanda dell'assistente non ha piu' nessuno a rispondere
        while True:
            await socket.receive_text()
    except (WebSocketDisconnect, RuntimeError, KeyError):
        pass
    finally:
        S.listeners.discard(q)
        invio.cancel()
        try:
            await invio
        except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            pass


# interfaccia compilata (montata per ultima: le rotte /api vincono)
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="ui")
else:
    @app.get("/")
    def _senza_ui() -> JSONResponse:
        return JSONResponse({"detail": "web UI not built: cd frontend && npm ci && npm run build"})


# --------------------------------------------------------------------------
# avvio
# --------------------------------------------------------------------------

_bg: dict[str, Any] = {}


def _consenti(host: str) -> None:
    _host_consentiti.update(_LOOPBACK)
    if host not in ("0.0.0.0", "::", ""):
        _host_consentiti.add(host)
    else:
        _host_consentiti.clear()


def serve(store: Store | None = None, host: str = "127.0.0.1", port: int = 8770, browser: bool = True) -> None:
    import uvicorn

    if store is not None:
        attach(store)
    _consenti(host)
    S.porta = port
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}"
    if browser:
        threading.Timer(1.0, lambda: __import__("webbrowser").open(url)).start()
    print(f"pedit {__version__} - {url}  (MCP: {url}/mcp/)")
    uvicorn.run(app, host=host, port=port, log_level="warning")


def background_info() -> dict | None:
    return _bg.get("info")


def serve_background(store: Store, port: int = 8770) -> str:
    """Interfaccia nello stesso processo del server MCP: stesso Store, aggiornamenti dal vivo."""
    import uvicorn

    attach(store)
    if _bg.get("info"):
        return _bg["info"]["url"]
    _consenti("127.0.0.1")
    S.porta = port
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}"
    _bg["info"] = {"url": url}
    _bg["server"] = server
    try:
        import webbrowser

        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    return url


def stop_background() -> bool:
    server = _bg.pop("server", None)
    _bg.pop("info", None)
    if server is None:
        return False
    server.should_exit = True
    return True
