// Geometria dei gesti sulla tela, in pixel del documento. Funzioni pure (test-util.mjs).
// Un livello e' un riquadro [x, y, w, h] non ruotato piu' una rotazione in gradi
// (oraria) attorno al suo centro: la stessa convenzione di render._trasforma.
import { flatLayers } from './util.js'

const RAD = Math.PI / 180
export const ruota = (x, y, gradi) => {
  const c = Math.cos(gradi * RAD), s = Math.sin(gradi * RAD)
  return [x * c - y * s, x * s + y * c]
}
export const centro = ([x, y, w, h]) => ({ x: x + w / 2, y: y + h / 2 })

// i quattro angoli veri di un livello, ruotati
export function angoli(box, rot = 0) {
  const c = centro(box), w = box[2] / 2, h = box[3] / 2
  return [[-w, -h], [w, -h], [w, h], [-w, h]].map(([x, y]) => {
    const [a, b] = ruota(x, y, rot)
    return [c.x + a, c.y + b]
  })
}

export function dentro(box, rot, p) {
  const c = centro(box)
  const [x, y] = ruota(p.x - c.x, p.y - c.y, -(rot || 0))
  return Math.abs(x) <= box[2] / 2 && Math.abs(y) <= box[3] / 2
}

// riquadro dritto che contiene i riquadri dati
export function unione(boxes) {
  if (!boxes.length) return null
  const x = Math.min(...boxes.map(b => b[0])), y = Math.min(...boxes.map(b => b[1]))
  return [x, y, Math.max(...boxes.map(b => b[0] + b[2])) - x, Math.max(...boxes.map(b => b[1] + b[3])) - y]
}

// ingombro sulla tela: di un livello ruotato, di un gruppo (i suoi figli), delle pennellate
export function ingombro(ly) {
  if (!ly) return null
  if (ly.type === 'group') return unione((ly.children || []).map(ingombro).filter(Boolean))
  if (ly.bounds) return ly.bounds
  if (!ly.box) return null
  if (!ly.rotation) return ly.box
  const a = angoli(ly.box, ly.rotation)
  return unione(a.map(([x, y]) => [x, y, 0, 0]))
}

export const spostabile = ly => !!ly && !ly.locked && !['fill', 'adjustment'].includes(ly.type) && !!ingombro(ly)

// livelli sotto il punto, dall'alto: quelli con un riquadro, visibili anche come gruppo
export function sottoIlPunto(layers, p) {
  return flatLayers(layers).filter(l => l.visible !== false && !l.hiddenByParent && l.box && dentro(l.box, l.rotation, p))
}

// Ridimensiona trascinando una maniglia. ``hx``/``hy`` dicono quale: -1, 0, 1.
// ``d`` e' lo spostamento del mouse. Resta fermo il lato opposto (o il centro), anche
// se il livello e' ruotato.
export function ridimensiona(box, rot, [hx, hy], d, { proporzioni = false, dalCentro = false, minimo = 4 } = {}) {
  const [, , w, h] = box
  const [lx, ly] = ruota(d.x, d.y, -(rot || 0))
  const m = dalCentro ? 2 : 1
  let nw = w + hx * lx * m, nh = h + hy * ly * m
  if (proporzioni) {
    // quanto si e' andati lungo la diagonale (o lungo l'asse, per un lato)
    const k = hx && hy ? (nw * w + nh * h) / (w * w + h * h) : hx ? nw / w : nh / h
    const f = Math.max(k, minimo / Math.max(1e-6, Math.min(w, h)))
    nw = w * f; nh = h * f
  }
  nw = Math.max(minimo, nw); nh = Math.max(minimo, nh)
  const c = centro(box)
  const [sx, sy] = dalCentro ? [0, 0] : ruota(hx * (nw - w) / 2, hy * (nh - h) / 2, rot || 0)
  return [c.x + sx - nw / 2, c.y + sy - nh / 2, nw, nh]
}

// rotazione nuova (0..360) quando il mouse va da ``a`` a ``b`` attorno al centro del livello
export function ruotaVerso(box, rot, a, b, scatto = 0) {
  const c = centro(box)
  let g = (rot || 0) + (Math.atan2(b.y - c.y, b.x - c.x) - Math.atan2(a.y - c.y, a.x - c.x)) / RAD
  if (scatto) g = Math.round(g / scatto) * scatto
  return ((Math.round(g * 10) / 10) % 360 + 360) % 360
}

// Matrice [a b c d e f] che porta l'immagine del livello com'era a dove sta adesso:
// serve a muovere l'anteprima gia' renderizzata senza chiedere niente al server.
export function matrice(da, rotDa, a, rotA) {
  const kx = a[2] / (da[2] || 1), ky = a[3] / (da[3] || 1)
  const c0 = centro(da), c1 = centro(a)
  const f = (x, y) => {
    const [u, v] = ruota(x, y, -(rotDa || 0))
    return ruota(u * kx, v * ky, rotA || 0)
  }
  const [m11, m12] = f(1, 0), [m21, m22] = f(0, 1)
  return [m11, m12, m21, m22, c1.x - (m11 * c0.x + m21 * c0.y), c1.y - (m12 * c0.x + m22 * c0.y)]
}

// Aggancio: bordi e centro di ``box`` a quelli della tela e degli altri livelli.
// Restituisce lo spostamento da aggiungere e le guide da disegnare.
export function aggancia(box, altri, W, H, soglia) {
  const linee = i => [0, (i ? H : W) / 2, i ? H : W,
    ...altri.flatMap(b => [b[i], b[i] + b[i + 2] / 2, b[i] + b[i + 2]])]
  const d = [0, 0], guide = []
  for (const i of [0, 1]) {
    let meglio = null
    for (const mio of [box[i] + box[i + 2] / 2, box[i], box[i] + box[i + 2]])
      for (const l of linee(i)) {
        const dist = Math.abs(l - mio)
        if (dist <= soglia && (!meglio || dist < meglio.dist - 1e-6)) meglio = { dist, sposta: l - mio, l }
      }
    if (meglio) { d[i] = meglio.sposta; guide.push({ asse: i ? 'y' : 'x', at: meglio.l }) }
  }
  return { dx: d[0], dy: d[1], guide }
}

// livelli di primo livello (non dentro un altro scelto): le operazioni valgono una volta sola
export function radici(layers, ids) {
  const set = new Set(ids), piatti = flatLayers(layers)
  const padre = Object.fromEntries(piatti.map(l => [l.id, l.parent]))
  return piatti.filter(l => {
    if (!set.has(l.id)) return false
    for (let p = l.parent; p; p = padre[p]) if (set.has(p)) return false
    return true
  })
}

// indirizzo di un'immagine trascinata o incollata da un'altra pagina
export function indirizzoImmagine(dt) {
  const html = dt?.getData?.('text/html') || ''
  const m = /<img[^>]+src\s*=\s*(?:"([^"]+)"|'([^']+)')/i.exec(html)
  const src = m && (m[1] || m[2]).replace(/&amp;/g, '&')
  if (src && /^(https?:|data:image\/)/i.test(src)) return src
  const uri = (dt?.getData?.('text/uri-list') || dt?.getData?.('text/plain') || '').split(/\r?\n/).find(x => x && !x.startsWith('#'))
  return uri && /^https?:\/\/\S+$/i.test(uri.trim()) ? uri.trim() : null
}
