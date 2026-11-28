"""Le conversazioni con l'assistente: un archivio, come la cronologia di una chat.

Uscire dalla chat, chiudere l'editor o aprire un'altra foto non deve far perdere
quello che si e' detto. Ogni conversazione e' un file in ``~/.pedit/chat/``
(``PEDIT_HOME``), anche per un documento mai salvato: "nuova conversazione"
archivia quella di prima invece di cancellarla, e la si riapre dall'elenco.

Ogni file tiene:

- ``documento``: il file a cui la conversazione appartiene (il ``.json`` del
  documento o la foto aperta): riaprendolo torna l'ultima conversazione su di lui;
- ``vista``: i turni come li mostra la chat (testo, passi, errori);
- ``stato``: quello che serve al modello per riprendere — la cronologia dei
  modelli via API, l'id della sessione di Claude Code (``--resume``).

La cronologia su disco e' ripulita: niente immagini (pesano e si rigenerano
con preview), niente blocchi di ragionamento (valgono solo nella
conversazione che li ha prodotti), solo gli ultimi messaggi. Se il modello non
puo' riprendere la cronologia, la ``vista`` diventa testo di contesto
(``testo``): il contesto non riparte mai vuoto.

Le versioni di prima salvavano la chat accanto al documento
(``<documento>.chat.json``): quel file entra nell'archivio la prima volta che il
documento si riapre.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

MAX_MESSAGGI = 80
MAX_TURNI = 300
MAX_ELENCO = 200
_VERSIONE = 2


def _blocco(b: Any) -> dict | None:
    """Un blocco di contenuto in forma JSON, o None se non va salvato."""
    if not isinstance(b, dict):
        tipo = getattr(b, "type", None)
        if tipo == "text":
            return {"type": "text", "text": b.text}
        if tipo == "tool_use":
            return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
        return None   # ragionamento, blocchi dei server: non si rimandano
    tipo = b.get("type")
    if tipo in ("image", "document"):
        return {"type": "text", "text": "(immagine)" if tipo == "image" else "(documento)"}
    if tipo == "image_url":
        return {"type": "text", "text": "(immagine)"}
    if tipo in ("thinking", "redacted_thinking"):
        return None
    if tipo == "tool_result":
        c = b.get("content")
        if isinstance(c, list):
            c = "\n".join(x.get("text", "(immagine)") if isinstance(x, dict) else str(x) for x in c)
        out = {"type": "tool_result", "tool_use_id": b.get("tool_use_id"), "content": str(c or "")}
        if b.get("is_error"):
            out["is_error"] = True
        return out
    return json.loads(json.dumps(b, default=str))


def _messaggio(m: dict) -> dict:
    c = m.get("content")
    if isinstance(c, list):
        blocchi = [x for x in (_blocco(b) for b in c) if x is not None]
        if not blocchi:
            blocchi = [{"type": "text", "text": "…"}]
        return {**{k: v for k, v in m.items() if k != "content"}, "content": blocchi}
    return json.loads(json.dumps(m, default=str))


def _inizio_valido(m: dict) -> bool:
    """Un messaggio da cui una cronologia puo' cominciare: l'utente che scrive,
    non il risultato di uno strumento chiesto in un messaggio tagliato via."""
    if m.get("role") != "user":
        return False
    c = m.get("content")
    return not (isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                            for b in c))


def pulisci(messaggi: list) -> list[dict]:
    msgs = [_messaggio(m) for m in messaggi]
    if len(msgs) > MAX_MESSAGGI:
        da = len(msgs) - MAX_MESSAGGI
        while da < len(msgs) and not _inizio_valido(msgs[da]):
            da += 1
        msgs = msgs[da:]
    return msgs


def cartella() -> Path:
    base = Path(os.environ.get("PEDIT_HOME") or (Path.home() / ".pedit"))
    return base / "chat"


def nuovo_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def _file(cid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid or ""):
        raise ValueError(f"invalid conversation id: {cid!r}")
    return cartella() / f"{cid}.json"


def _chiave(documento: str | None) -> str | None:
    """Lo stesso file scritto in due modi (maiuscole, barre su Windows) e' uno."""
    if not documento:
        return None
    try:
        return os.path.normcase(str(Path(documento).resolve()))
    except OSError:
        return os.path.normcase(documento)


