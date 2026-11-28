"""Pixel art: griglia di celle come testo, render netto, strumenti MCP."""

import asyncio

import pytest
from conftest import px

from pedit import mcp_server as ms
from pedit import render
from pedit.model import Project
from pedit.store import EditError, Store

SPRITE = ["..kk..",
          ".kyyk.",
          "kyrryk",
          ".kyyk.",
          "..kk.."]
PAL = {"k": "#000000", "y": "#ffcc00", "r": "red"}


@pytest.fixture
def s(tmp_path):
    return Store.create(name="p", width=120, height=100, background="#ffffff", path=str(tmp_path / "p.json"))


def _centro(v, i, j):
    """Pixel del documento al centro della cella (i, j) del livello."""
    x, y = v["box"][0], v["box"][1]
    return int(x + (i + 0.5) * v["cell"]), int(y + (j + 0.5) * v["cell"])


def test_rows_and_palette_draw_crisp_cells(s):
    v = s.add_pixel_layer(rows=SPRITE, palette=PAL, cell=10, x=0, y=0)
    assert v["type"] == "pixel" and v["grid"] == [6, 5] and v["box"] == [0, 0, 60, 50]
    # i caratteri scelti restano quelli: rileggendo si ritrova la stessa ASCII art
    assert s.pixel_read()["rows"] == SPRITE
    assert v["palette"] == {"k": "#000000", "y": "#ffcc00", "r": "#ff0000"}
    img = render.render(s.project)
    assert px(img, *_centro(v, 2, 2))[:3] == (255, 0, 0)
    assert px(img, *_centro(v, 1, 2))[:3] == (255, 204, 0)
    # cella vuota: si vede lo sfondo
    assert px(img, *_centro(v, 0, 0))[:3] == (255, 255, 255)
    # bordi netti: l'ultimo pixel della cella e' ancora del suo colore, il primo dopo no
    assert px(img, 29, 25)[:3] == (255, 0, 0) and px(img, 30, 25)[:3] == (255, 0, 0)
    assert px(img, 40, 25)[:3] == (255, 204, 0)
    assert px(img, 9, 25)[:3] == (0, 0, 0) and px(img, 10, 25)[:3] == (255, 204, 0)


def test_default_cell_fits_canvas_and_centers(s):
    v = s.add_pixel_layer(width=16, height=8)
    assert v["cell"] == 7 and v["box"] == [4, 22, 112, 56]


def test_pixel_draw_over_and_outside(s):
    s.add_pixel_layer(width=8, height=4, cell=4)
    s.pixel_paint(color="#00ff00", rect=[0, 0, 8, 4])
    out = s.pixel_draw(["a.a", "aaa"], x=6, y=2, palette={"a": "#0000ff"}, over=True)
    assert out["outside"] == 2  # la colonna 8 non c'e'
    rows = s.pixel_read()["rows"]
    g, b = "a", "b"  # verde ha preso 'a', il blu 'a' del blocco diventa un carattere nuovo
    assert s.pixel_read()["palette"] == {"a": "#00ff00", "b": "#0000ff"}
    assert rows[2] == g * 6 + b + g  # over: la cella vuota del blocco lascia il verde
    assert rows[3] == g * 6 + b + b
    s.pixel_draw(["...."], x=0, y=0)
    assert s.pixel_read()["rows"][0] == "...." + g * 4


def test_pixel_paint_shapes(s):
    s.add_pixel_layer(width=10, height=10, cell=5)
    s.pixel_paint(color="#000", line=[[0, 0], [9, 3]])
    rows = s.pixel_read()["rows"]
    assert rows[0][0] == "a" and rows[3][9] == "a"
    # la linea non ha buchi: una cella per colonna
    assert sum(r.count("a") for r in rows) == 10
    s.pixel_paint(color="#fff", rect=[2, 5, 4, 3], filled=False)
    r = s.pixel_read(box=[2, 5, 4, 3])["rows"]
    assert r == ["bbbb", "b..b", "bbbb"]
    # secchiello: riempie solo il buco chiuso
    s.pixel_paint(color="red", flood=[3, 6])
    assert s.pixel_read(box=[2, 5, 4, 3])["rows"][1] == "bccb"
    # sostituzione di un colore e cancellazione
    s.pixel_paint(color="#00f", replace="#ffffff")
    assert "b" not in s.pixel_read()["used"]
    s.pixel_paint(color="transparent", cells=[[0, 0]])
    assert s.pixel_read()["rows"][0][0] == "."
    e = s.pixel_paint(color="#ff0", ellipse=[0, 0, 5, 5], filled=False)
    assert e["changed"] > 0 and s.pixel_read(box=[2, 2, 1, 1])["rows"] == ["."]


