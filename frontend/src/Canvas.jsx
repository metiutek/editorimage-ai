// La tela: l'immagine renderizzata dal server (identica all'export) e sopra uno
// strato SVG in coordinate del documento per selezioni, riquadri e pennellate.
// Ogni gesto finisce in un'operazione di Store. Mentre si trascina non si chiede un
// render per ogni movimento: il server da' una volta lo sfondo senza il livello e il
// livello da solo ("fantasma"), e qui si sposta quello con una matrice.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { aggancia, dentro, ingombro, matrice, radici, ridimensiona, ruotaVerso, sottoIlPunto, spostabile, unione } from './geometria.js'
import { addPoint, boxArr, cellsOf, findLayer, fitScale, flatLayers, rectFrom } from './util.js'

const PENNELLI = ['brush', 'eraser', 'clone', 'spot']
const FONT = { sans: 'sans-serif', serif: 'serif', mono: 'monospace', display: 'Impact, sans-serif', handwriting: 'cursive' }
const ANGOLI = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
const LATI = [[0, -1], [1, 0], [0, 1], [-1, 0]]
const IDENTITA = [1, 0, 0, 1, 0, 0]
// maniglie di un livello: una forma si deforma, una foto no, un testo cambia larghezza e va a capo
const maniglie = ly => (ly.type === 'shape' ? [...ANGOLI, ...LATI] : ly.type === 'text' ? [...ANGOLI, [1, 0], [-1, 0]] : ANGOLI)
const cursoreManiglia = ([hx, hy], rot) =>
  ['ew', 'nwse', 'ns', 'nesw'][((Math.round((Math.atan2(hy, hx) * 180 / Math.PI + (rot || 0)) / 45) % 4) + 4) % 4] + '-resize'

