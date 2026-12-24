// Trasporto verso il backend. Nessuna logica di editing qui: ogni modifica e' un
// metodo di Store chiamato per nome (/api/op/<nome>).

export async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body !== undefined ? 'POST' : 'GET'), headers: {} }
  if (opts.body instanceof FormData) init.body = opts.body
  else if (opts.body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(opts.body)
  }
  const res = await fetch(path, init)
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    const msg = (data && data.detail) || `HTTP ${res.status}`
    const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
    err.status = res.status
    throw err
  }
  return data
}

export const op = (name, body = {}) => api(`/api/op/${name}`, { body })

// piu' operazioni in un colpo: un solo undo, tutto o niente
export const batch = ops => api('/api/batch', { body: { ops } })

// La finestra Apri/Salva del sistema, aperta dal server (finestre.py): percorsi
// veri. [] se si annulla, null se qui non c'e' (si usa il selettore del browser).
export async function scegliFile(mode, extra = {}) {
  try { return (await api('/api/dialogo', { body: { mode, ...extra } })).paths }
  catch (e) { if (e.status === 501) return null; throw e }
}

// Il selettore di file del browser: niente percorsi, i file vanno caricati.
export function fileDalBrowser({ accept = '', multiple = true } = {}) {
  return new Promise(resolve => {
    const i = document.createElement('input')
    i.type = 'file'
    i.multiple = multiple
    if (accept) i.accept = accept
    i.onchange = () => resolve([...(i.files || [])])
    i.addEventListener('cancel', () => resolve([]))
    i.click()
  })
}

export function carica(path, files, extra = {}) {
  const fd = new FormData()
  files.forEach(f => fd.append('files', f))
  Object.entries(extra).forEach(([k, v]) => fd.append(k, v))
  return api(path, { body: fd })
}

// flusso NDJSON della chat: un evento per riga
export async function chatStream(body, onEvent, signal) {
  const res = await fetch('/api/chat', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`)
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let i
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i).trim()
      buf = buf.slice(i + 1)
      if (line) { try { onEvent(JSON.parse(line)) } catch { /* riga rotta: si salta */ } }
    }
  }
}

// ``onRitorno``: il collegamento era caduto ed e' tornato (server riavviato, computer
// sospeso): cio' che si sapeva puo' essere vecchio
export function connectEvents(onEvent, onRitorno = () => {}) {
  let ws, stop = false, timer, caduto = false
  const open = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)
    ws.onmessage = e => { try { onEvent(JSON.parse(e.data)) } catch { /* */ } }
    ws.onopen = () => { if (caduto) { caduto = false; onRitorno() } }
    ws.onclose = () => { caduto = true; if (!stop) timer = setTimeout(open, 1500) }
  }
  open()
  return () => { stop = true; clearTimeout(timer); ws && ws.close() }
}
