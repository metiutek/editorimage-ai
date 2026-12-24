// Assistente: chiede in parole, lavora con le stesse operazioni dei pulsanti.
import { useEffect, useRef, useState } from 'react'
import { api, carica, chatStream, fileDalBrowser, scegliFile } from './api.js'
import { Modal } from './Dialogs.jsx'
import Icon from './Icons.jsx'
import { cartellaDi, daVista, nomeFile, nomeRif, quando, trovaMenzione } from './util.js'

const LIVELLI = [
  { id: 'editor', nome: 'Only the editor',
    desc: 'pedit tools, plus reading files, web pages and web search.' },
  { id: 'estensioni', nome: 'Editor + my skills and MCP servers',
    desc: 'Your skills, MCP servers, plugins and Chrome. With Claude Code or Codex, safe actions run on their own and risky ones are refused.' },
  { id: 'completo', nome: 'Full access to this computer',
    desc: 'Claude Code or Codex with no permission prompts: commands, files, computer and browser control. Only if you trust what you ask it.' },
]

// A cosa arriva l'assistente oltre all'editor (llm.ACCESSI): con Claude Code e Codex
// decide le opzioni con cui parte, con i modelli via API pedit collega i server
// MCP locali e passa le skill (estensioni.py).
const AGENTI = { claude_code: 'Claude Code', codex: 'Codex' }

function Accesso({ agente }) {
  const [st, setSt] = useState(null)
  const [err, setErr] = useState('')
  const [collegando, setCollegando] = useState(false)
  useEffect(() => { api('/api/estensioni').then(setSt).catch(e => setErr(e.message)) }, [])
  if (!st) return err ? <p className="warn">{err}</p> : null
  const imposta = body => api('/api/estensioni', { body }).then(setSt).catch(e => setErr(e.message))
  const server = Array.isArray(st.server) ? st.server : []
  const skill = Array.isArray(st.skill) ? st.skill : []
  const spenti = server.filter(x => !x.on).map(x => x.name)
  const commuta = nome => imposta({ server_spenti: spenti.includes(nome) ? spenti.filter(n => n !== nome) : [...spenti, nome] })
  const collega = async () => {
    setCollegando(true)
    try { setSt(await api('/api/estensioni/collega', { body: {} })) } catch (e) { setErr(e.message) } finally { setCollegando(false) }
  }
  return (
    <div className="accesso">
      <h5>What the assistant can use</h5>
      {LIVELLI.map(l => (
        <button key={l.id} className={'opzione' + (st.accesso === l.id ? ' on' : '')} onClick={() => imposta({ accesso: l.id })}>
          <span className="spunta" /><span className="otesto"><b>{l.nome}</b><small>{l.desc}</small></span>
        </button>))}
      {st.accesso === 'completo' && <p className="warn">
        The assistant can run commands and change files anywhere on this computer without asking.
        {!agente && ' This level needs Claude Code or Codex as the model: API models get skills and MCP servers only.'}</p>}
      {st.accesso !== 'editor' && <>
        <p className="hint">{skill.length} skills{skill.length ? `: ${skill.slice(0, 12).map(x => x.name).join(', ')}${skill.length > 12 ? '…' : ''}` : ''}</p>
        {server.map(x => (
          <label key={x.name} className="serverriga" title={x.errore || ''}>
            <input type="checkbox" checked={x.on} onChange={() => commuta(x.name)} />
            <span className={'dot' + (x.ok ? ' ok' : '')} /><span className="grow">{x.name}</span>
            <small>{x.ok ? `${x.strumenti} tools` : x.errore ? 'not connected' : x.origin}</small>
          </label>))}
        {agente
          ? <p className="hint">{agente === 'codex' ? 'Codex loads the MCP servers and skills of its own configuration. A server switched off here is left out there too, if it has the same name.'
            : 'Claude Code loads these itself, together with your claude.ai connectors and Chrome.'}</p>
          : <div className="row"><button disabled={collegando} onClick={collega}>{collegando ? 'Connecting…' : 'Connect MCP servers now'}</button></div>}
      </>}
      {err && <p className="warn">{err}</p>}
    </div>
  )
}