export default function Canvas({ project, revision, tool, toolOpts, selection, setSelection, selectedIds,
  setSelectedIds, run, runBatch, zoom, setZoom, cursorRef, onAI, maskMode, clone, setClone, onMenu, nudge, editing, setEditing }) {
  const viewRef = useRef(null)
  const svgRef = useRef(null)
  const cerchioRef = useRef(null)
  const ancora = useRef(null)
  const [view, setView] = useState({ w: 800, h: 600 })
  const [shown, setShown] = useState(null)
  const [wanted, setWanted] = useState(null)
  const [spazio, setSpazio] = useState(false)
  const latest = useRef(null)
  const caricata = useRef(null)   // l'ultima anteprima arrivata davvero
  const [drag, setDragState] = useState(null)
  // il gesto vive anche in un ref: pointerup puo' arrivare prima del render che vede l'ultimo move
  const dragRef = useRef(null)
  const setDrag = v => {
    dragRef.current = typeof v === 'function' ? v(dragRef.current) : v
    setDragState(dragRef.current)
  }
  // anteprima dal vivo: { gesto, base, img, box, m, lasciato }
  const [vivo, setVivoState] = useState(null)
  const vivoRef = useRef(null)
  const gesto = useRef(0)
  const setVivo = v => {
    const prima = vivoRef.current
    vivoRef.current = v
    if (prima?.img && prima.img !== v?.img) URL.revokeObjectURL(prima.img)
    setVivoState(v)
  }
  const W = project?.width || 1, H = project?.height || 1

  useLayoutEffect(() => {
    const el = viewRef.current
    if (!el) return
    const ro = new ResizeObserver(() => setView({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const fit = fitScale(W, H, view.w, view.h)
  const scale = zoom === 'fit' ? fit : zoom
  const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1
  const reqW = Math.min(W, Math.ceil(W * scale * dpr / 64) * 64)

  // si precarica la nuova anteprima e si sostituisce solo quando e' pronta: niente lampi
  useEffect(() => {
    if (!project) return
    const src = `/api/render?w=${reqW}&rev=${revision}&fast=1`
    setWanted(src)
    latest.current = src
    const img = new Image()
    // un'anteprima vecchia che arriva dopo la nuova non deve sostituirla
    const done = () => {
      if (latest.current !== src) return
      caricata.current = src
      setShown(src)
      if (vivoRef.current?.lasciato) setVivo(null)
    }
    img.onload = done
    img.onerror = done
    img.src = src
  }, [revision, reqW, !!project])
  useEffect(() => () => setVivo(null), [])

  // Ctrl+rotella: serve un ascoltatore non passivo, o il browser ingrandisce tutta la pagina
  const scalaRef = useRef(scale)
  scalaRef.current = scale
  useEffect(() => {
    const el = viewRef.current
    if (!el) return
    const rotella = e => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      const r = svgRef.current?.getBoundingClientRect()
      const ora = scalaRef.current
      if (r) ancora.current = { x: (e.clientX - r.left) / ora, y: (e.clientY - r.top) / ora, cx: e.clientX, cy: e.clientY }
      setZoom(clampZoom(ora * Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) * 0.0025)))
    }
    el.addEventListener('wheel', rotella, { passive: false })
    return () => el.removeEventListener('wheel', rotella)
  }, [setZoom])
  // il punto sotto il mouse resta sotto il mouse
  useLayoutEffect(() => {
    const a = ancora.current, el = viewRef.current, r = svgRef.current?.getBoundingClientRect()
    ancora.current = null
    if (!a || !el || !r) return
    el.scrollLeft += r.left + a.x * scale - a.cx
    el.scrollTop += r.top + a.y * scale - a.cy
  }, [scale])

  // barra spaziatrice = mano; Esc annulla il gesto in corso
  useEffect(() => {
    const giu = e => {
      if (e.key === 'Escape' && dragRef.current) { e.stopImmediatePropagation(); annulla() }
      if (e.code !== 'Space' || /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(e.target.tagName) || document.querySelector('.modal-bg')) return
      e.preventDefault()
      setSpazio(true)
    }
    const su = e => e.code === 'Space' && setSpazio(false)
    const via = () => setSpazio(false)
    window.addEventListener('keydown', giu, true)
    window.addEventListener('keyup', su)
    window.addEventListener('blur', via)
    return () => { window.removeEventListener('keydown', giu, true); window.removeEventListener('keyup', su); window.removeEventListener('blur', via) }
  }, [])
  const annulla = () => { setDrag(null); if (!vivoRef.current?.lasciato) { gesto.current++; setVivo(null) } }

  // chiede sfondo e fantasma; se il gesto finisce prima che arrivino non si vede niente di strano
  const preparaVivo = async (ids, soloSfondo = false) => {
    const mio = ++gesto.current
    const chi = ids.join(',')
    const base = `/api/render?w=${reqW}&rev=${revision}&fast=1&skip=${chi}`
    try {
      const [, f] = await Promise.all([
        new Promise((ok, no) => { const i = new Image(); i.onload = ok; i.onerror = no; i.src = base }),
        soloSfondo ? null : fetch(`/api/ghost?ids=${chi}&w=${reqW}&rev=${revision}`),
      ])
      if (f && f.status !== 200) return
      const img = f ? URL.createObjectURL(await f.blob()) : null
      if (gesto.current !== mio) { if (img) URL.revokeObjectURL(img); return }
      setVivo({ gesto: mio, base, img, box: f ? f.headers.get('X-Pedit-Box').split(',').map(Number) : null, m: IDENTITA })
    } catch { /* senza anteprima dal vivo restano i riquadri */ }
  }
  // il gesto e' finito: il fantasma resta dov'e' finche' non arriva il render nuovo
  const lascia = (m, esito) => {
    const manca = esito && esito.revision !== revision && caricata.current?.includes(`rev=${revision}&`)
    if (vivoRef.current?.gesto === gesto.current && manca) setVivo({ ...vivoRef.current, m, lasciato: true })
    else if (vivoRef.current) setVivo(null)
    gesto.current++
  }

  const editId = editing?.id || null
  useEffect(() => {
    if (editId) preparaVivo([editId], true)
  }, [editId])

  if (!project) return <div className="canvas-view" ref={viewRef} />

  const layers = project.layers || []
  const scelti = flatLayers(layers).filter(l => selectedIds.includes(l.id))
  const sel = findLayer(layers, selectedIds[selectedIds.length - 1])
  // pennello e gomma su un livello pixel colorano celle intere
  const pixelPaint = !maskMode && sel?.type === 'pixel' && !sel.locked && (tool === 'brush' || tool === 'eraser')

  const toDoc = e => {
    const r = svgRef.current.getBoundingClientRect()
    return { x: (e.clientX - r.left) / scale, y: (e.clientY - r.top) / scale }
  }
  const contiene = (ly, p) => (ly.box ? dentro(ly.box, ly.rotation, p) : !!ingombro(ly) && dentro(ingombro(ly), 0, p))

  const down = e => {
    if (editing || e.button === 2) return
    const p = toDoc(e)
    if (e.button === 1 || spazio || (tool === 'hand' && e.button === 0)) {
      e.preventDefault()
      e.currentTarget.setPointerCapture(e.pointerId)
      setDrag({ kind: 'pan', sx: e.clientX, sy: e.clientY, l: viewRef.current.scrollLeft, t: viewRef.current.scrollTop })
      return
    }
    if (e.button !== 0) return
    e.currentTarget.setPointerCapture(e.pointerId)
    if (tool === 'move') {
      const h = e.target.dataset?.h
      if (h && sel?.box) {
        setDrag({ kind: h === 'rot' ? 'rotate' : 'resize', h: h === 'rot' ? null : h.split(',').map(Number), start: p, cur: p,
          box: sel.box, rot: sel.rotation || 0, box1: sel.box, rot1: sel.rotation || 0, ly: sel })
        return
      }
      const sotto = sottoIlPunto(layers, p)[0]
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        if (sotto) setSelectedIds(selectedIds.includes(sotto.id) ? selectedIds.filter(i => i !== sotto.id) : [...selectedIds, sotto.id])
        else setDrag({ kind: 'lazo', start: p, cur: p, prima: selectedIds })
        return
      }
      // dentro la selezione si trascina la selezione; un clic fermo prende il livello piu' in alto
      const suScelti = scelti.some(l => contiene(l, p))
      if (!suScelti) setSelectedIds(sotto ? [sotto.id] : [])
      const chi = suScelti ? radici(layers, selectedIds).filter(spostabile) : sotto && spostabile(sotto) ? [sotto] : []
      if (chi.length) setDrag({ kind: 'move', start: p, cur: p, ids: chi.map(l => l.id), box: unione(chi.map(ingombro)), clic: sotto?.id || null, dx: 0, dy: 0, guide: [] })
      else setDrag({ kind: 'lazo', start: p, cur: p, prima: [], clic: sotto?.id })
    } else if (tool === 'brush' || tool === 'eraser' || tool === 'spot') {
      setDrag({ kind: 'stroke', points: [[p.x, p.y]] })
    } else if (tool === 'clone') {
      if (e.altKey) { setClone({ src: p, offset: null }); return }
      if (!clone) return
      setDrag({ kind: 'stroke', points: [[p.x, p.y]] })
    } else if (tool === 'text') {
      e.preventDefault()   // il fuoco deve andare alla casella di testo, non tornare alla pagina
      const t = sottoIlPunto(layers, p).find(l => l.type === 'text' && !l.locked)
      if (t) setSelectedIds([t.id])
      setEditing(t ? { id: t.id } : { x: p.x, y: p.y })
    } else if (['marquee', 'ellipse', 'crop'].includes(tool) && selection && dentro(selection.box, 0, p)) {
      setDrag({ kind: 'selmove', start: p, cur: p, box: selection.box })
    } else if (['marquee', 'ellipse', 'crop', 'shape'].includes(tool)) {
      setDrag({ kind: 'rect', start: p, cur: p })
    }
  }

  // Shift = quadrato o cerchio
  const quadrato = (a, p, on) => {
    if (!on) return p
    const l = Math.max(Math.abs(p.x - a.x), Math.abs(p.y - a.y))
    return { x: a.x + Math.sign(p.x - a.x || 1) * l, y: a.y + Math.sign(p.y - a.y || 1) * l }
  }

  const move = e => {
    const p = toDoc(e)
    if (cursorRef?.current) cursorRef.current.textContent = `x ${Math.round(p.x)} · y ${Math.round(p.y)}`
    if (cerchioRef.current) {
      cerchioRef.current.setAttribute('cx', p.x)
      cerchioRef.current.setAttribute('cy', p.y)
      cerchioRef.current.style.display = ''
    }
    const drag = dragRef.current
    if (!drag) return
    if (drag.kind === 'stroke') { setDrag(d => ({ ...d, points: addPoint(d.points, p, Math.max(1, 2 / scale)) })); return }
    if (drag.kind === 'pan') {
      viewRef.current.scrollLeft = drag.l - (e.clientX - drag.sx)
      viewRef.current.scrollTop = drag.t - (e.clientY - drag.sy)
      return
    }
    if (drag.kind === 'rect') { setDrag({ ...drag, cur: quadrato(drag.start, p, e.shiftKey) }); return }
    let dx = p.x - drag.start.x, dy = p.y - drag.start.y
    // sotto i 3 px a schermo e' un clic con la mano che trema
    if (!drag.mosso && Math.hypot(dx, dy) * scale < 3) return
    const d = { ...drag, cur: p, mosso: true }
    if (!drag.mosso && ['move', 'resize', 'rotate'].includes(d.kind)) {
      d.copia = d.kind === 'move' && e.altKey
      preparaVivo(d.ids || [d.ly.id])
    }
    if (d.kind === 'move') {
      if (e.shiftKey) { if (Math.abs(dx) > Math.abs(dy)) dy = 0; else dx = 0 }
      dx = Math.round(dx); dy = Math.round(dy)
      d.guide = []
      if (!e.ctrlKey && !e.metaKey) {
        const mossi = new Set(d.ids)
        const altri = layers.filter(l => l.visible !== false && !mossi.has(l.id) && !['fill', 'adjustment'].includes(l.type)).map(ingombro).filter(Boolean)
        const g = aggancia([d.box[0] + dx, d.box[1] + dy, d.box[2], d.box[3]], altri, W, H, 6 / scale)
        if (!(e.shiftKey && dx === 0)) dx += g.dx
        if (!(e.shiftKey && dy === 0)) dy += g.dy
        d.guide = g.guide.filter(x => !e.shiftKey || (x.asse === 'x' ? dx !== 0 : dy !== 0))
      }
      d.dx = dx; d.dy = dy
    } else if (d.kind === 'resize') {
      const forma = d.ly.type === 'shape'
      const testoLato = d.ly.type === 'text' && !d.h[1]
      d.box1 = ridimensiona(d.box, d.rot, d.h, { x: dx, y: dy },
        { proporzioni: forma ? e.shiftKey : !testoLato, dalCentro: e.altKey, minimo: testoLato ? 12 : 4 })
    } else if (d.kind === 'rotate') d.rot1 = ruotaVerso(d.box, d.rot, d.start, p, e.shiftKey ? 15 : 0)
    setDrag(d)
  }

  const matriceGesto = d => (!d ? IDENTITA : d.kind === 'move' ? [1, 0, 0, 1, d.dx, d.dy]
    : d.box1 ? matrice(d.box, d.rot, d.box1, d.rot1) : IDENTITA)

  const up = async e => {
    if (dragRef.current && e && e.clientX !== undefined) move(e)
    const d = dragRef.current
    setDrag(null)
    if (!d) return
    if (d.kind === 'move') {
      if (!d.mosso) { if (d.clic && !(selectedIds.length === 1 && selectedIds[0] === d.clic)) setSelectedIds([d.clic]); return }
      if (!d.dx && !d.dy) { annulla(); return }
      const r = d.copia
        ? await runBatch(d.ids.map(layer => ({ op: 'duplicate_layer', args: { layer, dx: d.dx, dy: d.dy } })))
        : await run('nudge_layers', { layers: d.ids, dx: d.dx, dy: d.dy })
      if (d.copia && r) setSelectedIds(r.result.map(x => x.id))
      // di una copia l'originale resta al suo posto: lo sfondo senza di lui sarebbe sbagliato
      lascia(matriceGesto(d), d.copia ? null : r)
    } else if (d.kind === 'resize') {
      if (!d.mosso) return
      const [x, y, w, h] = d.box1.map(n => Math.round(n * 100) / 100), k = d.ly.scale || 1, layer = d.ly.id
      const r = d.ly.type === 'shape'
        ? await runBatch([{ op: 'set_shape', args: { layer, w: w / k, h: h / k } }, { op: 'set_transform', args: { layer, x, y } }])
        : d.ly.type === 'text' && !d.h[1]
          ? await runBatch([{ op: 'set_text', args: { layer, max_width: w / k } }, { op: 'set_transform', args: { layer, x } }])
          : await run('set_transform', { layer, x, y, width: w })
      // il testo che va a capo non somiglia a quello stirato: meglio aspettare il render
      lascia(matriceGesto(d), d.ly.type === 'text' && !d.h[1] ? null : r)
    } else if (d.kind === 'rotate') {
      if (d.mosso) lascia(matriceGesto(d), await run('set_transform', { layer: d.ly.id, rotation: d.rot1 }))
    } else if (d.kind === 'lazo') {
      if (!d.mosso) return
      const z = rectFrom(d.start, d.cur)
      const presi = layers.filter(l => {
        const b = l.visible !== false && !l.locked && !['fill', 'adjustment'].includes(l.type) && ingombro(l)
        return b && b[0] < z.x + z.w && b[0] + b[2] > z.x && b[1] < z.y + z.h && b[1] + b[3] > z.y
      }).map(l => l.id)
      setSelectedIds([...new Set([...d.prima, ...presi])])
    } else if (d.kind === 'selmove') {
      if (!d.mosso) { setSelection(null); return }
      setSelection({ ...selection, box: [Math.round(d.box[0] + d.cur.x - d.start.x), Math.round(d.box[1] + d.cur.y - d.start.y), d.box[2], d.box[3]] })
    } else if (d.kind === 'stroke') {
      const target = sel && sel.type === 'paint' && !sel.locked ? sel.id : null
      const o = toolOpts
      if (pixelPaint) {
        const line = cellsOf(sel, d.points)
        if (line.length) await run('pixel_paint', { layer: sel.id, line, color: tool === 'eraser' ? 'transparent' : o.color })
      } else if (tool === 'spot') {
        await onAI('inpaint', { points: d.points, size: o.size, feather: Math.max(2, o.size / 6) }, 'Healing…')
      } else if (tool === 'clone') {
        // allineato: lo spostamento si fissa alla prima pennellata e resta
        const off = clone.offset || [clone.src.x - d.points[0][0], clone.src.y - d.points[0][1]]
        if (!clone.offset) setClone({ ...clone, offset: off })
        await run('paint_stroke', { points: d.points, layer: target, size: o.size, hardness: o.hardness,
          opacity: o.opacity, clone: off, heal: o.heal })
      } else if (maskMode) {
        await run('mask_stroke', { layer: sel.id, points: d.points, mode: tool === 'eraser' ? 'reveal' : o.maskOp,
          size: o.size, hardness: o.hardness, opacity: o.opacity })
      } else {
        await run('paint_stroke', { points: d.points, layer: target, color: o.color, size: o.size,
          hardness: o.hardness, opacity: o.opacity, erase: tool === 'eraser' })
      }
    } else if (d.kind === 'rect') {
      const r = rectFrom(d.start, d.cur)
      if (r.w < 2 || r.h < 2) { if (tool !== 'shape') setSelection(null); return }
      if (tool === 'shape') {
        const res = await run('add_shape', { kind: toolOpts.shape, x: r.x, y: r.y, w: r.w, h: r.h,
          fill: toolOpts.fill, stroke: toolOpts.strokeOn ? toolOpts.stroke : null,
          stroke_width: toolOpts.strokeOn ? toolOpts.strokeWidth : 0, radius: toolOpts.radius })
        if (res?.result?.id) setSelectedIds([res.result.id])
      } else setSelection({ kind: tool === 'ellipse' ? 'ellipse' : 'rect', box: boxArr(r), crop: tool === 'crop' })
    }
  }

  const menu = e => {
    e.preventDefault()
    if (editing || dragRef.current) return
    const p = toDoc(e)
    const sotto = sottoIlPunto(layers, p)
    if (!scelti.some(l => contiene(l, p))) setSelectedIds(sotto.length ? [sotto[0].id] : [])
    onMenu?.({ x: e.clientX, y: e.clientY, p, sotto, area: !!selection && dentro(selection.box, 0, p) })
  }

  const doppio = e => {
    if (tool !== 'move') return
    const t = sottoIlPunto(layers, toDoc(e)).find(l => l.type === 'text' && !l.locked)
    if (t) { setSelectedIds([t.id]); setEditing({ id: t.id }) }
  }

  // riquadri della selezione, dove sono in questo momento del gesto
  const riquadri = scelti.map(l => {
    let box = l.box || ingombro(l), rot = l.box ? l.rotation || 0 : 0
    if (!box) return null
    const n = nudge && nudge.ids.includes(l.id) ? nudge : null
    if (drag?.kind === 'move' && drag.mosso) box = [box[0] + drag.dx, box[1] + drag.dy, box[2], box[3]]
    else if (n) box = [box[0] + n.dx, box[1] + n.dy, box[2], box[3]]
    if (drag?.ly?.id === l.id) { box = drag.box1; rot = drag.rot1 }
    return { l, box, rot }
  }).filter(Boolean)
  const unico = riquadri.length === 1 && riquadri[0].l.box && !riquadri[0].l.locked && drag?.kind !== 'move' ? riquadri[0] : null
  const hs = 8 / scale
  const live = drag?.kind === 'rect' || (drag?.kind === 'lazo' && drag.mosso) ? rectFrom(drag.start, drag.cur) : null
  const selVista = drag?.kind === 'selmove'
    ? { ...selection, box: [drag.box[0] + drag.cur.x - drag.start.x, drag.box[1] + drag.cur.y - drag.start.y, drag.box[2], drag.box[3]] } : selection
  const conCerchio = PENNELLI.includes(tool) && !pixelPaint && !spazio
  const cursor = spazio || tool === 'hand' || drag?.kind === 'pan' ? (drag ? 'grabbing' : 'grab') : conCerchio ? 'none'
    : drag?.kind === 'move' && drag.mosso ? (drag.copia ? 'copy' : 'move') : { move: 'default', text: 'text' }[tool] || 'crosshair'
  // il fantasma segue il gesto che l'ha chiesto; dopo il rilascio resta dov'era
  const m = vivo && (vivo.lasciato || !drag ? vivo.m : matriceGesto(drag))
  const vivoVisibile = vivo && (vivo.lasciato || drag || editing)

  return (
    <div className="canvas-view" ref={viewRef} onContextMenu={menu}>
      <div className="stage-wrap" style={{ minWidth: W * scale + 64, minHeight: H * scale + 64 }}>
        <div className={'stage' + (project.background === 'transparent' ? ' checker' : '')}
          style={{ width: W * scale, height: H * scale }}>
          {shown && <img src={vivoVisibile && !drag?.copia ? vivo.base : shown} alt="" draggable={false} />}
          {vivoVisibile && vivo.img && <div className="fantasmi"><img src={vivo.img} alt="" draggable={false}
            style={{ width: vivo.box[2] * scale, height: vivo.box[3] * scale,
              transform: `matrix(${m[0]},${m[1]},${m[2]},${m[3]},${m[4] * scale},${m[5] * scale}) translate(${vivo.box[0] * scale}px,${vivo.box[1] * scale}px)` }} /></div>}
          {wanted && wanted !== shown && !vivoVisibile && <div className="rendering">rendering…</div>}
          <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} width={W * scale} height={H * scale} style={{ cursor }}
            onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={annulla} onDoubleClick={doppio}
            onPointerLeave={() => { if (cursorRef?.current) cursorRef.current.textContent = ''; if (cerchioRef.current) cerchioRef.current.style.display = 'none' }}>
            {selVista && (selVista.kind === 'ellipse'
              ? <ellipse className="marching" cx={selVista.box[0] + selVista.box[2] / 2} cy={selVista.box[1] + selVista.box[3] / 2}
                rx={selVista.box[2] / 2} ry={selVista.box[3] / 2} strokeWidth={1.5 / scale} />
              : <rect className={'marching' + (selVista.crop ? ' crop' : '')} x={selVista.box[0]} y={selVista.box[1]}
                width={selVista.box[2]} height={selVista.box[3]} strokeWidth={1.5 / scale} />)}
            {live && (drag.kind !== 'lazo' && (tool === 'ellipse' || (tool === 'shape' && toolOpts.shape === 'ellipse'))
              ? <ellipse className="live" cx={live.x + live.w / 2} cy={live.y + live.h / 2} rx={live.w / 2} ry={live.h / 2} strokeWidth={1.5 / scale} />
              : <rect className="live" x={live.x} y={live.y} width={live.w} height={live.h} strokeWidth={1.5 / scale} />)}
            {pixelPaint && sel.box && (() => {
              const [x, y, w, h] = sel.box, cw = w / sel.grid[0], ch = h / sel.grid[1]
              // la griglia solo se le celle si vedono: sotto i 4 px a schermo sarebbe un muro grigio
              const fitta = cw * scale < 4 || ch * scale < 4
              return <g className="pixel-grid" pointerEvents="none">
                {!fitta && <>
                  <defs><pattern id="cells" x={x} y={y} width={cw} height={ch} patternUnits="userSpaceOnUse">
                    <path d={`M${cw} 0H0V${ch}`} fill="none" strokeWidth={1 / scale} /></pattern></defs>
                  <rect x={x} y={y} width={w} height={h} fill="url(#cells)" />
                </>}
                <rect x={x} y={y} width={w} height={h} fill="none" className="edge" strokeWidth={1.2 / scale} />
                {drag?.kind === 'stroke' && cellsOf(sel, drag.points).map(([i, j]) => (
                  <rect key={i + ',' + j} x={x + i * cw} y={y + j * ch} width={cw} height={ch}
                    fill={tool === 'eraser' ? 'rgba(255,255,255,.5)' : toolOpts.color} />))}
              </g>
            })()}
            {drag?.kind === 'stroke' && drag.points.length > 0 && !pixelPaint && (
              <polyline points={drag.points.map(p => p.join(',')).join(' ')} fill="none"
                stroke={tool === 'eraser' ? 'rgba(255,255,255,.6)' : tool === 'spot' ? 'rgba(255,80,80,.5)'
                  : tool === 'clone' ? 'rgba(120,200,255,.5)' : maskMode ? (toolOpts.maskOp === 'hide' ? 'rgba(0,0,0,.6)' : 'rgba(255,255,255,.6)')
                    : toolOpts.color} strokeWidth={toolOpts.size}
                strokeLinecap="round" strokeLinejoin="round" opacity={toolOpts.opacity} />)}
            {tool === 'clone' && clone && (() => {
              const dp = drag?.kind === 'stroke' ? drag.points[drag.points.length - 1] : null
              const off = clone.offset || (drag?.kind === 'stroke' ? [clone.src.x - drag.points[0][0], clone.src.y - drag.points[0][1]] : null)
              const c = dp && off ? { x: dp[0] + off[0], y: dp[1] + off[1] } : clone.src
              const r = 8 / scale
              return <g className="clone-src"><circle cx={c.x} cy={c.y} r={toolOpts.size / 2} strokeWidth={1.2 / scale} />
                <path d={`M${c.x - r} ${c.y}H${c.x + r}M${c.x} ${c.y - r}V${c.y + r}`} strokeWidth={1.2 / scale} /></g>
            })()}
            {conCerchio && <circle ref={cerchioRef} className="cerchio" r={toolOpts.size / 2} strokeWidth={1.2 / scale} style={{ display: 'none' }} pointerEvents="none" />}
            {drag?.guide?.map(g => (g.asse === 'x'
              ? <line key={'x' + g.at} className="guida" x1={g.at} x2={g.at} y1={0} y2={H} />
              : <line key={'y' + g.at} className="guida" x1={0} x2={W} y1={g.at} y2={g.at} />))}
            {tool === 'move' && !editing && (
              <g className="selbox">
                {riquadri.map(({ l, box, rot }) => (
                  <rect key={l.id} x={box[0]} y={box[1]} width={box[2]} height={box[3]} pointerEvents="none"
                    transform={rot ? `rotate(${rot} ${box[0] + box[2] / 2} ${box[1] + box[3] / 2})` : undefined} />))}
                {unico && (() => {
                  const { l, box: [x, y, w, h], rot } = unico, cx = x + w / 2, cy = y + h / 2
                  const lati = Math.min(w, h) * scale > 28   // su un livello minuscolo le maniglie si coprirebbero
                  return <g transform={rot ? `rotate(${rot} ${cx} ${cy})` : undefined}>
                    <line x1={cx} x2={cx} y1={y} y2={y - 22 / scale} />
                    <circle className="handle" cx={cx} cy={y - 22 / scale} r={hs * 0.6} />
                    <circle data-h="rot" className="presa" cx={cx} cy={y - 22 / scale} r={11 / scale} style={{ cursor: 'grab' }}><title>Rotate (Shift: 15° steps)</title></circle>
                    {maniglie(l).filter(([hx, hy]) => lati || (hx && hy)).map(([hx, hy]) => {
                      const px = cx + hx * w / 2, py = cy + hy * h / 2, g = 16 / scale
                      return <g key={hx + ',' + hy}>
                        <rect className="handle" x={px - hs / 2} y={py - hs / 2} width={hs} height={hs} />
                        <rect data-h={hx + ',' + hy} className="presa" x={px - g / 2} y={py - g / 2} width={g} height={g} style={{ cursor: cursoreManiglia([hx, hy], rot) }} />
                      </g>
                    })}
                  </g>
                })()}
              </g>)}
          </svg>
          {drag?.mosso && (drag.kind === 'move' || drag.box1) && (
            <div className="misura" style={{ left: drag.cur.x * scale + 16, top: drag.cur.y * scale + 18 }}>
              {drag.kind === 'move' ? `${Math.round(drag.dx)}, ${Math.round(drag.dy)}` : drag.kind === 'rotate' ? `${drag.rot1}°`
                : `${Math.round(drag.box1[2])} × ${Math.round(drag.box1[3])}`}</div>)}
          {editing && <EditorTesto key={editId || `${editing.x},${editing.y}`} editing={editing} layer={editId && findLayer(layers, editId)} scale={scale} opts={toolOpts}
            onDone={async testo => {
              const id = editId, nuovo = testo?.trim() ? testo : null
              setEditing(null)
              if (id) {
                const l = findLayer(layers, id)
                lascia(IDENTITA, null)
                if (l && nuovo && nuovo !== l.text) await run('set_text', { layer: id, text: nuovo })
              } else if (nuovo) {
                const r = await run('add_text', { text: nuovo, x: editing.x, y: editing.y, size: toolOpts.textSize, color: toolOpts.textColor, font: toolOpts.font, bold: toolOpts.bold })
                if (r?.result?.id) setSelectedIds([r.result.id])
              }
            }} />}
        </div>
      </div>
    </div>
  )
}

