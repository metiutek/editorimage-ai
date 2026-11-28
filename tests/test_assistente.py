"""Assistente e agente oltre il singolo documento: memoria, chat salvata,
domande all'utente, livelli d'accesso, skill e server MCP, look personali, versioni."""

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import Image

from pedit import api, chat, conversazioni, domande, estensioni, finestre, llm, memoria, presets
from pedit import mcp_server as ms
from pedit.store import EditError, Store


@pytest.fixture(autouse=True)
def _reset():
    ms._current[0] = None
    ms._stores.clear()
    yield
    ms._current[0] = None


@pytest.fixture
def client():
    api.S.store = None
    api.S.chat = {}
    api.S.vista = []
    api.S.chat_id = conversazioni.nuovo_id()
    api.S.chat_doc = None
    api.S.turno.clear()
    api.S._cache.clear()
    with TestClient(api.app) as c:
        yield c
    api.S.store = None


def run(fn, **kw):
    res = fn(**kw)
    return asyncio.run(res) if asyncio.iscoroutine(res) else res


# --------------------------------------------------------------------------
# memoria
# --------------------------------------------------------------------------


def test_memory_add_dedupe_forget_and_context():
    assert memoria.contesto() == ""
    assert memoria.ricorda("thumbnails are 1280x720", "preferences")["salvata"]
    assert not memoria.ricorda("thumbnails are 1280x720", "preferences")["salvata"]
    memoria.ricorda("brand font is Inter", "brand")
    memoria.ricorda("no vintage look", "preferences")
    testo = memoria.leggi()
    # la voce nuova finisce sotto la sua sezione, non in fondo al file
    assert testo.index("no vintage look") < testo.index("## brand")
    assert "brand font is Inter" in memoria.contesto() and "# Memoria di pedit" not in memoria.contesto()
    assert memoria.dimentica("VINTAGE")["tolte"] == 1
    assert "vintage" not in memoria.leggi()
    with pytest.raises(ValueError):
        memoria.ricorda("  ")


def test_memory_reaches_project_create_and_mcp_tools(tmp_path):
    assert "memoria" not in run(ms.project_create, width=50, height=50)
    run(ms.remember, note="always export webp", section="export")
    out = run(ms.project_create, width=50, height=50)
    assert "always export webp" in out["memoria"]
    assert "always export webp" in run(ms.memory)["testo"]
    run(ms.forget, match="webp")
    assert "memoria" not in run(ms.project_create, width=50, height=50)


def test_memory_api(client):
    r = client.put("/api/memoria", json={"testo": "# x\n\n## a\n- uno\n"})
    assert r.status_code == 200 and r.json()["voci"] == 1
    assert client.get("/api/memoria").json()["testo"].endswith("- uno\n")


# --------------------------------------------------------------------------
# conversazioni
# --------------------------------------------------------------------------


def test_conversation_archive_saves_lists_and_deletes(tmp_path):
    doc = str(tmp_path / "foto.json")
    stato = {"provider": "anthropic", "messaggi": [
        {"role": "user", "content": [{"type": "image", "source": {}}, {"type": "text", "text": "ciao"}]},
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "..."},
                                          {"type": "text", "text": "fatto"}]}]}
    vista = [{"role": "user", "text": "make it   warmer\nplease"},
             {"role": "assistant", "text": "fatto", "tools": [{"name": "preview"}]}]
    cid = conversazioni.nuovo_id()
    conversazioni.salva(cid, doc, stato, vista)
    # nell'archivio, non accanto al documento
    assert (conversazioni.cartella() / f"{cid}.json").is_file()
    assert not (tmp_path / "foto.chat.json").exists()
    s2, v2, d2 = conversazioni.carica(cid)
    assert v2 == vista and d2 == str(Path(doc).resolve())
    # niente immagini ne' ragionamento su disco
    assert s2["messaggi"][0]["content"][0] == {"type": "text", "text": "(immagine)"}
    assert all(b["type"] != "thinking" for b in s2["messaggi"][1]["content"])
    assert "[strumenti: preview]" in conversazioni.testo(vista)
    [voce] = conversazioni.elenco()
    assert voce["titolo"] == "make it warmer please" and voce["turni"] == 1
    assert conversazioni.ultima_per(doc) == cid
    assert conversazioni.ultima_per(str(tmp_path / "altro.json")) is None
    # una conversazione vuota non lascia file
    conversazioni.salva(cid, doc, {}, [])
    assert conversazioni.elenco() == []
    assert conversazioni.carica(cid) == ({}, [], None)
    with pytest.raises(ValueError):
        conversazioni.carica("../fuori")