function Settings({ llm, onSaved }) {
  const [pid, setPid] = useState(llm?.provider || 'claude_code')
  const p = llm?.providers?.find(x => x.id === pid)
  const [key, setKey] = useState('')
  const [model, setModel] = useState(p?.modello || '')
  const [url, setUrl] = useState(p?.indirizzo || '')
  useEffect(() => { setModel(p?.modello || ''); setUrl(p?.indirizzo || ''); setKey('') }, [pid])
  const save = async () => {
    const r = await api('/api/llm', { body: { provider: pid, key: key || null, model, url: p?.indirizzo_modificabile ? url : null } })
    onSaved(r)
  }
  return (
    <div className="llm-settings">
      <label className="numfield wide"><span>Model</span>
        <select value={pid} onChange={e => setPid(e.target.value)}>
          {llm?.providers?.map(x => <option key={x.id} value={x.id}>{x.nome}{x.pronto ? ' ✓' : ''}</option>)}
        </select></label>
      {p?.nota && <p className="hint">{p.nota}</p>}
      {p?.vuole_chiave && <label className="numfield wide"><span>API key</span>
        <input type="password" placeholder={p.chiave || 'paste the key'} value={key} onChange={e => setKey(e.target.value)} /></label>}
      {p?.indirizzo_modificabile && <label className="numfield wide"><span>Address</span>
        <input value={url} onChange={e => setUrl(e.target.value)} /></label>}
      <label className="numfield wide"><span>Model id</span>
        <input list="modelli" value={model} onChange={e => setModel(e.target.value)} placeholder="default" />
        <datalist id="modelli">{p?.modelli?.map(m => <option key={m} value={m} />)}</datalist></label>
      {p && !p.pronto && <p className="warn">{p.motivo}</p>}
      <button className="primary" onClick={save}>Use this model</button>
      <Accesso agente={AGENTI[llm?.provider || pid] ? llm?.provider || pid : null} />
    </div>
  )
}

const NOMI_SFORZO = { low: 'low', medium: 'medium', high: 'high', xhigh: 'extra high', max: 'max' }

// Cambio rapido di modello e sforzo del motore attivo: la conversazione resta.
function MenuModello({ llm, onChanged, onSettings }) {
  const [libero, setLibero] = useState('')
  const [err, setErr] = useState('')
  const imposta = body => api('/api/llm/rapido', { body }).then(onChanged).catch(e => setErr(e.message))
  return (
    <div className="menumodello">
      <h5>Model</h5>
      <div className="scelte">
        {(llm.modelli || []).map(m => (
          <button key={m || 'default'} className={'scelta' + ((llm.model || '') === m ? ' on' : '')} onClick={() => imposta({ modello: m })}>{m || 'default'}</button>))}
        <input placeholder="other model id" value={libero} onChange={e => setLibero(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && libero.trim()) { imposta({ modello: libero.trim() }); setLibero('') } }} />
      </div>
      {llm.sforzi?.length > 0 && <>
        <h5>Effort</h5>
        <p className="hint">How much it thinks before acting. A full composite wants high or more.</p>
        <div className="scelte">
          <button className={'scelta' + (!llm.sforzo ? ' on' : '')} onClick={() => imposta({ sforzo: '' })}>default</button>
          {llm.sforzi.map(x => <button key={x} className={'scelta' + (llm.sforzo === x ? ' on' : '')} onClick={() => imposta({ sforzo: x })}>{NOMI_SFORZO[x] || x}</button>)}
        </div>
      </>}
      {err && <p className="warn">{err}</p>}
      <button className="link" onClick={onSettings}><Icon name="gear" size={13} /> All model settings</button>
    </div>
  )
}

