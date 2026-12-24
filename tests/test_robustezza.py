"""Cio' che si rompeva: cronologia, indici, gruppi; e le scorciatoie del render, che non devono
cambiare un pixel."""

import io
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pedit import api, render
from pedit.store import EditError, Store


@pytest.fixture
def client():
    with TestClient(api.app) as c:
        api.S.store = None
        yield c
        api.S.store = None


def pixel(s, **k):
    return np.asarray(render.render(s.project, s.base_dir, **k)).astype(int)


# --------------------------------------------------------------------------
# store
# --------------------------------------------------------------------------


def test_rejected_edit_keeps_the_redo(store):
    a = store.add_text("a")["id"]
    store.add_text("b")
    store.undo()
    with pytest.raises(EditError):
        store.set_text(a, "x", align="diagonal")
    with pytest.raises(EditError):
        with store.batch():
            store.set_text(a, "z")
            store.set_layer("nope", opacity=1)
    assert store.project.layer(a).text == "a"
    store.redo()
    assert len(store.project.layers) == 2


def test_bad_indexes_are_edit_errors(store):
    p = store.add_paint_layer()["id"]
    store.paint_stroke([[1, 1]], p)
    t = store.add_text("a")["id"]
    store.add_effect("blur", t)
    store.mask_stroke(t, [[5, 5]])
    for f in (lambda: store.move_effect(t, 9, 0), lambda: store.remove_stroke(p, 9),
              lambda: store.remove_mask_stroke(t, 9)):
        with pytest.raises(EditError):
            f()
    assert store.project.layer(t).effects


def test_adjustment_inside_a_group_loses_its_last_effect(store):
    a = store.add_adjustment("contrast")["id"]
    b = store.add_text("x")["id"]
    g = store.group_layers([a, b])["id"]
    store.remove_effect(a, 0)
    assert [c.id for c in store.project.layer(g).children] == [b]


def test_nudge_moves_groups_paint_and_their_masks(store):
    a = store.add_shape("rect", 10, 10, 20, 20)["id"]
    store.set_mask(a, "rect", [10, 10, 10, 10])
    p = store.add_paint_layer()["id"]
    store.paint_stroke([[5, 5], [9, 9]], p)
    g = store.group_layers([a, p])["id"]
    t = store.add_text("x", x=0, y=0)["id"]
    n = len(store._undo)
    out = store.nudge_layers([g, a, t], 7, -3)      # a si muove gia' col gruppo: una volta sola
    ly = store.project.layer(a)
    assert out["moved"] == [g, t] and (ly.x, ly.y) == (17, 7)
    assert ly.mask.box[:2] == [17, 7] and store.project.layer(p).strokes[0].points[0] == [12, 2]
    assert len(store._undo) == n + 1
    # la maschera del livello spostato da solo resta ferma, come con set_transform
    store.nudge_layers(a, 1, 1)
    assert store.project.layer(a).mask.box[:2] == [17, 7]
    with pytest.raises(EditError):
        store.nudge_layers([store.add_fill(color="#ffffff")["id"]], 1, 1)


def test_edits_from_many_threads_all_land(store):
    def lavora():
        for _ in range(15):
            store.add_shape("rect", 0, 0, 5, 5)

    fili = [threading.Thread(target=lavora) for _ in range(6)]
    [f.start() for f in fili]
    [f.join() for f in fili]
    assert len(store.project.layers) == 90 and len(store._undo) == 90


def test_duplicate_with_an_offset_is_one_undo(store):
    a = store.add_shape("rect", x=10, y=20, w=30, h=30)["id"]
    prima = len(store._undo)
    b = store.duplicate_layer(a, dx=12, dy=-4)["id"]
    assert (store.project.layer(b).x, store.project.layer(b).y) == (22, 16)
    assert (store.project.layer(a).x, store.project.layer(a).y) == (10, 20)
    assert len(store._undo) == prima + 1


def test_copy_and_paste_here_and_in_another_document(store, photo, tmp_path):
    foto = store.add_image(path=photo, x=0, y=0)["id"]
    t = store.add_text("ciao", x=5, y=5)["id"]
    dati = store.copy_layers([t, foto])
    assert [x["id"] for x in dati["layers"]] == [foto, t]      # dal basso, comunque li si chieda
    store.remove_layer(foto)
    nuovi = store.paste_layers(dati, dx=10)["pasted"]
    assert store.project.layer(nuovi[0]).x == 10 and len(store.project.assets) == 1
    altro = Store.create(width=400, height=200, path=str(tmp_path / "altrove" / "b.json"))
    altro.paste_layers(dati)
    assert pixel(altro)[60, 120, 0] > 200                       # la foto si vede anche di la'
    for rotto in ({}, {"layers": []}, {"layers": [{"id": "x", "type": "image", "asset": "manca"}]}):
        with pytest.raises((EditError, KeyError)):
            altro.paste_layers(rotto)
    assert len(altro.project.layers) == 2


# --------------------------------------------------------------------------
# render: le memorie fra un'anteprima e l'altra
# --------------------------------------------------------------------------