def test_old_chat_next_to_the_document_enters_the_archive(tmp_path):
    doc = tmp_path / "vecchio.json"
    (tmp_path / "vecchio.chat.json").write_text(json.dumps({
        "versione": 1, "stato": {"provider": "ollama", "messaggi": []},
        "vista": [{"role": "user", "text": "ciao"}, {"role": "assistant", "text": "ehi", "tools": []}]}),
        encoding="utf-8")
    cid = conversazioni.ultima_per(str(doc))
    assert cid and conversazioni.carica(cid)[1][1]["text"] == "ehi"
    # una volta sola
    assert conversazioni.ultima_per(str(doc)) == cid and len(conversazioni.elenco()) == 1


def test_trimmed_history_starts_with_a_user_message():
    msgs = [{"role": "user", "content": "a"}]
    for i in range(conversazioni.MAX_MESSAGGI):
        msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "x", "input": {}}]})
        msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "ok"}]})
    msgs.append({"role": "user", "content": "b"})
    out = conversazioni.pulisci(msgs)
    assert out[0]["role"] == "user" and not isinstance(out[0]["content"], list)


# --------------------------------------------------------------------------
# domande
# --------------------------------------------------------------------------


def test_questions_validation():
    with pytest.raises(ValueError):
        domande.valida([{"domanda": "x", "opzioni": ["solo una"]}])
    with pytest.raises(ValueError):
        domande.valida([{"domanda": "x", "opzioni": ["a", "b"]}] * 5)
    out = domande.valida({"domande": [{"domanda": "Look?", "opzioni": ["warm", {"etichetta": "cool"}]}]})
    assert out[0]["opzioni"][1]["etichetta"] == "cool" and out[0]["multipla"] is False
    assert domande.approvato({"risposte": {"q": "Yes, export"}})
    assert not domande.approvato({"risposte": {"q": "No, not yet"}})
    assert not domande.approvato({"annullata": True})


def test_ask_user_without_editor_says_so():
    api.S.listeners.clear()
    assert "error" in run(ms.ask_user, domande=[{"domanda": "x", "opzioni": ["a", "b"]}])


def test_question_waits_for_the_browser(client, monkeypatch):
    monkeypatch.setattr(api.S, "loop", None)
    q = object()   # un ascoltatore finto: basta che ci sia un browser
    api.S.listeners.add(q)
    try:
        esito = {}
        th = threading.Thread(target=lambda: esito.update(api.chiedi(
            [{"domanda": "Which look?", "opzioni": ["warm", "cool"]}])))
        th.start()
        for _ in range(100):
            d = client.get("/api/domanda").json()["domanda"]
            if d:
                break
            time.sleep(0.02)
        assert d["domande"][0]["domanda"] == "Which look?"
        assert client.post("/api/domanda/wrong", json={"risposte": {}}).status_code == 404
        client.post(f"/api/domanda/{d['id']}", json={"risposte": {"Which look?": "cool"}})
        th.join(5)
        assert esito == {"risposte": {"Which look?": "cool"}}
        assert client.get("/api/domanda").json()["domanda"] is None
    finally:
        api.S.listeners.discard(q)