// Memoria comune a tutti i documenti (memoria.py): la scrivono l'assistente e
// l'agente MCP, qui si legge e si corregge a mano. E' un file Markdown.
function EditorMemoria({ onClose }) {
  const [testo, setTesto] = useState(null)
  const [file, setFile] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { api('/api/memoria').then(r => { setTesto(r.testo); setFile(r.file) }).catch(e => setErr(e.message)) }, [])
  const salva = async () => {
    try { await api('/api/memoria', { method: 'PUT', body: { testo } }); onClose() } catch (e) { setErr(e.message) }
  }
  return (
    <Modal title="Memory across documents" onClose={onClose}>
      <p className="hint">Preferences the assistant keeps for every document: usual sizes, brand colors and fonts, looks
        you like or hate. It adds them when you state one; edit or delete lines freely. Stays on this computer{file ? ` (${file})` : ''}.</p>
      <textarea className="memoria-testo" value={testo ?? 'loading…'} disabled={testo === null} spellCheck={false}
        onChange={e => setTesto(e.target.value)} placeholder={'## preferences\n- thumbnails are 1280x720'} />
      {err && <p className="warn">{err}</p>}
      <div className="modal-foot">
        <button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={testo === null} onClick={salva}>Save</button>
      </div>
    </Modal>
  )
}

// Cronologia: ogni conversazione resta salvata (conversazioni.py), anche quelle
// di documenti mai salvati; da qui si riapre e si continua.
function Cronologia({ corrente, busy, onApri, onClose }) {
  const [lista, setLista] = useState(null)
  const [filtro, setFiltro] = useState('')
  const [err, setErr] = useState('')
  useEffect(() => { api('/api/chat/conversazioni').then(r => setLista(r.conversazioni)).catch(e => setErr(e.message)) }, [])
  const elimina = async id => {
    try {
      setLista((await api(`/api/chat/conversazioni/${id}`, { method: 'DELETE' })).conversazioni)
      if (id === corrente) onApri(null)
    } catch (e) { setErr(e.message) }
  }
  const f = filtro.trim().toLowerCase()
  const visibili = (lista || []).filter(c => !f || c.titolo.toLowerCase().includes(f) || (c.documento || '').toLowerCase().includes(f))
  return (
    <div className="cronologia">
      <div className="row">
        <input className="grow" autoFocus placeholder="Search conversations" value={filtro} onChange={e => setFiltro(e.target.value)} />
        <button className="icon-btn" title="Close" onClick={onClose}>✕</button>
      </div>
      {err && <p className="warn">{err}</p>}
      {lista && !lista.length && <p className="hint">No saved conversations yet.</p>}
      <div className="conv-list">
        {visibili.map(c => (
          <div key={c.id} className={'conv' + (c.id === corrente ? ' on' : '')} title={c.documento || ''}
            onClick={() => !busy && c.id !== corrente && onApri(c.id)}>
            <span className="grow"><b>{c.titolo}</b>
              <small>{c.documento ? nomeFile(c.documento) : 'no document'} · {c.turni} message{c.turni === 1 ? '' : 's'} · {quando(c.aggiornata)}</small></span>
            <button className="icon-btn" title="Delete this conversation" disabled={busy && c.id === corrente}
              onClick={e => { e.stopPropagation(); elimina(c.id) }}><Icon name="trash" size={13} /></button>
          </div>))}
      </div>
    </div>
  )
}

const filtraVoci = m => {
  const q = (m?.query || '').toLowerCase()
  return (m?.entries || []).filter(e => !q || e.name.toLowerCase().includes(q)).slice(0, 60)
}

// Elenco dei file per "@": la cartella del documento, si entra nelle sottocartelle
function Menzioni({ m, onPick, onDir, onSistema }) {
  const voci = filtraVoci(m)
  return (
    <div className="menzioni" onMouseDown={e => e.preventDefault()}>
      <div className="menz-head"><small className="grow" title={m.dir}>{m.dir}</small>
        {m.parent && m.parent !== m.dir && <button className="link" onClick={() => onDir(m.parent)}>up</button>}
        <button className="link" onClick={onSistema}>browse…</button></div>
      {voci.map((e, i) => (
        <div key={e.path} className={'menz' + (i === m.idx ? ' on' : '')} onClick={() => (e.dir ? onDir(e.path) : onPick(e))}>
          <span>{e.dir ? '📁' : e.kind === 'image' ? '🖼' : '📄'}</span> {e.name}</div>))}
      {m.entries && !voci.length && <p className="hint">No files match “{m.query}”.</p>}
      {!m.entries && <p className="hint">loading…</p>}
    </div>
  )
}

