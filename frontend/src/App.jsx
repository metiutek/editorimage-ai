import { useCallback, useEffect, useRef, useState } from 'react'
import { api, batch, carica, connectEvents, fileDalBrowser, op, scegliFile } from './api.js'
import Canvas, { clampZoom } from './Canvas.jsx'
import Chat from './Chat.jsx'
import { AIPrompt, AIServices, Browse, Describe, Expand, Export, NewDoc, Prompt, Questions, Shortcuts, WebImages } from './Dialogs.jsx'
import Icon from './Icons.jsx'
import { indirizzoImmagine, radici, spostabile } from './geometria.js'
import Layers from './Layers.jsx'
import Menu from './Menu.jsx'
import Properties from './Properties.jsx'
import Versions from './Versions.jsx'
import { clamp, findLayer, titleCase } from './util.js'

const TOOLS = [
  ['move', 'move', 'Move / select layer (V)', 'v'],
  ['marquee', 'marquee', 'Rectangle selection (M)', 'm'],
  ['ellipse', 'lasso', 'Ellipse selection (L)', 'l'],
  ['crop', 'crop', 'Crop (C)', 'c'],
  ['brush', 'brush', 'Brush (B)', 'b'],
  ['eraser', 'eraser', 'Eraser (E)', 'e'],
  ['clone', 'stamp', 'Clone stamp (S) — Alt+click sets the source', 's'],
  ['spot', 'heal', 'Spot healing brush (J) — paint over a blemish', 'j'],
  ['text', 'text', 'Text (T)', 't'],
  ['shape', 'shape', 'Shape (U)', 'u'],
  ['hand', 'hand', 'Pan (H)', 'h'],
]

const inCampo = el => /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName || '') || !!el?.isContentEditable
const finestraAperta = () => !!document.querySelector('.modal-bg')
// livelli copiati: i dati in localStorage (valgono fra una scheda e l'altra), negli
// appunti del sistema solo questa scritta, cosi' una copia fatta altrove li scavalca
const SEGNO = 'pedit layers · '
const leggiCopia = testo => {
  try { const c = JSON.parse(localStorage.getItem('pedit.copia')); return c && testo?.startsWith(SEGNO) && testo === c.segno ? c : null } catch { return null }
}

// misure di un'immagine prima di averla nel documento; null se non si apre
const misura = src => new Promise(ok => {
  const i = new Image()
  i.referrerPolicy = 'no-referrer'
  i.onload = () => ok(i.naturalWidth ? { width: i.naturalWidth, height: i.naturalHeight } : null)
  i.onerror = () => ok(null)
  i.src = src
})