def test_export_confirmation_uses_the_questions(client, tmp_path, monkeypatch):
    monkeypatch.setattr(api.S, "loop", None)
    q = object()
    api.S.listeners.add(q)
    try:
        esito = []
        th = threading.Thread(target=lambda: esito.append(api.conferma_export(str(tmp_path / "out.png"))))
        th.start()
        for _ in range(100):
            d = client.get("/api/domanda").json()["domanda"]
            if d:
                break
            time.sleep(0.02)
        assert "out.png" in d["domande"][0]["domanda"]
        client.post(f"/api/domanda/{d['id']}", json={"risposte": {"x": "Yes, export"}})
        th.join(5)
        assert esito == [True]
    finally:
        api.S.listeners.discard(q)


# --------------------------------------------------------------------------
# modello: accesso e sforzo
# --------------------------------------------------------------------------


def test_access_levels_and_claude_code_arguments():
    cfg = llm.carica()
    assert cfg["accesso"] == "editor" and cfg["sforzo"] == ""
    a = llm.argomenti_accesso(cfg)
    assert "--strict-mcp-config" in a and "--permission-mode" not in a
    llm.imposta_accesso("estensioni", ["gmail"])
    a = llm.argomenti_accesso(llm.carica())
    assert "--chrome" in a and a[a.index("--permission-mode") + 1] == "auto"
    assert "mcp__gmail" in a[a.index("--disallowedTools"):]
    llm.imposta_accesso("completo")
    a = llm.argomenti_accesso(llm.carica())
    assert a[a.index("--permission-mode") + 1] == "bypassPermissions"
    with pytest.raises(ValueError):
        llm.imposta_accesso("tutto")


def test_quick_model_and_effort(client):
    llm.imposta("anthropic", chiave="sk-ant-xxxxxxxxxxxx")
    r = client.post("/api/llm/rapido", json={"modello": "claude-fable-5-1", "sforzo": "max"}).json()
    assert r["model"] == "claude-fable-5-1" and r["sforzo"] == "max" and "xhigh" in r["sforzi"]
    assert client.post("/api/llm/rapido", json={"sforzo": "huge"}).status_code == 400
    # un modello compatibile OpenAI non ha lo sforzo
    llm.imposta("ollama", modello="llama")
    assert llm.stato()["sforzi"] == []


# --------------------------------------------------------------------------
# skill e server MCP dell'utente
# --------------------------------------------------------------------------


def _skill(base, nome, desc, corpo="Do it well.", extra=None):
    d = base / nome
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {nome}\ndescription: {desc}\n---\n{corpo}\n", encoding="utf-8")
    for k, v in (extra or {}).items():
        (d / k).write_text(v, encoding="utf-8")


def test_skills_found_loaded_and_contained(tmp_path, monkeypatch):
    home = tmp_path / "claude_home"
    _skill(home / "skills", "brand-kit", "Colors and fonts of the brand", extra={"colors.md": "#ff3366"})
    _skill(tmp_path / "home" / "skills", "brand-kit", "pedit copy wins")
    voci = estensioni.skill()
    assert [s["name"] for s in voci] == ["brand-kit"] and voci[0]["origin"] == "pedit"
    assert "use_skill" in estensioni.indice_skill()
    monkeypatch.setenv("PEDIT_HOME", str(tmp_path / "altro"))
    s = estensioni.usa_skill("brand-kit")
    assert "Do it well." in s["istruzioni"] and s["file"] == ["colors.md"]
    assert estensioni.leggi_file_skill("brand-kit", "colors.md") == "#ff3366"
    with pytest.raises(ValueError):
        estensioni.leggi_file_skill("brand-kit", "../../claude.json")


def test_mcp_servers_from_user_config(tmp_path):
    (tmp_path / "claude.json").write_text(json.dumps({"mcpServers": {
        "pedit": {"command": "x"}, "figma": {"command": "figma-mcp"},
        "spento": {"command": "y", "disabled": True}}}), encoding="utf-8")
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "mcp.json").write_text(json.dumps({"mcpServers": {"locale": {"url": "http://x"}}}),
                                                encoding="utf-8")
    server = estensioni.server_configurati()
    assert set(server) == {"figma", "locale"}
    assert server["locale"]["_origine"] == "pedit"
    llm.imposta_accesso(server_spenti=["figma"])
    assert set(estensioni.server_attivi()) == {"locale"}
    st = estensioni.stato()
    assert {x["name"]: x["on"] for x in st["server"]} == {"figma": False, "locale": True}


