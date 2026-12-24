"""Codex CLI come motore dell'assistente: un eseguibile finto che parla come lui."""

import json
import sys
import time

import pytest

from pedit import llm

FINTO = r'''
import json, sys, os, time
args = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["FINTO_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "prompt": prompt, "cwd": os.getcwd()}) + "\n")
def ev(**k): print(json.dumps(k), flush=True)
modo = os.environ.get("FINTO_MODO", "")
if modo == "persa" and "resume" in args:
    sys.stderr.write("Error: no rollout found for thread id\n"); sys.exit(1)
if modo == "rumore":
    sys.stderr.write("x" * 300000); sys.stderr.flush()
if modo == "muto":
    sys.stderr.write("not logged in\n"); sys.exit(1)
ev(type="thread.started", thread_id="T1")
ev(type="turn.started")
if modo == "lento":
    time.sleep(60)
if modo == "limite":
    ev(type="error", message="Reconnecting... 1/5")
    ev(type="turn.failed", error={"message": json.dumps({"error": {"message": "usage limit"}})}); sys.exit(1)
ev(type="item.completed", item={"type": "agent_message", "text": "guardo"})
ev(type="item.started", item={"type": "tool_call", "tool": "exec"})
m = {"type": "mcp_tool_call", "server": "pedit", "tool": "add_text", "arguments": {"text": "a"}}
ev(type="item.started", item={**m, "status": "in_progress"})
ev(type="item.completed", item={**m, "status": "completed", "result": {"content": []}})
ev(type="item.started", item={**m, "tool": "preview", "status": "in_progress"})
ev(type="item.completed", item={**m, "tool": "preview", "status": "failed", "error": {"message": "boom"}})
ev(type="item.completed", item={"type": "agent_message", "text": "fatto"})
ev(type="turn.completed", usage={})
'''


@pytest.fixture
def finto(tmp_path, monkeypatch):
    script = tmp_path / "codex.py"
    script.write_text(FINTO, encoding="utf-8")
    log = tmp_path / "log.jsonl"
    monkeypatch.setenv("PEDIT_CODEX", str(script))
    monkeypatch.setenv("FINTO_LOG", str(log))
    monkeypatch.setattr(llm, "_comando_codex", lambda exe: [sys.executable, exe])
    llm.imposta("codex")
    return lambda: [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]


def turno(stato, testo="ciao", fermo=lambda: False, immagini=()):
    p, cfg = llm.attivo()
    contenuto = [*({"type": "image", "path": x} for x in immagini), {"type": "text", "text": testo}]
    return list(llm.run_codex(p, cfg, stato, contenuto, "http://127.0.0.1:1/mcp/", None, fermo))


def test_codex_turn_then_resume(finto):
    stato = {}
    ev = turno(stato, "più luce", immagini=["C:/foto con spazi/a.png"])
    assert [e["type"] for e in ev] == ["thinking", "text", "tool", "tool_done", "tool", "tool_error", "text", "done"]
    assert ev[2] == {"type": "tool", "name": "add_text", "input": {"text": "a"}}
    assert ev[5]["message"] == "boom" and ev[6]["text"] == "\n\nfatto"
    assert stato["sessione"] == "T1"
    turno(stato, "ancora")
    primo, secondo = finto()
    assert "review_image" in primo["prompt"] and "più luce" in primo["prompt"]
    assert "--image=C:/foto con spazi/a.png" in primo["args"]
    # le regole una volta sola: la sessione ripresa le ha gia'
    assert secondo["prompt"] == "ancora" and secondo["args"][-3:] == ["resume", "T1", "-"]
    llm.imposta_accesso("estensioni")
    turno(stato, "e ora?")
    assert "skill" in finto()[2]["prompt"]


def test_codex_access_levels(finto, tmp_path):
    a = llm.argomenti_accesso_codex(llm.carica())
    assert "--ignore-user-config" in a and a[a.index("-s") + 1] == "read-only"
    casa = tmp_path / "codex_home"
    casa.mkdir()
    (casa / "config.toml").write_text('[mcp_servers.blender]\ncommand = "x"\n', encoding="utf-8")
    llm.imposta_accesso("estensioni", ["blender", "figma"])
    a = llm.argomenti_accesso_codex(llm.carica())
    assert a == ["-c", "mcp_servers.blender.enabled=false", "--approve-for-me"]
    llm.imposta_accesso("completo")
    assert "--dangerously-bypass-approvals-and-sandbox" in llm.argomenti_accesso_codex(llm.carica())


def test_codex_models_effort_and_missing_program(finto, tmp_path, monkeypatch):
    (tmp_path / "codex_home").mkdir()
    (tmp_path / "codex_home" / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-a", "visibility": "list"}, {"slug": "gpt-b", "visibility": "hide"}]}), encoding="utf-8")
    st = llm.imposta_rapido("gpt-a", "high")
    assert st["ok"] and st["modelli"] == ["", "gpt-a"] and "high" in st["sforzi"]
    turno({})
    args = finto()[0]["args"]
    assert args[args.index("-m") + 1] == "gpt-a" and args[args.index("--effort") + 1] == "high"
    llm.imposta("codex", modello="x & calc")
    assert "invalid model" in turno({})[0]["message"]
    monkeypatch.delenv("PEDIT_CODEX")
    monkeypatch.setattr(llm.shutil, "which", lambda *a, **k: None)
    assert "codex login" in llm.stato()["motivo"]


def test_codex_failures_are_explained(finto, monkeypatch):
    monkeypatch.setenv("FINTO_MODO", "persa")
    stato = {"sessione": "vecchia"}
    assert "send the message again" in turno(stato)[-1]["message"] and stato["sessione"] is None
    monkeypatch.setenv("FINTO_MODO", "limite")
    assert [e.get("message") for e in turno({}) if e["type"] == "error"] == ["usage limit"]
    monkeypatch.setenv("FINTO_MODO", "muto")
    assert "not logged in" in turno({})[-1]["message"]


def test_noisy_stderr_does_not_block_and_stop_works(finto, monkeypatch):
    monkeypatch.setenv("FINTO_MODO", "rumore")
    assert turno({})[-1]["type"] == "done"
    monkeypatch.setenv("FINTO_MODO", "lento")
    t0 = time.time()
    ev = turno({}, fermo=lambda: time.time() - t0 > 1.5)
    assert ev[-1] == {"type": "stopped"} and time.time() - t0 < 20


def test_npm_shim_runs_node_directly(tmp_path, monkeypatch):
    js = tmp_path / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    js.parent.mkdir(parents=True)
    js.write_text("", encoding="utf-8")
    monkeypatch.setattr(llm.shutil, "which", lambda n, path=None: "node")
    assert llm._comando_codex(str(tmp_path / "codex.cmd")) == ["node", str(js)]
    assert llm._comando_codex("/usr/bin/codex") == ["/usr/bin/codex"]