export default function App() {
  const [st, setSt] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')
  const [tool, setTool] = useState('move')
  const [opts, setOpts] = useState({ color: '#ff3366', size: 24, hardness: 0.8, opacity: 1, shape: 'rect', fill: '#5b8cff',
    stroke: '#ffffff', strokeOn: false, strokeWidth: 4, radius: 0, textSize: 96, textColor: '#ffffff', font: 'sans', bold: true,
    onMask: false, maskOp: 'hide', heal: false })
  const [clone, setClone] = useState(null)
  const [services, setServices] = useState(null)
  const [dialogData, setDialogData] = useState(null)
  const [selection, setSelection] = useState(null)
  const [selectedIds, setSelectedIds] = useState([])
  const setSelectedId = useCallback(id => setSelectedIds(id ? [id] : []), [])
  const selectedId = selectedIds[selectedIds.length - 1] || null
  const [zoom, setZoom] = useState('fit')
  const cursorRef = useRef(null)
  const [menu, setMenu] = useState(null)
  const [editing, setEditing] = useState(null)
  const [nudge, setNudge] = useState(null)
  const nudgeRef = useRef(null)
  const [note, setNote] = useState('')
  const [chiede, setChiede] = useState(null)
  const [tab, setTab] = useState('layers')
  const [dialog, setDialog] = useState(null)
  const [question, setQuestion] = useState(null)
  const [llm, setLlm] = useState(null)
  const seqRef = useRef(0)

  const apply = useCallback(s => {
    if (!s) return
    if (s.seq !== undefined && s.seq < seqRef.current) return  // risposta in ritardo: si scarta
    if (s.seq !== undefined) seqRef.current = s.seq
    setSt(prev => ({ ...prev, ...s }))
  }, [])

  // una riga da scrivere (nome, percorso, misura): promessa con il testo, o null
  const ask = useCallback(cosa => new Promise(ok => setChiede({ ...cosa, ok })), [])
  useEffect(() => {
    if (!note) return
    const t = setTimeout(() => setNote(''), 6000)
    return () => clearTimeout(t)
  }, [note])

  useEffect(() => {
    api('/api/state').then(s => { apply(s); setLlm(s.chat) }).catch(e => setErr(e.message))
    api('/api/ai/services').then(setServices).catch(() => {})
    // una domanda gia' aperta prima che la pagina si caricasse
    api('/api/domanda').then(r => r?.domanda && setQuestion(r.domanda)).catch(() => {})
    return connectEvents(ev => {
      // se la modifica l'ha fatta questa pagina la risposta arriva da sola: si chiede solo per quelle altrui
      if (ev.type === 'project') setTimeout(() => {
        if (!(ev.seq <= seqRef.current)) api('/api/project').then(apply).catch(() => {})
      }, 120)
      if (ev.type === 'domande') setQuestion(ev)
      if (ev.type === 'domande_chiuse') setQuestion(q => (q && q.id === ev.id ? null : q))
    }, () => {
      seqRef.current = 0   // un server riavviato ricomincia a contare da zero
      api('/api/state').then(s => { apply(s); setLlm(s.chat) }).catch(() => {})
    })
  }, [apply])

  const project = st?.project
  const layers = project?.layers || []
  const selLayer = findLayer(layers, selectedId)
  const openDialog = (name, data = null) => { setDialogData(data); setDialog(name) }
  // pennello sulla maschera: serve un livello selezionato che non sia di pittura
  const maskMode = !!(opts.onMask && selLayer && !['paint', 'pixel'].includes(selLayer.type))
  useEffect(() => {
    if (selectedIds.some(id => !findLayer(layers, id))) setSelectedIds(ids => ids.filter(id => findLayer(layers, id)))
  }, [project])

  const run = useCallback(async (name, body) => {
    setErr('')
    try {
      const r = await op(name, body)
      apply(r)
      return r
    } catch (e) { setErr(e.message); return null }
  }, [apply])

  const runBatch = useCallback(async ops => {
    setErr('')
    try {
      const r = await batch(ops)
      apply(r)
      return r
    } catch (e) { setErr(e.message); return null }
  }, [apply])

  // operazioni lente (IA): una barra di stato mentre lavorano
  const runAI = useCallback(async (name, body, label) => {
    setBusy(label || titleCase(name) + '…')
    const r = await run(name, body)
    setBusy('')
    if (r?.result?.id && name !== 'auto_enhance') setSelectedId(r.result.id)
    if (name === 'expand_canvas' && r?.result?.layer) setSelectedId(null)
    return r
  }, [run])

  const create = async body => {
    try { apply(await api('/api/project/create', { body })); setDialog(null); setSelection(null); setSelectedId(null); setZoom('fit'); return true } catch (e) { setErr(e.message); return false }
  }
  const openPath = async paths => {
    try { apply(await api('/api/project/open', { body: { path: paths[0] } })); setDialog(null); setSelection(null); setSelectedId(null); setZoom('fit') } catch (e) { setErr(e.message) }
  }
  const importPaths = async paths => {
    setBusy('Importing…')
    try { apply(await api('/api/import', { body: { paths, add: true } })); setDialog(null) } catch (e) { setErr(e.message) }
    setBusy('')
  }
  // file dal browser (trascinati o scelti senza finestra di sistema): si caricano
  const uploadFiles = async files => {
    files = files.filter(f => f.type.startsWith('image/'))
    if (!files.length) return
    if (!project) {
      // il documento nasce grande come la foto
      const src = URL.createObjectURL(files[0])
      const m = await misura(src)
      URL.revokeObjectURL(src)
      if (!await create({ name: files[0].name.replace(/\.[^.]+$/, ''), ...(m || { width: 1920, height: 1080 }) })) return
    }
    setBusy('Importing…')
    try { apply(await carica('/api/upload', files, { add: '1' })) } catch (er) { setErr(er.message) }
    setBusy('')
  }
  // un'immagine dal web (cercata, trascinata o incollata). Restituisce l'errore, o null
  const addUrl = async b => {
    setBusy('Downloading…')
    try {
      if (!project && !await create({ name: b.name || 'untitled', ...(await misura(b.url) || { width: 1920, height: 1080 }) })) return 'could not create the document'
      const r = await op('add_image', b)
      apply(r)
      if (r?.result?.id) setSelectedId(r.result.id)
      return null
    } catch (e) { return e.message } finally { setBusy('') }
  }
  // cio' che si trascina o si incolla: file, immagini di altre pagine, livelli copiati, testo
  const ricevi = async (dt, incolla = false) => {
    const files = [...(dt?.files || [])].filter(f => f.type.startsWith('image/'))
    const testo = dt?.getData?.('text/plain') || ''
    const src = indirizzoImmagine(dt)
    const copia = incolla && leggiCopia(testo)
    if (copia) {
      if (!project) return
      const d = copia.sposta || 0
      const r = await run('paste_layers', { data: copia.data, above: selectedId, dx: d, dy: d })
      if (r) {
        setSelectedIds(r.result.pasted)
        localStorage.setItem('pedit.copia', JSON.stringify({ ...copia, sposta: d + 20 }))   // la prossima un po' piu' in la'
      }
    } else if (files.length) await uploadFiles(files)
    else if (src?.startsWith('data:')) {
      const b = await (await fetch(src)).blob()
      await uploadFiles([new File([b], `pasted.${b.type.split('/')[1]?.split('+')[0] || 'png'}`, { type: b.type })])
    } else if (src) { const e = await addUrl({ url: src }); if (e) setErr(e) }
    else if (incolla && project && testo.trim() && testo.length < 2000) {
      const r = await run('add_text', { text: testo.trim(), size: opts.textSize, color: opts.textColor, font: opts.font, bold: opts.bold })
      if (r?.result?.id) setSelectedId(r.result.id)
    }
  }
  const segna = async (taglia, segno) => {
    const ids = radici(layers, selectedIds).map(l => l.id)
    if (!ids.length) return false
    try {
      const { result } = await op('copy_layers', { layers: ids })
      localStorage.setItem('pedit.copia', JSON.stringify({ segno, data: result, sposta: taglia ? 0 : 20 }))
    } catch (e) { setErr(e.message); return false }
    if (taglia) await A.elimina()
    return true
  }
  const nuovoSegno = () => `${SEGNO}${selectedIds.length} · ${Date.now().toString(36)}`

  // Apri, Importa, Salva: la finestra di file del sistema (percorsi veri); dove
  // non c'e', il selettore del browser o l'elenco della cartella
  const sistema = async (mode, extra) => {
    if (!st?.dialogo) return null
    try { return await scegliFile(mode, extra) } catch (e) { setErr(e.message); return [] }
  }
  const openFile = async () => {
    const paths = await sistema('open')
    if (paths === null) return setDialog('open')
    if (paths.length) openPath(paths)
  }
  const importFile = async () => {
    const paths = await sistema('import')
    if (paths === null) return uploadFiles(await fileDalBrowser({ accept: 'image/*' }))
    if (paths.length) importPaths(paths)
  }
  const save = async (altrove = false) => {
    if (!project) return
    let path = altrove === true ? null : st.path
    if (!path) {
      const paths = await sistema('save', { folder: st.home, name: `${project.name}.json` })
      if (paths === null) {
        const sep = st.home?.includes('\\') ? '\\' : '/'
        path = await ask({ title: 'Save document', label: 'File (.json)', value: `${st.home}${sep}${project.name}.json`, azione: 'Save' })
      } else path = paths[0]
      if (!path) return
    }
    try { apply(await api('/api/project/save', { body: { path } })); setNote('Saved.') } catch (e) { setErr(e.message) }
  }

  const onDrop = e => {
    e.preventDefault()
    ricevi(e.dataTransfer)
  }

  // cosa si puo' fare sui livelli scelti: lo stesso elenco per tasti e menu
  const scelte = radici(layers, selectedIds)
  const ops = (lista, f) => lista.length && runBatch(lista.map(f))
  const A = {
    duplica: async () => {
      const r = await ops(scelte, l => ({ op: 'duplicate_layer', args: { layer: l.id } }))
      if (r) setSelectedIds(r.result.map(x => x.id))
    },
    elimina: () => ops(scelte, l => ({ op: 'remove_layer', args: { layer: l.id } })),
    raggruppa: async () => {
      const r = scelte.length && await run('group_layers', { layers: scelte.map(l => l.id) })
      if (r) setSelectedId(r.result.id)
    },
    separa: async () => {
      const gruppi = scelte.filter(l => l.type === 'group')
      const figli = gruppi.flatMap(g => g.children.map(c => c.id))
      if (await ops(gruppi, l => ({ op: 'ungroup', args: { layer: l.id } }))) setSelectedIds(figli)
    },
    // in quest'ordine piu' livelli insieme restano nell'ordine che avevano fra loro
    ordina: to => ops(['up', 'bottom'].includes(to) ? scelte : [...scelte].reverse(), l => ({ op: 'move_layer', args: { layer: l.id, to } })),
    imposta: args => ops(scelte, l => ({ op: 'set_layer', args: { layer: l.id, ...args } })),
    ribalta: asse => ops(scelte.filter(l => l.box), l => ({ op: 'set_transform', args: { layer: l.id, ['flip_' + asse]: !l.flip?.[asse === 'h' ? 0 : 1] } })),
    allinea: (h, v) => ops(scelte.filter(l => l.box), l => ({ op: 'align_layer', args: { layer: l.id, h, v } })),
    adatta: l => {
      const [, , w, h] = l.box, k = Math.min(project.width / w, project.height / h)
      return run('set_transform', { layer: l.id, width: w * k, x: (project.width - w * k) / 2, y: (project.height - h * k) / 2 })
    },
    fondi: () => scelte.length === 1 && run('merge_down', { layer: scelte[0].id }),
    tutti: () => setSelectedIds(layers.filter(l => !l.locked && l.visible !== false).map(l => l.id)),
    copia: async taglia => {
      const segno = nuovoSegno()
      if (await segna(taglia, segno)) navigator.clipboard?.writeText(segno).catch(() => {})
    },
    incolla: async () => {
      try {
        const dt = { files: [], t: {}, getData(k) { return this.t[k] || '' } }
        for (const it of await navigator.clipboard.read()) {
          const img = it.types.find(t => t.startsWith('image/'))
          if (img) dt.files.push(new File([await it.getType(img)], `pasted.${img.split('/')[1]}`, { type: img }))
          for (const t of ['text/plain', 'text/html']) if (it.types.includes(t)) dt.t[t] = await (await it.getType(t)).text()
        }
        await ricevi(dt, true)
      } catch { setErr('The browser did not allow reading the clipboard: press Ctrl+V instead.') }
    },
  }
  // frecce: tante pressioni vicine sono uno spostamento solo
  const spingi = (dx, dy) => {
    const ids = scelte.filter(spostabile).map(l => l.id)
    if (!ids.length) return
    const ora = nudgeRef.current
    clearTimeout(ora?.t)
    const n = { ids, dx: (ora?.dx || 0) + dx, dy: (ora?.dy || 0) + dy }
    n.t = setTimeout(async () => {
      nudgeRef.current = null
      await run('nudge_layers', { layers: n.ids, dx: n.dx, dy: n.dy })
      setNudge(nudgeRef.current)
    }, 220)
    nudgeRef.current = n
    setNudge(n)
  }
  const ingrandisci = f => setZoom(z => clampZoom((z === 'fit' ? parseFloat(document.querySelector('.stage')?.style.width) / project.width || 1 : z) * f))

  // menu del tasto destro, sulla tela (con un punto) e nel pannello dei livelli
  const apriMenu = ({ x, y, p, sotto = [], area }) => setMenu({ x, y, p, sotto, area })
  const vociMenu = () => {
    const uno = scelte.length === 1 ? scelte[0] : null, n = scelte.length
    const out = []
    if (menu.area && selection) {
      out.push({ titolo: 'Selected area' },
        { testo: 'Crop to selection', fai: () => { run('crop_canvas', { x: selBox[0], y: selBox[1], width: selBox[2], height: selBox[3] }); setSelection(null) } },
        ...(uno ? [{ testo: `Mask “${uno.name}” with it`, fai: () => run('set_mask', { layer: uno.id, kind: selection.kind, box: selBox, feather: 0 }) }] : []),
        { testo: 'Remove object', fai: () => runAI('inpaint', { box: selBox, ellipse: selection.kind === 'ellipse' }, 'Removing…') },
        { testo: 'Generative fill…', fai: () => setDialog('fill') },
        { testo: 'Deselect', tasti: 'Ctrl+D', fai: () => setSelection(null) }, '-')
    }
    if (n) {
      out.push({ titolo: uno ? uno.name : `${n} layers` },
        ...(uno?.type === 'text' ? [{ testo: 'Edit text', tasti: 'Enter', fai: () => { setTool('move'); setEditing({ id: uno.id }) } }] : []),
        { testo: 'Cut', tasti: 'Ctrl+X', fai: () => A.copia(true) }, { testo: 'Copy', tasti: 'Ctrl+C', fai: () => A.copia(false) },
        { testo: 'Paste', tasti: 'Ctrl+V', fai: A.incolla }, { testo: 'Duplicate', tasti: 'Ctrl+J', fai: A.duplica },
        { testo: 'Delete', tasti: 'Del', pericolo: true, fai: A.elimina }, '-',
        { testo: 'Bring to front', tasti: 'Ctrl+Shift+]', fai: () => A.ordina('top') }, { testo: 'Bring forward', tasti: 'Ctrl+]', fai: () => A.ordina('up') },
        { testo: 'Send backward', tasti: 'Ctrl+[', fai: () => A.ordina('down') }, { testo: 'Send to back', tasti: 'Ctrl+Shift+[', fai: () => A.ordina('bottom') }, '-',
        { testo: 'Group', tasti: 'Ctrl+G', fai: A.raggruppa },
        ...(scelte.some(l => l.type === 'group') ? [{ testo: 'Ungroup', tasti: 'Ctrl+Shift+G', fai: A.separa }] : []))
      if (scelte.some(l => l.box)) out.push('-', { testo: 'Flip horizontal', fai: () => A.ribalta('h') }, { testo: 'Flip vertical', fai: () => A.ribalta('v') },
        { testo: 'Center on canvas', fai: () => A.allinea('center', 'middle') },
        ...(uno?.box ? [{ testo: 'Fit to canvas', fai: () => A.adatta(uno) }] : []),
        ...(uno?.rotation ? [{ testo: 'Reset rotation', fai: () => run('set_transform', { layer: uno.id, rotation: 0 }) }] : []))
      out.push('-', { testo: scelte.every(l => l.visible === false) ? 'Show' : 'Hide', fai: () => A.imposta({ visible: scelte.every(l => l.visible === false) }) },
        { testo: scelte.every(l => l.locked) ? 'Unlock' : 'Lock', fai: () => A.imposta({ locked: !scelte.every(l => l.locked) }) })
      if (uno && uno.type !== 'group') out.push({ testo: uno.clip ? 'Release clipping mask' : 'Clip to layer below', fai: () => run('set_layer', { layer: uno.id, clip: !uno.clip }) },
        { testo: 'Merge down', tasti: 'Ctrl+E', fai: A.fondi })
      if (uno && ['text', 'shape', 'paint', 'pixel', 'image'].includes(uno.type)) out.push({ testo: 'Rasterize', fai: () => run('rasterize_layer', { layer: uno.id }) })
      if (uno?.type === 'image') out.push({ testo: 'Remove background', fai: () => runAI('remove_background', { layer: uno.id }, 'Removing background…') },
        { testo: 'Edit with AI…', fai: () => openDialog('edit', { layer: uno.id }) })
      if (menu.sotto.length > 1) out.push('-', { titolo: 'Layers here' }, ...menu.sotto.slice(0, 6).map(l => ({ testo: l.name || l.id, fai: () => setSelectedId(l.id) })))
    } else {
      out.push({ testo: 'Paste', tasti: 'Ctrl+V', fai: A.incolla },
        ...(menu.p ? [{ testo: 'Add text here', fai: () => setEditing({ x: menu.p.x, y: menu.p.y }) }] : []),
        { testo: 'Import images…', fai: importFile }, { testo: 'Images from the web…', fai: () => setDialog('web') }, '-',
        { testo: 'Select all layers', tasti: 'Ctrl+A', fai: A.tutti },
        { testo: 'Fit in window', tasti: '0', fai: () => setZoom('fit') }, { testo: 'Actual size', tasti: '1', fai: () => setZoom(1) }, '-',
        { testo: 'Resize image…', fai: ridimensionaImmagine }, { testo: 'Export…', tasti: 'Ctrl+Shift+E', fai: () => setDialog('export') })
    }
    return out
  }
  const ridimensionaImmagine = async () => {
    const w = parseInt(await ask({ title: 'Resize image', label: 'Width (px)', value: String(project.width), azione: 'Resize', hint: 'Everything scales with it, proportions kept.' }), 10)
    if (w > 0) run('resize_image', { width: w })
  }

  // scorciatoie da tastiera, fuori dai campi di testo e dalle finestre (elenco in Dialogs.Shortcuts)
  useEffect(() => {
    const onKey = e => {
      if (inCampo(e.target) || finestraAperta() || e.defaultPrevented) return
      const k = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey, sh = e.shiftKey
      const fai = f => { e.preventDefault(); f() }
      if (e.key === '?' || e.key === 'F1') return fai(() => setDialog('shortcuts'))
      if (ctrl && k === 'o') return fai(openFile)
      if (!project) return
      if (ctrl && !e.altKey) {
        if (k === 'z') fai(() => run(sh ? 'redo' : 'undo', {}))
        else if (k === 'y') fai(() => run('redo', {}))
        else if (k === 's') fai(() => save(sh))
        else if (k === 'a') fai(A.tutti)
        else if (k === 'd') fai(() => { if (selection) setSelection(null); else setSelectedIds([]) })
        else if (k === 'j') fai(A.duplica)
        else if (k === 'g') fai(sh ? A.separa : A.raggruppa)
        else if (k === 'e') fai(sh ? () => setDialog('export') : A.fondi)
        // e.code: con Shift, o su una tastiera italiana, il carattere e' un altro
        else if (k === ']' || e.code === 'BracketRight') fai(() => A.ordina(sh ? 'top' : 'up'))
        else if (k === '[' || e.code === 'BracketLeft') fai(() => A.ordina(sh ? 'bottom' : 'down'))
        else if (k === '0') fai(() => setZoom('fit'))
        else if (k === '1') fai(() => setZoom(1))
        else if (k === '+' || k === '=') fai(() => ingrandisci(1.25))
        else if (k === '-') fai(() => ingrandisci(0.8))
        return
      }
      if (e.altKey) return
      const freccia = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[k]
      if (freccia) { if (scelte.length) fai(() => spingi(freccia[0] * (sh ? 10 : 1), freccia[1] * (sh ? 10 : 1))) }
      else if (k === 'escape') { if (selection) setSelection(null); else setSelectedIds([]) }
      else if (k === 'delete' || k === 'backspace') fai(A.elimina)
      else if (k === 'enter' && selLayer?.type === 'text' && !selLayer.locked) fai(() => { setTool('move'); setEditing({ id: selLayer.id }) })
      else if (k === '+' || k === '=') ingrandisci(1.25)
      else if (k === '-') ingrandisci(0.8)
      else if (k === '0') setZoom('fit')
      else if (k === '1') setZoom(1)
      else if (k === '[' || k === ']' || k === ',' || k === '.') {
        const su = k === ']' || k === '.'
        setOpts(o => ({ ...o, size: clamp(su ? Math.max(o.size + 1, Math.round(o.size * 1.2)) : Math.min(o.size - 1, Math.round(o.size / 1.2)), 1, 400) }))
      } else {
        const t = TOOLS.find(x => x[3] === k)
        if (t && !e.repeat) setTool(t[0])
      }
    }
    // copia, taglia e incolla passano dagli eventi del browser: danno gli appunti senza chiedere permessi
    const appunti = e => {
      if (inCampo(e.target) || finestraAperta() || editing) return
      if (e.type === 'paste') { e.preventDefault(); ricevi(e.clipboardData, true); return }
      if (!project || !selectedIds.length || String(window.getSelection?.() || '')) return
      e.preventDefault()
      const segno = nuovoSegno()
      e.clipboardData.setData('text/plain', segno)
      segna(e.type === 'cut', segno)
    }
    window.addEventListener('keydown', onKey)
    for (const t of ['copy', 'cut', 'paste']) window.addEventListener(t, appunti)
    return () => {
      window.removeEventListener('keydown', onKey)
      for (const t of ['copy', 'cut', 'paste']) window.removeEventListener(t, appunti)
    }
  })

  const set = (k, v) => setOpts(o => ({ ...o, [k]: v }))
  // look dell'utente: salvati dai filtri di un livello, valgono in ogni documento
  const saveLook = async () => {
    const name = await ask({ title: 'Save as my look', label: 'Name', value: '', azione: 'Save', hint: `The filters of “${selLayer.name}”, ready for any document.` })
    if (!name) return
    try { const r = await api('/api/looks', { body: { name, layer: selLayer.id } }); setSt(s => ({ ...s, looks: r.looks })) } catch (e) { setErr(e.message) }
  }
  const deleteLook = async name => {
    try { const r = await api(`/api/looks/${encodeURIComponent(name)}`, { method: 'DELETE' }); setSt(s => ({ ...s, looks: r.looks })) } catch (e) { setErr(e.message) }
  }
  const selBox = selection?.box
  const chiudiMenu = useCallback(() => setMenu(null), [])

  return (
    <div className="app" onDragOver={e => e.preventDefault()} onDrop={onDrop}>
      <header className="topbar">
        <img src="./logo.svg" alt="" className="logo" /><b className="brand">pedit</b>
        <button onClick={() => setDialog('new')}>New</button>
        <button onClick={openFile} title="Open a photo or a document (Ctrl+O)">Open</button>
        <button disabled={!project} onClick={() => save()} title="Save (Ctrl+S), save as (Ctrl+Shift+S)">Save</button>
        <span className="sep" />
        <button className="icon-btn" disabled={!project?.undo} title="Undo (Ctrl+Z)" onClick={() => run('undo', {})}><Icon name="undo" /></button>
        <button className="icon-btn" disabled={!project?.redo} title="Redo (Ctrl+Y)" onClick={() => run('redo', {})}><Icon name="redo" /></button>
        <span className="sep" />
        <button disabled={!project} onClick={importFile} title="Add images as layers"><Icon name="image" size={15} /> Import</button>
        <button disabled={!st} onClick={() => setDialog('web')} title="Search images on the web, or take them from a page. You can also paste or drag them here."><Icon name="globe" size={15} /> Web</button>
        <button disabled={!project} onClick={() => setDialog('generate')}><Icon name="sparkle" size={15} /> Generate</button>
        <button disabled={!project} onClick={() => runAI('auto_enhance', {}, 'Enhancing…')}><Icon name="wand" size={15} /> Auto enhance</button>
        <button title="Online AI models: API keys and which model does what" onClick={() => setDialog('services')}><Icon name="gear" size={15} /> AI models</button>
        <span className="grow" />
        {project && <span className="docname">{project.name}{st.path ? '' : ' (unsaved)'}</span>}
        <button className="icon-btn" title="Keyboard shortcuts (?)" onClick={() => setDialog('shortcuts')}><Icon name="keyboard" /></button>
        <button className="primary" disabled={!project} title="Export (Ctrl+Shift+E)" onClick={() => setDialog('export')}>Export</button>
      </header>

      <div className="optbar">
        {tool === 'brush' || tool === 'eraser' ? <>
          {tool === 'brush' && <label>Color <input type="color" value={opts.color} onChange={e => set('color', e.target.value)} /></label>}
          <label>Size <input type="range" min={1} max={400} value={opts.size} onChange={e => set('size', +e.target.value)} /> {opts.size}px</label>
          <label>Hardness <input type="range" min={0} max={1} step={0.05} value={opts.hardness} onChange={e => set('hardness', +e.target.value)} /></label>
          <label>Opacity <input type="range" min={0.05} max={1} step={0.05} value={opts.opacity} onChange={e => set('opacity', +e.target.value)} /></label>
          {selLayer && !['paint', 'pixel'].includes(selLayer.type) && <label title="Paint on the selected layer's mask instead of pixels">
            Paint on <select value={opts.onMask ? 'mask' : 'layer'} onChange={e => set('onMask', e.target.value === 'mask')}>
              <option value="layer">new paint</option><option value="mask">mask of “{selLayer.name}”</option></select></label>}
          {maskMode && tool === 'brush' && <select value={opts.maskOp} onChange={e => set('maskOp', e.target.value)}>
            <option value="hide">hide (black)</option><option value="reveal">reveal (white)</option></select>}
          <span className="hint">{maskMode ? (tool === 'eraser' ? 'Eraser reveals the mask.' : 'Painting the mask: nothing is deleted.')
            : selLayer?.type === 'pixel' ? 'Paints whole cells of the pixel layer (size and hardness do not apply).'
              : 'Paints on the selected paint layer, or a new one.'}</span>
        </> : tool === 'clone' || tool === 'spot' ? <>
          <label>Size <input type="range" min={2} max={400} value={opts.size} onChange={e => set('size', +e.target.value)} /> {opts.size}px</label>
          {tool === 'clone' && <>
            <label>Hardness <input type="range" min={0} max={1} step={0.05} value={opts.hardness} onChange={e => set('hardness', +e.target.value)} /></label>
            <label title="Healing brush: copy the texture, keep the light and color of where you paint">
              <input type="checkbox" checked={opts.heal} onChange={e => set('heal', e.target.checked)} /> Heal</label>
            <span className="hint">{clone ? `Source ${Math.round(clone.src.x)}, ${Math.round(clone.src.y)}${clone.offset ? ' · aligned' : ''}` : 'Alt+click to set the source.'}</span>
            {clone && <button onClick={() => setClone(null)}>Reset source</button>}
          </>}
          {tool === 'spot' && <span className="hint">Paint over a blemish or a small object: it is removed on a new layer.</span>}
        </> : tool === 'shape' ? <>
          <select value={opts.shape} onChange={e => set('shape', e.target.value)}><option>rect</option><option>ellipse</option></select>
          <label>Fill <input type="color" value={opts.fill} onChange={e => set('fill', e.target.value)} /></label>
          <label><input type="checkbox" checked={opts.strokeOn} onChange={e => set('strokeOn', e.target.checked)} /> Stroke</label>
          <input type="color" value={opts.stroke} onChange={e => set('stroke', e.target.value)} />
          <label>Radius <input type="number" value={opts.radius} onChange={e => set('radius', +e.target.value)} /></label>
        </> : tool === 'text' ? <>
          <label>Size <input type="number" value={opts.textSize} onChange={e => set('textSize', +e.target.value)} /></label>
          <label>Color <input type="color" value={opts.textColor} onChange={e => set('textColor', e.target.value)} /></label>
          <select value={opts.font} onChange={e => set('font', e.target.value)}>{['sans', 'serif', 'mono', 'display', 'handwriting'].map(f => <option key={f}>{f}</option>)}</select>
          <label><input type="checkbox" checked={opts.bold} onChange={e => set('bold', e.target.checked)} /> Bold</label>
          <span className="hint">Click on the image and type; click a text to change it. Ctrl+Enter confirms, Esc cancels.</span>
        </> : selection ? <>
          <span className="tag">{selection.kind} {selBox.join(' · ')}</span>
          {selection.crop && <button className="primary" onClick={() => { run('crop_canvas', { x: selBox[0], y: selBox[1], width: selBox[2], height: selBox[3] }); setSelection(null) }}>Crop to selection</button>}
          <button disabled={!selLayer} onClick={() => run('set_mask', { layer: selectedId, kind: selection.kind, box: selBox, feather: 8 })}>Mask layer</button>
          <button onClick={() => runAI('inpaint', { box: selBox, ellipse: selection.kind === 'ellipse' }, 'Removing…')}><Icon name="wand" size={14} /> Remove object</button>
          <button onClick={() => setDialog('fill')}><Icon name="sparkle" size={14} /> Generative fill</button>
          <button onClick={() => openDialog('edit', { box: selBox })} title="Image-to-image on this area"><Icon name="sparkle" size={14} /> Edit area with AI</button>
          <button onClick={() => openDialog('describe', { box: selBox })}>Describe</button>
          <button onClick={() => setSelection(null)}>Deselect</button>
        </> : <span className="hint">{tool === 'move' ? selectedIds.length > 1 ? `${selectedIds.length} layers selected: drag or use the arrows to move them together.`
          : 'Drag to move, handles to resize and rotate, Shift+click to select more, right-click for the menu.' :
          ['marquee', 'ellipse', 'crop'].includes(tool) ? 'Drag on the image to select an area.' : ''}</span>}
        {busy && <span className="busy">{busy}</span>}
      </div>

      <div className="main">
        <nav className="toolbar" aria-label="Tools">
          {TOOLS.map(([id, icon, title]) => (
            <button key={id} className={'tool-btn' + (tool === id ? ' on' : '')} title={title} onClick={() => setTool(id)}>
              <Icon name={icon} />
            </button>))}
        </nav>

        <section className="center">
          {!st ? <div className="welcome"><p className="hint">Loading…</p></div> : project
            ? <Canvas project={project} revision={st.revision} tool={tool} toolOpts={opts} selection={selection}
              setSelection={setSelection} selectedIds={selectedIds} setSelectedIds={setSelectedIds} run={run} runBatch={runBatch}
              zoom={zoom} setZoom={setZoom} cursorRef={cursorRef} onAI={runAI} onMenu={apriMenu} nudge={nudge}
              editing={editing} setEditing={v => { setEditing(v); if (!v && tool === 'text') setTool('move') }}
              maskMode={maskMode} clone={clone} setClone={setClone} />
            : <div className="welcome">
              <img src="./logo.svg" alt="" width={72} />
              <h1>pedit</h1>
              <p>A layered image editor that an AI can use for you — and you can always take the mouse back.</p>
              <div className="row">
                <button className="primary" onClick={() => setDialog('new')}>New document</button>
                <button onClick={openFile}>Open a photo or document</button>
              </div>
              <p className="hint">…or drop an image here, paste one with Ctrl+V, or <button className="link" onClick={() => setDialog('web')}>find one on the web</button>.</p>
            </div>}
          {err ? <div className="toast" role="alert" title="Click to close" onClick={() => setErr('')}>{err}</div>
            : note && <div className="toast ok" role="status" onClick={() => setNote('')}>{note}</div>}
        </section>

        <aside className="side">
          <div className="tabs">
            {[['layers', 'Layers'], ['looks', 'Looks'], ['versions', 'Versions'], ['chat', 'Assistant']].map(([id, label]) => (
              <button key={id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}>{label}</button>))}
          </div>
          {tab === 'layers' && project && <>
            <Layers project={project} selectedIds={selectedIds} setSelectedIds={setSelectedIds} run={run} azioni={A} onMenu={apriMenu} />
            <Properties project={project} layer={selLayer} catalog={st.effects || []} run={run} selection={selection} onAI={runAI}
              blendModes={st.blend_modes} openDialog={openDialog} maskMode={maskMode && ['brush', 'eraser'].includes(tool)}
              quanti={selectedIds.length} azioni={A} onResizeImage={ridimensionaImmagine} />
          </>}
          {tab === 'looks' && project && <div className="looks">
            <p className="hint">{selLayer ? `Applies to “${selLayer.name}”.` : 'Applies to the whole image as an adjustment layer.'}</p>
            <div className="look-grid">
              {(st.looks || []).map(l => (
                <button key={l.name} className={'look' + (l.user ? ' mine' : '')} onClick={() => run('apply_look', { name: l.name, layer: selLayer && selLayer.type !== 'adjustment' ? selLayer.id : null })}>
                  <b>{titleCase(l.name)}</b><small>{l.desc}</small>
                  {l.user && <span className="look-del" title="Delete this look of yours" onClick={e => { e.stopPropagation(); deleteLook(l.name) }}>✕</span>}</button>))}
            </div>
            {selLayer?.effects?.length > 0 && <button onClick={saveLook} title="Reuse these filters in any document">Save “{selLayer.name}” filters as my look</button>}
            <h5>Adjustment layers</h5>
            <div className="row wrap">
              {(st.effects || []).filter(e => e.kind === 'filter' && e.group === 'color' && e.name !== 'color_match').map(e => (
                <button key={e.name} onClick={() => run('add_adjustment', { type: e.name }).then(r => r?.result?.id && setSelectedId(r.result.id))}>{titleCase(e.name)}</button>))}
            </div>
          </div>}
          {tab === 'versions' && project && <Versions revision={st.revision} run={run} />}
          {/* sempre montata: cambiando scheda la conversazione e il turno in corso restano */}
          <Chat hidden={tab !== 'chat'} llm={llm} setLlm={setLlm} selection={selection} selectedLayer={selLayer}
            docPath={st?.path} chatId={st?.chat_id} home={st?.home} dialogo={!!st?.dialogo} />
        </aside>
      </div>

      <footer className="status">
        {project ? <>
          <span>{project.width}×{project.height}px</span>
          {zoom !== 'fit' && <span>{Math.round(zoom * 100)}%</span>}
          <button className="link" onClick={() => setZoom('fit')}>fit</button>
          <button className="link" onClick={() => setZoom(1)}>100%</button>
          <span ref={cursorRef} className="coordinate" />
          <span className="grow" />
          {st.mcp && <span className="hint" title="Any MCP client can edit this document live">MCP: {st.mcp}</span>}
        </> : <><span className="hint">pedit {st?.version}</span><span className="grow" /></>}
        <a className="credit" href="https://metiu.xyz/" target="_blank" rel="noreferrer">made by metiu.xyz</a>
      </footer>

      {dialog === 'new' && <NewDoc presets={st?.presets} home={st?.home} dialogo={!!st?.dialogo} onCreate={create} onClose={() => setDialog(null)} />}
      {dialog === 'open' && <Browse mode="open" home={st?.home} onPick={openPath} onClose={() => setDialog(null)} />}
      {dialog === 'export' && <Export project={project} home={st?.home} formats={st?.formats} dialogo={!!st?.dialogo} onClose={() => setDialog(null)}
        onDone={r => { setDialog(null); setNote(`Exported ${r.width}×${r.height} → ${r.path}`) }} />}
      {dialog === 'generate' && <AIPrompt title="Generate image" task="generate" services={services}
        placeholder="a misty pine forest at dawn, cinematic light" hint="Lands on a new layer." onClose={() => setDialog(null)}
        onSettings={() => setDialog('services')}
        onRun={(p, backend) => { setDialog(null); runAI('generate_image', { prompt: p, backend }, 'Generating…') }} />}
      {dialog === 'fill' && selection && <AIPrompt title="Generative fill" task="inpaint" services={services} placeholder="a wooden bench"
        hint="Fills the selection; the result is a new layer with a soft mask." onClose={() => setDialog(null)}
        onSettings={() => setDialog('services')}
        onRun={(p, backend) => { setDialog(null); runAI('inpaint', { box: selBox, prompt: p, ellipse: selection.kind === 'ellipse', backend }, 'Filling…') }} />}
      {dialog === 'edit' && <AIPrompt title={dialogData?.layer ? 'Edit layer with AI' : 'Edit with AI'} task="edit" services={services} strength
        placeholder="make it a snowy winter evening" onClose={() => setDialog(null)} onSettings={() => setDialog('services')}
        hint="Image-to-image. Low strength keeps the picture, high reinvents it. The result is a new layer above; the original stays."
        onRun={(p, backend, strength) => { setDialog(null); runAI('edit_image', { prompt: p, backend, strength, ...dialogData }, 'Editing…') }} />}
      {dialog === 'expand' && project && <Expand project={project} services={services} onClose={() => setDialog(null)}
        onRun={b => { setDialog(null); runAI('expand_canvas', b, 'Expanding…') }} />}
      {dialog === 'describe' && <Describe target={dialogData || {}} services={services} onClose={() => setDialog(null)}
        onSettings={() => setDialog('services')} />}
      {dialog === 'web' && <WebImages onClose={() => setDialog(null)} onSettings={() => setDialog('services')} onAdd={addUrl} />}
      {dialog === 'shortcuts' && <Shortcuts tools={TOOLS} onClose={() => setDialog(null)} />}
      {chiede && <Prompt {...chiede} onDone={v => { chiede.ok(v); setChiede(null) }} />}
      {menu && project && <Menu x={menu.x} y={menu.y} voci={vociMenu()} onClose={chiudiMenu} />}
      {dialog === 'services' && <AIServices services={services} onSaved={setServices} onClose={() => setDialog(null)} />}
      {question && <Questions key={question.id} q={question} onAnswer={risposte => {
        api(`/api/domanda/${question.id}`, { body: { risposte } }).catch(() => {}); setQuestion(null)
      }} />}
    </div>
  )
}