def titolo(vista: list[dict]) -> str:
    for t in vista:
        if t.get("role") == "user" and (t.get("text") or "").strip():
            riga = " ".join(t["text"].split())
            return riga if len(riga) <= 60 else riga[:59].rstrip() + "…"
    return "New conversation"


def salva(cid: str, documento: str | None, stato: dict, vista: list[dict]) -> None:
    """Scrive la conversazione; una conversazione vuota non lascia file."""
    f = _file(cid)
    if not vista and not stato.get("messaggi") and not stato.get("sessione"):
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    creata = time.time()
    if f.is_file():
        try:
            creata = json.loads(f.read_text(encoding="utf-8")).get("creata", creata)
        except (OSError, ValueError):
            pass
    dati = {"versione": _VERSIONE, "id": cid, "titolo": titolo(vista),
            "documento": str(Path(documento).resolve()) if documento else None,
            "creata": creata, "aggiornata": time.time(),
            "stato": {**{k: v for k, v in stato.items() if k != "messaggi"},
                      "messaggi": pulisci(stato.get("messaggi") or [])},
            "vista": vista[-MAX_TURNI:]}
    tmp = f.with_name(f"~{uuid.uuid4().hex[:6]}_{f.name}")
    tmp.write_text(json.dumps(dati, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, f)


def _leggi(f: Path) -> dict | None:
    try:
        dati = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dati if isinstance(dati, dict) else None


def carica(cid: str) -> tuple[dict, list[dict], str | None]:
    """(stato, vista, documento) di una conversazione; vuota se non c'e'."""
    dati = _leggi(_file(cid)) or {}
    stato = dati.get("stato") if isinstance(dati.get("stato"), dict) else {}
    vista = dati.get("vista") if isinstance(dati.get("vista"), list) else []
    return stato, vista, dati.get("documento")


def elimina(cid: str) -> bool:
    f = _file(cid)
    if not f.is_file():
        return False
    f.unlink()
    return True


def elenco(limite: int = MAX_ELENCO) -> list[dict]:
    """Le conversazioni dalla piu' recente: id, titolo, documento, data, turni."""
    d = cartella()
    if not d.is_dir():
        return []
    files = sorted((f for f in d.glob("*.json") if not f.name.startswith("~")),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    out = []
    for f in files[:limite]:
        dati = _leggi(f)
        if dati is None:
            continue
        vista = dati.get("vista") if isinstance(dati.get("vista"), list) else []
        out.append({"id": f.stem, "titolo": dati.get("titolo") or titolo(vista),
                    "documento": dati.get("documento"),
                    "aggiornata": dati.get("aggiornata") or f.stat().st_mtime,
                    "turni": sum(1 for t in vista if t.get("role") == "user")})
    return out


def ultima_per(documento: str | None) -> str | None:
    """L'ultima conversazione su questo documento (o foto), se c'e'.

    Una chat salvata dalle versioni di prima accanto al documento entra qui
    nell'archivio (il vecchio file resta dov'e')."""
    k = _chiave(documento)
    if k is None:
        return None
    for c in elenco(limite=10_000):
        if _chiave(c["documento"]) == k:
            return c["id"]
    vecchio = Path(documento).with_name(f"{Path(documento).stem}.chat.json")
    dati = _leggi(vecchio) if vecchio.is_file() else None
    if dati:
        stato = dati.get("stato") if isinstance(dati.get("stato"), dict) else {}
        vista = dati.get("vista") if isinstance(dati.get("vista"), list) else []
        if vista or stato.get("messaggi") or stato.get("sessione"):
            cid = nuovo_id()
            salva(cid, documento, stato, vista)
            return cid
    return None


def testo(vista: list[dict], limite: int = 8000) -> str:
    """La conversazione in parole, dalla fine: contesto per un modello che non
    puo' riprendere la cronologia vera."""
    righe: list[str] = []
    for t in vista:
        if t.get("role") == "user":
            righe.append(f"Utente: {t.get('text', '')}")
        else:
            passi = ", ".join(x.get("name", "") for x in t.get("tools") or [])
            riga = f"Assistente: {t.get('text', '')}".rstrip()
            if passi:
                riga += f" [strumenti: {passi}]"
            righe.append(riga)
    out, tot = [], 0
    for r in reversed(righe):
        r = r[:1500]
        if tot + len(r) > limite:
            break
        out.append(r)
        tot += len(r)
    return "\n".join(reversed(out))
