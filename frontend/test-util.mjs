// Funzioni pure della UI, senza browser: node test-util.mjs
import assert from 'node:assert/strict'
import { addPoint, boxArr, cartellaDi, cellAt, cellsOf, daVista, defaultParams, findLayer, fitScale, flatLayers, hitLayer, hitLayerDeep, nomeRif, quando, rectFrom, resizeFromCorner, siblingsOf, stepFor, trovaMenzione } from './src/util.js'
import { aggancia, angoli, dentro, indirizzoImmagine, ingombro, matrice, radici, ridimensiona, ruotaVerso, sottoIlPunto, spostabile } from './src/geometria.js'

assert.deepEqual(rectFrom({ x: 10, y: 20 }, { x: 4, y: 30 }), { x: 4, y: 20, w: 6, h: 10 })
assert.deepEqual(boxArr({ x: 1.4, y: 2.6, w: 3, h: 4 }), [1, 3, 3, 4])

const layers = [
  { id: 'top', box: [0, 0, 10, 10] },
  { id: 'hidden', visible: false, box: [0, 0, 100, 100] },
  { id: 'bottom', box: [0, 0, 100, 100] },
]
assert.equal(hitLayer(layers, { x: 5, y: 5 }).id, 'top')
assert.equal(hitLayer(layers, { x: 50, y: 50 }).id, 'bottom')
assert.equal(hitLayer(layers, { x: 500, y: 50 }), null)

assert.ok(Math.abs(fitScale(1000, 500, 564, 1000) - 0.5) < 1e-9)
assert.equal(addPoint([[0, 0]], { x: 0.5, y: 0.5 }, 2).length, 1)
assert.equal(addPoint([[0, 0]], { x: 5, y: 0 }, 2).length, 2)

assert.deepEqual(defaultParams({ params: { a: { type: 'number', default: 2 }, c: { type: 'points', default: null } } }), { a: 2 })
assert.equal(stepFor({ type: 'int' }), 1)
assert.equal(stepFor({ type: 'number', min: -1, max: 1 }), 0.01)

// angolo in basso a destra: si allarga mantenendo le proporzioni
assert.deepEqual(resizeFromCorner([0, 0, 100, 50], 'se', { x: 100, y: 0 }), [0, 0, 200, 100])
// angolo in alto a sinistra: l'angolo opposto resta fermo
assert.deepEqual(resizeFromCorner([10, 10, 100, 50], 'nw', { x: 50, y: 0 }), [60, 35, 50, 25])

// albero dei livelli
const albero = [
  { id: 'g', type: 'group', children: [{ id: 'a', box: [0, 0, 10, 10] }, { id: 'b', box: [0, 0, 50, 50] }] },
  { id: 'h', type: 'group', visible: false, children: [{ id: 'c', box: [0, 0, 99, 99] }] },
  { id: 'z', box: [0, 0, 200, 200] },
]
assert.deepEqual(flatLayers(albero).map(l => l.id + l.depth), ['g0', 'a1', 'b1', 'h0', 'c1', 'z0'])
assert.deepEqual(flatLayers([{ ...albero[0], collapsed: true }], true).map(l => l.id), ['g'])
assert.equal(hitLayerDeep(albero, { x: 5, y: 5 }).id, 'a')
assert.equal(hitLayerDeep(albero, { x: 90, y: 90 }).id, 'z')
assert.equal(findLayer(albero, 'b').parent, 'g')
assert.deepEqual(siblingsOf(albero, 'b').map(l => l.id), ['a', 'b'])

// la chat salvata accanto al documento torna come messaggi
const msgs = daVista([{ role: 'user', text: 'warmer' },
  { role: 'assistant', text: 'Done.', tools: [{ name: 'apply_look', state: 'ok', input: { name: 'warm' } }, { name: 'preview', state: 'run' }] }])
assert.deepEqual(msgs.map(m => m.role), ['user', 'tool', 'tool', 'assistant'])
assert.equal(msgs[2].status, 'err')   // un passo rimasto a meta' non gira piu'
assert.deepEqual(daVista(undefined), [])


// chat: menzioni, riferimenti, date
assert.deepEqual(trovaMenzione('look at @log', 12), { start: 8, query: 'log' })
assert.deepEqual(trovaMenzione('@', 1), { start: 0, query: '' })
assert.equal(trovaMenzione('mail me@home', 12), null)
assert.equal(trovaMenzione('@done and more', 14), null)
assert.equal(nomeRif({ type: 'file', path: 'C:\\x\\brief.pdf' }), 'brief.pdf')
assert.equal(nomeRif({ type: 'layer', name: 'Sky' }), 'Sky')
assert.equal(nomeRif({ type: 'area', box: [0, 0, 1, 1] }), 'area')
assert.equal(cartellaDi('/a/b/doc.json'), '/a/b')
assert.equal(cartellaDi('C:\\a\\doc.json'), 'C:\\a')
const ora = new Date(2026, 10, 26, 15, 0).getTime()
assert.equal(quando(ora / 1000 - 10, ora), 'just now')
assert.equal(quando(ora / 1000 - 600, ora), '10 min ago')
assert.equal(quando(new Date(2026, 10, 26, 9, 5).getTime() / 1000, ora), '09:05')
assert.equal(quando(new Date(2026, 10, 3).getTime() / 1000, ora), '3 Nov')