def test_extensions_api(client):
    r = client.post("/api/estensioni", json={"accesso": "estensioni"}).json()
    assert r["accesso"] == "estensioni" and r["skill"] == [] and r["server"] == []
    assert client.post("/api/estensioni", json={"accesso": "x"}).status_code == 400


# --------------------------------------------------------------------------
# look personali
# --------------------------------------------------------------------------


def test_user_look_from_layer_then_applied_elsewhere(tmp_path):
    run(ms.project_create, width=60, height=40)
    adj = run(ms.add_adjustment, type="temperature", params={"amount": 0.3})
    run(ms.add_effect, type="vignette", layer=adj["id"], params={"amount": 0.4})
    out = run(ms.create_look, name="My Warm", layer=adj["id"], desc="warm + vignette")
    assert out == {"name": "my_warm", "effects": ["temperature", "vignette"]}
    assert "my_warm: warm + vignette (yours)" in run(ms.list_looks)
    s = Store.create(width=40, height=40)
    s.apply_look("my_warm")
    assert [e.type for e in s.project.layers[-1].effects] == ["temperature", "vignette"]
    run(ms.delete_look, name="my_warm")
    with pytest.raises(EditError):
        s.apply_look("my_warm")


def test_user_look_rules():
    with pytest.raises(ValueError):
        presets.salva("cinematic", [{"type": "contrast"}])
    with pytest.raises(ValueError):
        presets.salva("x", [{"type": "drop_shadow"}])   # uno stile, non un filtro
    with pytest.raises(ValueError):
        presets.salva("x", [])
    with pytest.raises(ValueError):
        presets.elimina("cinematic")
    presets.salva("punch", [{"type": "contrast", "params": {"amount": 0.3}}])
    assert any(x["name"] == "punch" and x.get("user") for x in presets.describe())


def test_looks_api(client):
    client.post("/api/project/create", json={"width": 50, "height": 50})
    lid = client.post("/api/op/add_adjustment", json={"type": "contrast"}).json()["result"]["id"]
    r = client.post("/api/looks", json={"name": "mine", "layer": lid})
    assert r.status_code == 200 and any(x["name"] == "mine" for x in r.json()["looks"])
    assert client.post("/api/looks", json={"name": "bad", "effects": [{"type": "nope"}]}).status_code == 400
    assert not any(x["name"] == "mine" for x in client.delete("/api/looks/mine").json()["looks"])


# --------------------------------------------------------------------------
# versioni
# --------------------------------------------------------------------------


def test_versions_snapshot_compare_restore(store):
    store.add_fill(color="#204080")
    store.snapshot("blue", note="first idea")
    store.add_adjustment(type="invert")
    v = store.snapshots()
    assert v[0]["name"] == "blue" and v[0]["note"] == "first idea"
    c = store.compare_versions("blue")
    assert c["added"] == ["Invert"] or len(c["added"]) == 1
    assert c["pixel_change_pct"] > 10 and not c["same"]
    assert store.compare_versions("blue", "blue")["same"]
    n = len(store.project.layers)
    store.restore_snapshot("blue")
    assert len(store.project.layers) == n - 1
    store.undo()
    assert len(store.project.layers) == n
    with pytest.raises(EditError):
        store.restore_snapshot("nope")
    store.delete_snapshot("blue")
    assert store.snapshots() == []


def test_versions_of_unsaved_document():
    s = Store.create(width=30, height=30)
    s.snapshot("a")
    assert [v["name"] for v in s.snapshots()] == ["a"]


def test_compare_versions_tool_shows_both(tmp_path):
    run(ms.project_create, width=80, height=40, path=str(tmp_path / "d.json"))
    run(ms.snapshot, name="before")
    assert (tmp_path / "d.versions" / "before.json").is_file()
    run(ms.add_adjustment, type="grayscale")
    res = run(ms.compare_versions, a="before", look=True)
    assert isinstance(res[0], Image) and json.loads(res[1])["b"] == "current"