def test_cached_render_equals_a_cold_one(store, photo):
    foto = store.add_image(path=photo, x=20, y=20)["id"]
    t = store.add_text("Ciao", x=60, y=40, size=50)["id"]
    store.add_effect("drop_shadow", t)
    store.add_adjustment("vibrance", params={"amount": 0.5})
    dip = store.add_paint_layer()["id"]
    passi = [
        lambda: store.paint_stroke([[10, 10], [200, 90]], dip, color="#ff0000", size=12, opacity=0.5),
        lambda: store.paint_stroke([[10, 90], [200, 10]], dip, color="#0000ff", size=20),
        lambda: store.paint_stroke([[150, 60]], dip, size=30, clone=[-100, 0]),
        lambda: store.set_transform(t, x=90, rotation=20),
        lambda: store.set_layer(foto, opacity=0.4),
        lambda: store.set_transform(foto, x=-50),
        lambda: store.group_layers([foto, t]),
        lambda: store.undo(),
        lambda: store.set_mask(t, "ellipse", [60, 40, 100, 60], feather=8),
        lambda: store.set_layer(t, blend="multiply"),
    ]
    for i, passo in enumerate(passi):
        passo()
        caldo = [pixel(store), pixel(store, scale=0.5)]
        render.svuota_memoria()
        freddo = [pixel(store), pixel(store, scale=0.5)]
        assert all(np.abs(a - b).max() <= 1 for a, b in zip(caldo, freddo)), f"step {i}"


def test_replaced_file_is_seen(store, tmp_path):
    f = tmp_path / "x.png"
    Image.new("RGB", (400, 200), "#ff0000").save(f)
    store.add_image(path=str(f))
    assert pixel(store)[5, 5, 0] == 255
    time.sleep(0.02)
    Image.new("RGB", (401, 200), "#0000ff").save(f)
    assert pixel(store)[5, 5, 2] == 255


def test_shadow_thrown_off_canvas(store):
    t = store.add_shape("rect", 10, 10, 50, 50, fill="#ff0000")["id"]
    store.add_effect("drop_shadow", t, {"dx": 450, "dy": 0})
    assert tuple(pixel(store)[20, 20][:3]) == (255, 0, 0)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------


def _doc(client):
    client.post("/api/project/create", json={"width": 200, "height": 100})
    a = client.post("/api/op/add_shape", json={"x": 20, "y": 10, "w": 40, "h": 30, "fill": "#ff0000"}).json()
    return a["result"]["id"]


def test_batch_is_one_undo_or_nothing(client):
    a = _doc(client)
    r = client.post("/api/batch", json={"ops": [{"op": "duplicate_layer", "args": {"layer": a}},
                                                {"op": "nudge_layers", "args": {"layers": [a], "dx": 5}}]})
    assert r.status_code == 200 and len(r.json()["project"]["layers"]) == 2 and len(r.json()["result"]) == 2
    assert len(client.post("/api/op/undo", json={}).json()["project"]["layers"]) == 1
    for ops in ([{"op": "remove_layer", "args": {"layer": a}}, {"op": "remove_layer", "args": {"layer": "x"}}],
                [{"op": "undo"}], [{"op": "add_text", "args": {"boh": 1}}], []):
        assert client.post("/api/batch", json={"ops": ops}).status_code == 400
    assert len(client.get("/api/project").json()["project"]["layers"]) == 1


def test_drag_images_background_and_ghost(client):
    a = _doc(client)
    sfondo = client.get("/api/render", params={"w": 200, "skip": a})
    img = Image.open(io.BytesIO(sfondo.content)).convert("RGB")
    assert img.getpixel((30, 20)) == (255, 255, 255)
    g = client.get("/api/ghost", params={"ids": a, "w": 200})
    x, y, w, h = (float(v) for v in g.headers["x-pedit-box"].split(","))
    assert abs(x - 20) <= 1 and abs(y - 10) <= 1 and Image.open(io.BytesIO(g.content)).size == (w, h)
    # dentro un gruppo: si toglie solo lui
    b = client.post("/api/op/add_shape", json={"x": 100, "y": 10, "w": 40, "h": 30, "fill": "#0000ff"}).json()
    client.post("/api/op/group_layers", json={"layers": [a, b["result"]["id"]]})
    img = Image.open(io.BytesIO(client.get("/api/render", params={"w": 200, "skip": a}).content)).convert("RGB")
    assert img.getpixel((30, 20)) == (255, 255, 255) and img.getpixel((110, 20)) == (0, 0, 255)
    client.post("/api/op/set_layer", json={"layer": a, "visible": False})
    assert client.get("/api/ghost", params={"ids": "nope"}).status_code == 400


def test_fast_preview_same_pixels(client):
    _doc(client)
    veloce = client.get("/api/render", params={"w": 200, "fast": True})
    lento = client.get("/api/render", params={"w": 200})
    assert veloce.headers["content-type"] == "image/bmp" and lento.headers["content-type"] == "image/png"
    a, b = (np.asarray(Image.open(io.BytesIO(x.content)).convert("RGB")) for x in (veloce, lento))
    assert (a == b).all()


def test_only_the_changed_layer_gets_a_new_thumbnail(client):
    a = _doc(client)
    b = client.post("/api/op/add_text", json={"text": "x"}).json()["result"]["id"]
    rev = {x["id"]: x["rev"] for x in client.get("/api/project").json()["project"]["layers"]}
    dopo = client.post("/api/op/set_text", json={"layer": b, "text": "y"}).json()["project"]["layers"]
    nuove = {x["id"]: x["rev"] for x in dopo}
    assert nuove[a] == rev[a] and nuove[b] != rev[b]
    r = client.get(f"/api/layer/{a}/thumb", params={"rev": rev[a]})
    assert "immutable" in r.headers["cache-control"]
    assert client.get(f"/api/layer/{a}/thumb", params={"rev": "vecchia"}).headers["cache-control"] == "no-store"


def test_closed_browser_is_noticed(client):
    _doc(client)
    with client.websocket_connect("/ws"):
        t0 = time.time()
        while not api.S.listeners and time.time() - t0 < 5:
            time.sleep(0.02)
        assert len(api.S.listeners) == 1
    t0 = time.time()
    while api.S.listeners and time.time() - t0 < 5:
        time.sleep(0.02)
    assert not api.S.listeners