// pixel art: celle sotto il puntatore
const px = { box: [100, 50, 160, 80], grid: [16, 8] }
assert.deepEqual(cellAt(px, { x: 100, y: 50 }), [0, 0])
assert.deepEqual(cellAt(px, { x: 259, y: 129 }), [15, 7])
assert.equal(cellAt(px, { x: 99, y: 60 }), null)
assert.equal(cellAt({ box: [0, 0, 10, 10] }, { x: 1, y: 1 }), null)
assert.deepEqual(cellsOf(px, [[101, 51], [105, 55], [125, 51], [400, 400]]), [[0, 0], [2, 0]])


// geometria dei gesti
const quasi = (a, b, e = 1e-6) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < e, `${a} != ${b}`))
quasi(ridimensiona([0, 0, 100, 50], 0, [1, 1], { x: 20, y: 10 }), [0, 0, 120, 60])
quasi(ridimensiona([0, 0, 100, 50], 0, [-1, 0], { x: 20, y: 99 }), [20, 0, 80, 50])
quasi(ridimensiona([0, 0, 100, 50], 0, [1, 1], { x: 100, y: 50 }, { proporzioni: true, dalCentro: true }), [-100, -50, 300, 150])
quasi(ridimensiona([0, 0, 100, 50], 0, [1, 0], { x: -500, y: 0 }), [0, 0, 4, 50])
{ // ruotato: l'angolo opposto alla maniglia non si muove
  const b = [10, 20, 100, 60], n = ridimensiona(b, 30, [1, 1], { x: 40, y: 25 })
  quasi(angoli(b, 30)[0], angoli(n, 30)[0])
  // la matrice porta gli angoli di prima su quelli di adesso, anche cambiando rotazione
  const [a, c, e, d, tx, ty] = matrice(b, 30, n, 75)
  angoli(b, 30).forEach(([x, y], i) => quasi([a * x + e * y + tx, c * x + d * y + ty], angoli(n, 75)[i]))
}
quasi(matrice([0, 0, 10, 10], 0, [5, 7, 10, 10], 0), [1, 0, 0, 1, 5, 7])
assert.equal(ruotaVerso([0, 0, 10, 10], 0, { x: 5, y: -20 }, { x: 40, y: 5 }), 90)
assert.equal(ruotaVerso([0, 0, 10, 10], 0, { x: 5, y: -20 }, { x: 0, y: -20 }, 15), 345)
assert.ok(dentro([0, 0, 100, 10], 90, { x: 50, y: 50 }) && !dentro([0, 0, 100, 10], 90, { x: 5, y: 5 }))
quasi(ingombro({ type: 'text', box: [0, 0, 100, 10], rotation: 90 }), [45, -45, 10, 100])
quasi(ingombro({ type: 'group', children: [{ box: [0, 0, 10, 10] }, { type: 'paint', bounds: [20, 20, 5, 5] }, { type: 'fill' }] }), [0, 0, 25, 25])
assert.ok(!spostabile({ type: 'fill' }) && !spostabile({ type: 'text', box: [0, 0, 1, 1], locked: true }))
{
  const s = aggancia([147, 40, 100, 20], [[0, 42, 30, 60]], 400, 300, 5)
  quasi([s.dx, s.dy], [3, 2]); assert.deepEqual(s.guide.map(g => g.asse), ['x', 'y'])
  quasi([aggancia([20, 20, 50, 50], [], 400, 300, 5).dx], [0])
}
assert.deepEqual(radici(albero, ['a', 'g', 'z']).map(l => l.id), ['g', 'z'])
assert.deepEqual(sottoIlPunto(albero, { x: 5, y: 5 }).map(l => l.id), ['a', 'b', 'z'])
const dt = o => ({ getData: k => o[k] || '' })
assert.equal(indirizzoImmagine(dt({ 'text/html': '<a><img alt="x" src="https://a.b/c.jpg?x=1&amp;y=2"></a>', 'text/uri-list': 'https://a.b/page' })), 'https://a.b/c.jpg?x=1&y=2')
assert.equal(indirizzoImmagine(dt({ 'text/plain': 'https://a.b/c.png' })), 'https://a.b/c.png')
assert.equal(indirizzoImmagine(dt({ 'text/plain': 'ciao mondo' })), null)

console.log('test-util ok')