// Il testo si scrive sul posto, grande come verra'. Clic fuori o Ctrl+Invio conferma, Esc rinuncia.
function EditorTesto({ editing, layer, scale, opts, onDone }) {
  const ref = useRef(null)
  const fatto = useRef(false)
  const st = layer ? layer.style : { size: opts.textSize, color: opts.textColor, font: opts.font, bold: opts.bold, line_spacing: 1.2 }
  const k = scale * (layer?.scale || 1)
  const [x, y, w, h] = layer?.box || [editing.x, editing.y, 0, 0]
  const fine = t => { if (!fatto.current) { fatto.current = true; onDone(t) } }
  const misura = () => {
    const el = ref.current
    if (!el) return
    el.style.width = el.style.height = '0px'
    el.style.width = Math.max(w * scale, el.scrollWidth, st.size * k) + 6 + 'px'
    el.style.height = Math.max(h * scale, el.scrollHeight) + 'px'
  }
  useLayoutEffect(() => { ref.current.focus(); if (layer) ref.current.select(); misura() }, [])
  return <textarea ref={ref} className="editor-testo" defaultValue={layer?.text || ''} spellCheck={false} aria-label="Edit text" wrap="off"
    onInput={misura} onBlur={e => fine(e.target.value)} onPointerDown={e => e.stopPropagation()}
    onKeyDown={e => {
      e.stopPropagation()
      if (e.key === 'Escape') { e.preventDefault(); fine(null) }
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); fine(e.target.value) }
    }}
    // il riquadro del server parte dalla cima delle lettere, la riga del browser un po' prima
    style={{ left: x * scale, top: y * scale, marginTop: `${-((st.line_spacing || 1.2) - 1) / 2 - 0.07}em`, fontSize: st.size * k, color: st.color, fontFamily: FONT[st.font] || `"${st.font}", sans-serif`,
      fontWeight: st.bold ? 700 : 400, fontStyle: st.italic ? 'italic' : 'normal', lineHeight: st.line_spacing || 1.2, textAlign: st.align || 'left',
      transform: layer?.rotation ? `rotate(${layer.rotation}deg)` : undefined, transformOrigin: `${w * scale / 2}px ${h * scale / 2}px` }} />
}

export const clampZoom = z => Math.min(16, Math.max(0.02, z))