# --------------------------------------------------------------------------
# chat: memoria nel contesto, cronologia salvata, ripresa
# --------------------------------------------------------------------------


def _finto_modello(monkeypatch, risposte):
    """Un servizio compatibile OpenAI finto: ogni richiesta consuma una risposta."""
    richieste = []

    def post(url, chiave, body):
        richieste.append(body)
        yield from risposte.pop(0)

    monkeypatch.setattr(llm, "_post_stream", post)
    return richieste


def _testo(t):
    return [{"choices": [{"delta": {"content": t}, "finish_reason": "stop"}]}]


def _chiamata(nome, args):
    return [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {
        "name": nome, "arguments": json.dumps(args)}}]}, "finish_reason": "tool_calls"}]}]


def test_chat_remembers_and_saves_the_conversation(client, tmp_path, monkeypatch):
    llm.imposta("ollama", modello="m")
    doc = str(tmp_path / "doc.json")
    client.post("/api/project/create", json={"width": 60, "height": 40, "path": doc})
    richieste = _finto_modello(monkeypatch, [
        _chiamata("remember", {"note": "brand color is #ff3366", "section": "brand"}),
        _testo("Saved."),
        _testo("Done."),
    ])
    r = client.post("/api/chat", json={"question": "remember my brand color"})
    eventi = [json.loads(x) for x in r.text.splitlines() if x]
    assert {"type": "tool_done", "name": "remember"} in eventi
    assert "brand color is #ff3366" in memoria.leggi()
    vista = client.get("/api/chat/storia").json()["vista"]
    assert vista[1]["tools"][0] == {"name": "remember", "state": "ok",
                                    "input": {"note": "brand color is #ff3366", "section": "brand"}}
    assert conversazioni.ultima_per(doc) == client.get("/api/chat/storia").json()["id"]

    # secondo turno: la memoria nuova entra nel contesto
    client.post("/api/chat", json={"question": "and now?"})
    ultimo = json.dumps(richieste[-1]["messages"][-1])
    assert "brand color is #ff3366" in ultimo

    # riaprendo il documento la chat torna
    client.post("/api/project/create", json={"width": 10, "height": 10})
    assert client.get("/api/chat/storia").json()["vista"] == []
    client.post("/api/project/open", json={"path": doc})
    vecchia = client.get("/api/chat/storia").json()
    assert len(vecchia["vista"]) == 4

    # una conversazione nuova non cancella quella di prima: resta nell'elenco
    assert client.post("/api/chat/reset", json={}).json()["id"] != vecchia["id"]
    assert client.get("/api/chat/storia").json()["vista"] == []
    elenco = client.get("/api/chat/conversazioni").json()
    assert [c["id"] for c in elenco["conversazioni"]] == [vecchia["id"]]
    assert elenco["conversazioni"][0]["titolo"] == "remember my brand color"
    r = client.post("/api/chat/apri", json={"id": vecchia["id"]})
    assert r.status_code == 200 and len(r.json()["vista"]) == 4
    assert client.post("/api/chat/apri", json={"id": "nessuna"}).status_code == 404
    assert client.delete(f"/api/chat/conversazioni/{vecchia['id']}").json()["conversazioni"] == []
    assert client.get("/api/chat/storia").json()["vista"] == []


def test_chat_of_an_unsaved_photo_survives_a_restart(client, photo, monkeypatch):
    """Una foto aperta non e' mai salvata come documento: la chat resta lo stesso."""
    llm.imposta("ollama", modello="m")
    _finto_modello(monkeypatch, [_testo("Warmer now.")])
    client.post("/api/project/open", json={"path": photo})
    client.post("/api/chat", json={"question": "make it warmer"})
    # editor chiuso e riaperto: sessione vuota
    api.S.store, api.S.chat, api.S.vista = None, {}, []
    client.post("/api/project/open", json={"path": photo})
    vista = client.get("/api/chat/storia").json()["vista"]
    assert [t["text"] for t in vista] == ["make it warmer", "Warmer now."]


