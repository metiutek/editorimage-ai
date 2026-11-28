// Funzioni pure dell'interfaccia: provate da test-util.mjs senza browser.

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))

// rettangolo normalizzato da due punti di trascinamento (pixel del documento)
export function rectFrom(a, b) {
  const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y)
  return { x, y, w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y) }
}

export const boxArr = r => [Math.round(r.x), Math.round(r.y), Math.round(r.w), Math.round(r.h)]

// livello piu' in alto il cui riquadro contiene il punto (layers: dall'alto)
export function hitLayer(layers, p) {
  for (const ly of layers || []) {
    if (ly.visible === false || !ly.box) continue
    const [x, y, w, h] = ly.box
    if (p.x >= x && p.x <= x + w && p.y >= y && p.y <= y + h) return ly
  }
  return null
}

// scala per far stare il documento nella vista, con un margine
export function fitScale(docW, docH, viewW, viewH, pad = 32) {
  if (!docW || !docH || viewW <= 0 || viewH <= 0) return 1
  return Math.max(0.02, Math.min((viewW - pad * 2) / docW, (viewH - pad * 2) / docH, 4))
}

// punti di una pennellata: si scartano quelli troppo vicini al precedente
export function addPoint(points, p, minDist = 2) {
  const last = points[points.length - 1]
  if (last && Math.hypot(p.x - last[0], p.y - last[1]) < minDist) return points
  return [...points, [Math.round(p.x * 10) / 10, Math.round(p.y * 10) / 10]]
}

// parametri di default di un effetto dal catalogo
export function defaultParams(effect) {
  const out = {}
  for (const [k, p] of Object.entries(effect?.params || {})) {
    if (p.type === 'points' || p.type === 'vector') continue
    out[k] = p.default
  }
  return out
}

// passo dello slider dall'intervallo del parametro
export function stepFor(p) {
  if (p.type === 'int') return 1
  const span = (p.max ?? 1) - (p.min ?? 0)
  if (span <= 2) return 0.01
  if (span <= 20) return 0.1
  return 1
}

export const fmtNum = v => (typeof v === 'number' ? (Math.abs(v) >= 100 ? v.toFixed(0) : (+v.toFixed(3)).toString()) : String(v))

// "#ff000080" -> "#ff0000" per <input type=color>
export const colorHex = c => (typeof c === 'string' && /^#[0-9a-f]{6}/i.test(c) ? c.slice(0, 7) : '#000000')

export const titleCase = s => (s || '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())

// nuovo box dopo il trascinamento di un angolo, proporzioni mantenute
export function resizeFromCorner(box, corner, d) {
  const [x, y, w, h] = box
  const ratio = w / h || 1
  let nw = w
  if (corner === 'se') nw = w + d.x
  else if (corner === 'sw') nw = w - d.x
  else if (corner === 'ne') nw = w + d.x
  else if (corner === 'nw') nw = w - d.x
  nw = Math.max(4, nw)
  const nh = nw / ratio
  const nx = corner === 'sw' || corner === 'nw' ? x + (w - nw) : x
  const ny = corner === 'ne' || corner === 'nw' ? y + (h - nh) : y
  return [nx, ny, nw, nh]
}

// albero dei livelli (dall'alto, con i figli dei gruppi) -> lista piatta, nell'ordine
// del pannello: il gruppo e poi i suoi figli, con la profondita'. ``open`` = false
// salta i figli dei gruppi chiusi (per il pannello); per il resto si vede tutto.
export function flatLayers(layers, open = false, depth = 0, parent = null, hidden = false) {
  const out = []
  for (const ly of layers || []) {
    const off = hidden || ly.visible === false
    out.push({ ...ly, depth, parent, hiddenByParent: hidden })
    if (ly.type === 'group' && (!open || !ly.collapsed))
      out.push(...flatLayers(ly.children, open, depth + 1, ly.id, off))
  }
  return out
}

export const findLayer = (layers, id) => flatLayers(layers).find(l => l.id === id) || null

// livello sotto cui cliccare: i gruppi non hanno riquadro, i figli di un gruppo nascosto non si vedono
export function hitLayerDeep(layers, p) {
  return hitLayer(flatLayers(layers).filter(l => !l.hiddenByParent), p)
}

// la lista (radice o figli di un gruppo) che contiene il livello
export function siblingsOf(layers, id) {
  if ((layers || []).some(l => l.id === id)) return layers
  for (const l of layers || []) {
    if (l.type === 'group') {
      const s = siblingsOf(l.children, id)
      if (s) return s
    }
  }
  return null
}

// La conversazione salvata (api._in_vista) nella forma dei messaggi della chat.
export function daVista(vista) {
  const out = []
  for (const t of vista || []) {
    if (t.role === 'user') { out.push({ role: 'user', text: t.text, refs: t.refs }); continue }
    for (const x of t.tools || []) out.push({ role: 'tool', name: x.name, input: x.input, status: x.state === 'run' ? 'err' : x.state, error: x.message })
    if (t.text) out.push({ role: 'assistant', kind: 'text', text: t.text })
    if (t.error) out.push({ role: 'error', text: t.error })
    if (t.note) out.push({ role: 'note', text: t.note })
  }
  return out
}

// "@nome" che si sta scrivendo nella chat, al cursore: menzione di un file
export function trovaMenzione(text, caret) {
  const m = /(^|\s)@([^\s@]*)$/.exec(text.slice(0, caret))
  return m ? { start: caret - m[2].length - 1, query: m[2] } : null
}

// Come si chiama un riferimento nella chat: area, livello, file
export function nomeRif(r) {
  if (r?.type === 'file') return r.name || nomeFile(r.path) || 'file'
  if (r?.type === 'layer') return r.name || 'layer'
  return r?.type || '?'
}

export const nomeFile = p => (p || '').split(/[\\/]/).pop()

export function cartellaDi(p) {
  if (!p) return null
  const i = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'))
  return i > 0 ? p.slice(0, i) : null
}

// Data di una conversazione, in breve: "just now", "12 min ago", "14:03", "3 Nov"
export function quando(sec, ora = Date.now()) {
  const d = new Date(sec * 1000)
  const min = Math.floor((ora - d.getTime()) / 60000)
  if (min < 1) return 'just now'
  if (min < 60) return `${min} min ago`
  const oggi = new Date(ora)
  if (d.toDateString() === oggi.toDateString()) return d.toTimeString().slice(0, 5)
  const opz = { day: 'numeric', month: 'short', ...(d.getFullYear() !== oggi.getFullYear() ? { year: 'numeric' } : {}) }
  return d.toLocaleDateString('en-GB', opz)
}

// cella [colonna, riga] di un livello pixel sotto il punto del documento, o null se fuori
export function cellAt(layer, p) {
  if (!layer?.box || !layer.grid) return null
  const [x, y, w, h] = layer.box
  const cx = Math.floor((p.x - x) / (w / layer.grid[0]))
  const cy = Math.floor((p.y - y) / (h / layer.grid[1]))
  if (cx < 0 || cy < 0 || cx >= layer.grid[0] || cy >= layer.grid[1]) return null
  return [cx, cy]
}

// una pennellata in celle: i punti dentro la griglia, senza ripetere la cella di prima
// (i buchi fra due celle lontane li chiude il server: pixel_paint line e' una polilinea)
export function cellsOf(layer, points) {
  const out = []
  for (const [x, y] of points) {
    const c = cellAt(layer, { x, y })
    const last = out[out.length - 1]
    if (c && !(last && last[0] === c[0] && last[1] === c[1])) out.push(c)
  }
  return out
}