export default function Chat({ llm, setLlm, selection, selectedLayer, docPath, chatId, home, dialogo, hidden }) {
  const [msgs, setMsgs] = useState([])
  const [id, setId] = useState(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [altrove, setAltrove] = useState(false)   // un turno partito da un'altra pagina
  const [refs, setRefs] = useState([])
  // finche' nessuno le tocca: aperte solo se manca un modello (e si sa gia' che manca)
  const [impostazioni, setShowSettings] = useState(null)
  const showSettings = impostazioni ?? !!(llm && !llm.ok)
  const [menu, setMenu] = useState(false)
  const [memoria, setMemoria] = useState(false)
  const [storia, setStoria] = useState(false)
  const [menz, setMenz] = useState(null)
  const [err, setErr] = useState('')
  const endRef = useRef(null)
  const inputRef = useRef(null)
  const idRef = useRef(null)
  useEffect(() => { if (!hidden) endRef.current?.scrollIntoView({ block: 'end' }) }, [msgs, hidden])

  const mostra = r => { idRef.current = r.id; setId(r.id); setMsgs(daVista(r.vista)); setAltrove(!!r.in_corso) }
  const ricarica = () => api('/api/chat/storia').then(mostra).catch(() => {})
  // la conversazione del documento aperto: cambia quando cambia documento
  useEffect(() => { if (!busy && chatId !== idRef.current) ricarica() }, [chatId])
  // turno partito prima di ricaricare la pagina: si segue finche' finisce
  useEffect(() => {
    if (!altrove) return
    const t = setInterval(ricarica, 2000)
    return () => clearInterval(t)
  }, [altrove])

  const push = ev => setMsgs(m => {
    const last = m[m.length - 1]
    if (ev.type === 'text') {
      if (last?.role === 'assistant' && last.kind === 'text') return [...m.slice(0, -1), { ...last, text: last.text + ev.text }]
      return [...m, { role: 'assistant', kind: 'text', text: ev.text }]
    }
    if (ev.type === 'tool') return [...m, { role: 'tool', name: ev.name, input: ev.input, status: 'run' }]
    if (ev.type === 'tool_done' || ev.type === 'tool_error') {
      const i = m.map(x => x.role === 'tool' && x.name === ev.name && x.status === 'run').lastIndexOf(true)
      if (i < 0) return m
      const c = [...m]
      c[i] = { ...c[i], status: ev.type === 'tool_done' ? 'ok' : 'err', error: ev.message }
      return c
    }
    if (ev.type === 'error') return [...m, { role: 'error', text: ev.message }]
    if (ev.type === 'note') return [...m, { role: 'note', text: ev.message }]
    if (ev.type === 'stopped') return [...m, { role: 'note', text: 'Stopped. The changes already made stay: Ctrl+Z to undo them.' }]
    return m
  })

  const send = async () => {
    const q = text.trim()
    if (!q || busy || altrove) return
    setText(''); setMenz(null)
    setMsgs(m => [...m, { role: 'user', text: q, refs }])
    setBusy(true)
    const r = refs
    setRefs([])
    try { await chatStream({ question: q, refs: r }, push) } catch (e) { push({ type: 'error', message: e.message }) }
    setBusy(false)
  }

  const nuova = async () => {
    try { mostra({ ...(await api('/api/chat/reset', { body: {} })), vista: [] }); setStoria(false) } catch (e) { setErr(e.message) }
  }
  const apri = async cid => {
    if (!cid) return ricarica()
    try { mostra(await api('/api/chat/apri', { body: { id: cid } })); setStoria(false) } catch (e) { setErr(e.message) }
  }

  // ---- file: allegati e menzioni ----
  const aggiungiFile = nuovi => setRefs(r => [...r, ...nuovi.filter(n => !r.some(x => x.type === 'file' && x.path === n.path))])
  const caricaFile = async files => {
    if (!files.length) return
    try { aggiungiFile((await carica('/api/chat/allegato', files)).refs) } catch (e) { setErr(e.message) }
  }
  const allega = async () => {
    setErr('')
    try {
      const paths = dialogo ? await scegliFile('file', { folder: cartellaDi(docPath) || home }) : null
      if (paths) return aggiungiFile(paths.map(p => ({ type: 'file', path: p, name: nomeFile(p) })))
      caricaFile(await fileDalBrowser())
    } catch (e) { setErr(e.message) }
  }
  const apriCartella = async (dir, extra = {}) => {
    setMenz(m => m && { ...m, ...extra, entries: null, idx: 0 })
    try {
      const r = await api(`/api/browse?tutti=1&path=${encodeURIComponent(dir || '')}`)
      setMenz(m => m && { ...m, dir: r.path, parent: r.parent, entries: r.entries })
    } catch { setMenz(m => m && { ...m, entries: [] }) }
  }
  const aggiornaMenzione = (t, caret) => {
    const f = trovaMenzione(t, caret)
    if (!f) return setMenz(null)
    if (menz) return setMenz(m => ({ ...m, ...f, idx: 0 }))
    setMenz({ ...f, idx: 0, entries: null, dir: null })
    apriCartella(cartellaDi(docPath) || home)
  }
  const fuoco = pos => requestAnimationFrame(() => { inputRef.current?.focus(); inputRef.current?.setSelectionRange(pos, pos) })
  const scegliMenzione = e => {
    const fine = menz.start + 1 + menz.query.length
    setText(text.slice(0, menz.start) + '@' + e.name + ' ' + text.slice(fine))
    aggiungiFile([{ type: 'file', path: e.path, name: e.name }])
    setMenz(null)
    fuoco(menz.start + e.name.length + 2)
  }
  const entraCartella = dir => {
    // "@" resta, il filtro riparte vuoto dentro la cartella
    const fine = menz.start + 1 + menz.query.length
    setText(text.slice(0, menz.start + 1) + text.slice(fine))
    apriCartella(dir, { query: '' })
    fuoco(menz.start + 1)
  }
  const menzioneDalSistema = () => {
    if (menz) setText(text.slice(0, menz.start) + text.slice(menz.start + 1 + menz.query.length))
    setMenz(null)
    allega()
  }
  const onKey = e => {
    if (menz) {
      const voci = filtraVoci(menz)
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        const d = e.key === 'ArrowDown' ? 1 : -1
        setMenz(m => ({ ...m, idx: voci.length ? (m.idx + d + voci.length) % voci.length : 0 }))
        return
      }
      if ((e.key === 'Enter' || e.key === 'Tab') && voci[menz.idx]) {
        e.preventDefault()
        const v = voci[menz.idx]
        return v.dir ? entraCartella(v.path) : scegliMenzione(v)
      }
      if (e.key === 'Escape') { e.preventDefault(); return setMenz(null) }
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
  }
  const onDrop = e => {
    const files = [...(e.dataTransfer?.files || [])]
    if (!files.length) return
    e.preventDefault(); e.stopPropagation()   // non diventano livelli: sono per l'assistente
    caricaFile(files)
  }
  const onPaste = e => {
    const files = [...(e.clipboardData?.files || [])]
    if (files.length) { e.preventDefault(); caricaFile(files) }
  }

  return (
    <div className="chat" style={hidden ? { display: 'none' } : undefined} onDragOver={e => e.preventDefault()} onDrop={onDrop}>
      <div className="chat-top">
        <button className={'modelpill' + (llm?.ok ? '' : ' bad') + (menu ? ' on' : '')} title={llm?.motivo || 'Model and effort'}
          onClick={() => llm?.ok ? setMenu(!menu) : setShowSettings(true)}>
          <span className="dot" />{llm?.nome || 'no model'}{llm?.model ? ` · ${llm.model}` : ''}{llm?.sforzo ? ` · ${llm.sforzo}` : ''}
        </button>
        <span className="grow" />
        <button className={'icon-btn' + (storia ? ' on' : '')} title="Chat history: every conversation, also of other documents" onClick={() => setStoria(!storia)}><Icon name="history" size={15} /></button>
        <button className="icon-btn" title="Memory: what the assistant remembers across all your documents" onClick={() => setMemoria(true)}><Icon name="memory" size={15} /></button>
        <button className="icon-btn" disabled={busy || altrove} title="New conversation (this one stays in the history)" onClick={nuova}><Icon name="plus" size={15} /></button>
        <button className="icon-btn" title="Settings" onClick={() => setShowSettings(!showSettings)}><Icon name="gear" size={15} /></button>
      </div>
      {menu && llm?.ok && <MenuModello llm={llm} onChanged={setLlm} onSettings={() => { setMenu(false); setShowSettings(true) }} />}
      {showSettings && <Settings key={llm?.provider || ''} llm={llm} onSaved={r => { setLlm(r); if (r.ok) setShowSettings(false) }} />}
      {memoria && <EditorMemoria onClose={() => setMemoria(false)} />}
      {storia && <Cronologia corrente={id} busy={busy || altrove} onApri={apri} onClose={() => setStoria(false)} />}
      <div className="msgs">
        {!msgs.length && <div className="hint">
          Ask for an edit in plain words: <i>“remove the background and put it on a soft blue gradient”</i>,
          <i> “make it warmer and add a title at the bottom”</i>, <i>“remove the person on the left”</i>.
          Every step lands in the layers and undoes with Ctrl+Z. Type <b>@</b> to mention a file, or drop one here.</div>}
        {msgs.map((m, i) => m.role === 'tool'
          ? <details key={i} className={'tool ' + m.status}><summary>{m.status === 'run' ? '⋯' : m.status === 'ok' ? '✓' : '✕'} {m.name}</summary>
            <pre>{JSON.stringify(m.input, null, 1)}</pre>{m.error && <p className="warn">{m.error}</p>}</details>
          : <div key={i} className={'msg ' + m.role}>{m.text?.replace(/^\s*\n/, '')}
            {m.refs?.length > 0 && <div className="refs">{m.refs.map((r, j) => <span key={j} className="tag" title={r.path || ''}>[{j + 1}] {nomeRif(r)}</span>)}</div>}</div>)}
        {altrove && <div className="msg note">The assistant is still working on this conversation…</div>}
        <div ref={endRef} />
      </div>
      {err && <p className="warn chat-err" onClick={() => setErr('')}>{err}</p>}
      <div className="chat-refs">
        <button disabled={!selection} title="Point at the selected area"
          onClick={() => setRefs(r => [...r, { type: 'area', box: selection.box }])}>+ area</button>
        <button disabled={!selectedLayer} title="Point at the selected layer"
          onClick={() => setRefs(r => [...r, { type: 'layer', id: selectedLayer.id, name: selectedLayer.name }])}>+ layer</button>
        <button title="Attach files for the assistant (or type @ to mention one)" onClick={allega}>+ file</button>
        {refs.map((r, i) => <span key={i} className="tag" title={r.path || 'remove'} onClick={() => setRefs(x => x.filter((_, j) => j !== i))}>[{i + 1}] {nomeRif(r)} ✕</span>)}
      </div>
      <div className="chat-input">
        {menz && <Menzioni m={menz} onPick={scegliMenzione} onDir={entraCartella} onSistema={menzioneDalSistema} />}
        <textarea ref={inputRef} rows={3} value={text} placeholder="What should change? Type @ to mention a file"
          onChange={e => { setText(e.target.value); aggiornaMenzione(e.target.value, e.target.selectionStart) }}
          onClick={e => aggiornaMenzione(e.target.value, e.target.selectionStart)}
          onBlur={() => setTimeout(() => setMenz(null), 150)}
          onKeyDown={onKey} onPaste={onPaste} />
        {busy
          ? <button className="icon-btn big" title="Stop" onClick={() => api('/api/chat/stop', { body: {} })}><Icon name="stop" /></button>
          : <button className="icon-btn big primary" title="Send" disabled={altrove} onClick={send}><Icon name="send" /></button>}
      </div>
    </div>
  )
}