def test_chat_switching_is_refused_during_a_turn(client):
    client.post("/api/project/create", json={"width": 10, "height": 10})
    api.S.turno.set()
    try:
        assert client.post("/api/chat/reset", json={}).status_code == 409
        assert client.post("/api/chat", json={"question": "x"}).status_code == 409
        assert client.get("/api/chat/storia").json()["in_corso"]
    finally:
        api.S.turno.clear()


def test_chat_attachments_and_file_browsing(client, tmp_path):
    client.post("/api/project/create", json={"width": 10, "height": 10})
    r = client.post("/api/chat/allegato", files=[("files", ("brief.txt", b"brand: red", "text/plain"))])
    [ref] = r.json()["refs"]
    assert ref["type"] == "file" and ref["name"] == "brief.txt"
    assert Path(ref["path"]).read_bytes() == b"brand: red"
    (tmp_path / "note.txt").write_text("x")
    (tmp_path / "pic.png").write_bytes(b"")
    nomi = lambda r: {e["name"]: e.get("kind") for e in r.json()["entries"] if not e["dir"]}
    assert "note.txt" not in nomi(client.get("/api/browse", params={"path": str(tmp_path)}))
    tutti = nomi(client.get("/api/browse", params={"path": str(tmp_path), "tutti": True}))
    assert tutti["note.txt"] == "file" and tutti["pic.png"] == "image"


def test_system_file_dialog(client, tmp_path, monkeypatch):
    chiamate = []

    def finta(argomenti, timeout):
        chiamate.append(argomenti)
        return ["C:/foto/a.png", "C:/foto/b.png"] if argomenti["multi"] else []

    monkeypatch.setattr(finestre, "_esegui", finta)
    monkeypatch.setattr(finestre, "disponibile", lambda: True)
    r = client.post("/api/dialogo", json={"mode": "import", "folder": str(tmp_path)})
    assert r.json()["paths"] == [str(Path("C:/foto/a.png")), str(Path("C:/foto/b.png"))]
    assert chiamate[0]["cartella"] == str(tmp_path) and chiamate[0]["multi"]
    # annullata: lista vuota
    assert client.post("/api/dialogo", json={"mode": "open"}).json()["paths"] == []
    assert client.post("/api/dialogo", json={"mode": "save", "name": "x.json"}).status_code == 200
    assert chiamate[-1]["estensione"] == ".json"
    assert client.post("/api/dialogo", json={"mode": "boh"}).status_code == 400
    # dove non c'e' la UI ripiega sul selettore del browser
    monkeypatch.setattr(finestre, "disponibile", lambda: False)
    assert client.post("/api/dialogo", json={"mode": "open"}).status_code == 501
    assert client.get("/api/state").json()["dialogo"] is False


def test_file_dialog_script_compiles():
    compile(finestre._SCRIPT, "<dialogo>", "exec")


def test_chat_resumes_as_text_when_model_changes(store, monkeypatch):
    llm.imposta("ollama", modello="m")
    richieste = _finto_modello(monkeypatch, [_testo("ok")])
    stato = {"provider": "anthropic", "messaggi": [{"role": "user", "content": "vecchio"}]}
    list(chat.run(store, stato, "continua", precedente="Utente: rendila calda"))
    assert stato["provider"] == "ollama"
    assert "rendila calda" in json.dumps(richieste[0]["messages"])


def test_chat_tools_include_new_mcp_tools():
    nomi = {t["name"] for t in chat.build_tools()}
    assert {"ask_user", "remember", "snapshot", "compare_versions", "create_look"} <= nomi
    assert "open_ui" not in nomi


def test_instructions_cover_memory_versions_questions():
    for frase in ("MEMORIA FRA I DOCUMENTI", "remember", "snapshot", "create_look", "ask_user"):
        assert frase in ms.ISTRUZIONI
    for nome in ("ask_user", "remember", "snapshot", "restore_snapshot", "create_look"):
        assert nome in ms._FUORI_BATCH
