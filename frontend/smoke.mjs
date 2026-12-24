// Monta la UI compilata in jsdom con un backend finto: niente schermo bianco,
// i pannelli principali ci sono. Va lanciato dopo `npm run build`.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { JSDOM } from 'jsdom'

const dist = new URL('./dist/', import.meta.url)
const html = readFileSync(new URL('index.html', dist), 'utf8')
const js = readdirSync(new URL('assets/', dist)).find(f => f.endsWith('.js'))
assert.ok(js, 'build missing: run npm run build')

const progetto = {
  name: 'demo', width: 400, height: 200, background: '#ffffff', undo: 1, redo: 0,
  layers: [{ id: 'L1', name: 'Title', type: 'text', box: [10, 10, 100, 40], text: 'Hi',
    style: { font: 'sans', size: 40, color: '#000000' }, effects: [] }],
  assets: [],
}
const stato = { project: progetto, revision: 'r1', seq: 1, effects: [{ name: 'blur', kind: 'filter', group: 'detail', desc: '', params: {} }],
  looks: [{ name: 'warm', desc: 'warm' }], presets: { square: [1080, 1080] }, chat: { ok: false, providers: [] }, home: '/tmp' }

const dom = new JSDOM(html.replace(/<script[^>]*src="[^"]*"[^>]*><\/script>/, ''), {
  url: 'http://127.0.0.1:8770/', pretendToBeVisual: true, runScripts: 'outside-only',
})
const w = dom.window
const chiamate = []
w.fetch = async (url, init) => (chiamate.push(`${url} ${init?.body || ''}`), { ok: true, status: 200, text: async () => JSON.stringify(String(url).includes('/api/') ? stato : {}) })
w.WebSocket = class { constructor() { setTimeout(() => {}, 0) } close() {} }
w.ResizeObserver = class { observe() {} disconnect() {} }
w.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} })
const errori = []
w.addEventListener('error', e => errori.push(e.message))
w.eval(readFileSync(new URL(`assets/${js}`, dist), 'utf8'))
await new Promise(r => setTimeout(r, 300))

const testo = w.document.body.textContent
assert.deepEqual(errori, [])
assert.ok(testo.includes('Title'), 'layer list not rendered')
assert.ok(testo.includes('Assistant') && testo.includes('Versions'), 'side tabs missing')
assert.ok(w.document.querySelector('.toolbar .tool-btn'), 'toolbar missing')
assert.ok([...w.document.querySelectorAll('.topbar button')].some(b => b.textContent.includes('Web')), 'web button missing')
assert.ok(w.document.querySelector('.chat'), 'chat must stay mounted while another tab is open')
assert.ok([...w.document.querySelectorAll('.chat-top button')].some(b => (b.title || '').startsWith('Chat history')), 'chat history button missing')
assert.ok([...w.document.querySelectorAll('.chat-refs button')].some(b => b.textContent.includes('+ file')), 'attach file button missing')
assert.ok(w.document.querySelector('.stage svg'), 'canvas missing')
// gesti: scegliere, maniglie, menu del tasto destro, scorciatoie, finestra dei tasti
const attesa = () => new Promise(r => setTimeout(r, 60))
const tasto = (key, extra = {}) => w.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...extra }))
w.document.querySelector('.layer').dispatchEvent(new w.MouseEvent('click', { bubbles: true }))
await attesa()
assert.equal(w.document.querySelectorAll('.selbox .handle').length, 7, 'text layer: 4 corners, 2 sides, rotation')
w.document.querySelector('.layer').dispatchEvent(new w.MouseEvent('contextmenu', { bubbles: true, clientX: 10, clientY: 10 }))
await attesa()
const voci = [...w.document.querySelectorAll('.menu [role=menuitem]')].map(b => b.textContent)
for (const v of ['Edit text', 'Copy', 'Duplicate', 'Delete', 'Bring to front', 'Group', 'Flip horizontal', 'Lock'])
  assert.ok(voci.some(x => x.startsWith(v)), `context menu: ${v} missing`)
tasto('Escape')
await attesa()
assert.ok(!w.document.querySelector('.menu'), 'Esc must close the menu')
tasto('?')
await attesa()
assert.ok(w.document.querySelector('.tasti'), 'shortcut list missing')
chiamate.length = 0
tasto('Delete')
await attesa()
assert.ok(!chiamate.some(c => c.includes('batch')), 'Delete must not touch layers while a window is open')
tasto('Escape')
await attesa()
assert.ok(!w.document.querySelector('.modal-bg'), 'Esc must close the window')
tasto('Delete')
await attesa()
assert.ok(chiamate.some(c => c.includes('/api/batch') && c.includes('remove_layer')), 'Delete must remove the selected layer')
assert.deepEqual(errori, [])
console.log('smoke ok')
process.exit(0)