def test_set_pixels_resize_palette_and_undo(s):
    v = s.add_pixel_layer(rows=SPRITE, palette=PAL, cell=10, x=0, y=0)
    s.set_pixels(v["id"], width=8, anchor="center")
    assert s.pixel_read()["rows"][2] == ".kyrryk."
    # cambiare un colore della tavolozza ricolora tutte le sue celle
    s.set_pixels(v["id"], palette={"r": "#00ff00"})
    img = render.render(s.project)
    nv = s.layer_view(s.project.layer(v["id"]))
    assert px(img, *_centro(nv, 3, 2))[:3] == (0, 255, 0)
    s.set_pixels(v["id"], palette={"r": None})
    assert "r" not in s.pixel_read()["palette"] and s.pixel_read()["rows"][2] == ".ky..yk."
    s.undo()
    assert s.pixel_read()["rows"][2] == ".kyrryk."
    s.set_pixels(v["id"], clear=True)
    assert s.pixel_read()["used"] == {}
    s.undo()
    # il documento si salva e si riapre uguale
    s.save()
    again = Store.open(s.path)
    assert again.pixel_read()["rows"][2] == ".kyrryk."


def test_errors_are_clear(s):
    with pytest.raises(EditError, match="add_pixel_layer"):
        s.pixel_paint(color="#000", cells=[[0, 0]])
    s.add_pixel_layer(width=4, height=4)
    with pytest.raises(EditError, match="not in the palette"):
        s.pixel_draw(["zz"])
    with pytest.raises(EditError, match="not in the palette"):
        s.pixel_paint(color="q", cells=[[0, 0]])
    with pytest.raises(EditError, match="cells per side"):
        s.add_pixel_layer(width=0, height=4)
    sh = s.add_shape()
    with pytest.raises(EditError, match="pixel layer"):
        s.pixel_paint(layer=sh["id"], color="#000", cells=[[0, 0]])
    # un errore non lascia modifiche a meta' ne' voci di undo in piu'
    n = len(s._undo)
    with pytest.raises(EditError):
        s.pixel_paint(color="#000", cells=[[0, 0]], flood=[99, 99])
    assert len(s._undo) == n


def test_pixelate_from_a_layer(s, photo):
    img = s.add_image(path=photo, fit="none", x=0, y=0, scale=0.5)
    v = s.add_pixel_layer(source=img["id"], width=12, colors=4)
    assert v["grid"] == [12, 6] and len(v["palette"]) <= 4
    assert v["box"] == [0, 0, 120, 60] and v["filled"] == 72


def test_transform_and_rasterize(s):
    v = s.add_pixel_layer(rows=SPRITE, palette=PAL, cell=4, x=10, y=10)
    s.set_transform(v["id"], x=20, scale=2)
    nv = s.layer_view(s.project.layer(v["id"]))
    assert nv["box"] == [20, 10, 48, 40]
    img = render.render(s.project)
    assert px(img, *_centro(nv | {"cell": 8}, 2, 2))[:3] == (255, 0, 0)
    r = s.rasterize_layer(v["id"])
    assert r["type"] == "image"


def test_old_documents_without_pixels_still_open():
    p = Project.from_obj({"layers": [{"id": "L1", "type": "shape", "shape": {"w": 10, "h": 10}}]})
    assert p.layers[0].pixels is None


def run(fn, **kw):
    res = fn(**kw)
    return asyncio.run(res) if asyncio.iscoroutine(res) else res


def test_mcp_pixel_tools(tmp_path):
    ms._current[0] = None
    ms._stores.clear()
    run(ms.project_create, width=64, height=64)
    v = run(ms.add_pixel_layer, width=8, height=8, rows=SPRITE, palette=PAL)
    run(ms.pixel_paint, color="#29adff", rect=[0, 6, 8, 2])
    run(ms.pixel_draw, rows=["w"], x=7, y=0, palette={"w": "#fff"})
    out = run(ms.batch, ops=[{"tool": "pixel_paint", "args": {"color": "k", "cells": [[0, 0]]}},
                             {"tool": "set_pixels", "args": {"palette": {"y": "#ff77a8"}}}])
    assert out["done"] == 2
    lettura = run(ms.pixel_read, layer=v["id"])
    assert lettura["rows"][0] == "k.kk...w" and lettura["palette"]["y"] == "#ff77a8"
    img = run(ms.preview, layer=v["id"], grid=True, width=256)
    assert "64x64" in img[1]
    img = run(ms.preview, layer=v["id"], grid=True, box=[0, 0, 32, 32], width=256)
    assert img[0].data
    for frase in ("add_pixel_layer", "pixel_draw", "pixel_paint", "pixel_read", "CELLE"):
        assert frase in ms.ISTRUZIONI
    ms._current[0] = None


def test_ui_operations(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from pedit import api
    monkeypatch.setattr(api.S, "store", Store.create(width=64, height=64, path=str(tmp_path / "d.json")))
    c = TestClient(api.app)
    r = c.post("/api/op/add_pixel_layer", json={})
    assert r.status_code == 200, r.text
    lid = r.json()["result"]["id"]
    # il pennello della UI manda le celle della pennellata come polilinea
    r = c.post("/api/op/pixel_paint", json={"layer": lid, "line": [[0, 0], [3, 3]], "color": "#ff3366"})
    assert r.status_code == 200 and r.json()["result"]["changed"] == 4, r.text
    r = c.post("/api/op/set_pixels", json={"layer": lid, "palette": {"a": "#00ff00"}})
    lay = next(ly for ly in r.json()["project"]["layers"] if ly["id"] == lid)
    assert lay["grid"] == [32, 32] and lay["palette"] == {"a": "#00ff00"}
