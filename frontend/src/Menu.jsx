// Menu del tasto destro. ``voci``: { testo, tasti, fai, spento, pericolo } oppure '-' o { titolo }.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export default function Menu({ x, y, voci, onClose }) {
  const ref = useRef(null)
  const [pos, setPos] = useState({ left: x, top: y })
  const [attiva, setAttiva] = useState(-1)
  const attivaRef = useRef(-1)
  const vai = i => { attivaRef.current = i; setAttiva(i) }
  // dentro la finestra, anche aperto vicino al bordo
  useLayoutEffect(() => {
    const r = ref.current.getBoundingClientRect()
    setPos({ left: Math.max(4, Math.min(x, window.innerWidth - r.width - 4)), top: Math.max(4, Math.min(y, window.innerHeight - r.height - 4)) })
    vai(-1)
  }, [x, y])
  const premi = v => { onClose(); v.fai() }
  useEffect(() => {
    const usabili = voci.map((v, i) => (v.fai && !v.spento ? i : -1)).filter(i => i >= 0)
    const tasto = e => {
      e.stopImmediatePropagation()   // finche' e' aperto le scorciatoie dell'editor tacciono
      if (['ArrowDown', 'ArrowUp', 'Enter', 'Escape', 'Tab', ' '].includes(e.key)) e.preventDefault()
      const k = usabili.indexOf(attivaRef.current)
      if (e.key === 'ArrowDown') vai(usabili[(k + 1) % usabili.length])
      else if (e.key === 'ArrowUp') vai(usabili[(k <= 0 ? usabili.length : k) - 1])
      else if ((e.key === 'Enter' || e.key === ' ') && attivaRef.current >= 0) premi(voci[attivaRef.current])
      else if (e.key === 'Escape' || e.key === 'Tab') onClose()
    }
    const fuori = e => { if (!ref.current?.contains(e.target)) onClose() }
    window.addEventListener('keydown', tasto, true)
    window.addEventListener('pointerdown', fuori, true)
    window.addEventListener('blur', onClose)
    window.addEventListener('resize', onClose)
    return () => {
      window.removeEventListener('keydown', tasto, true)
      window.removeEventListener('pointerdown', fuori, true)
      window.removeEventListener('blur', onClose)
      window.removeEventListener('resize', onClose)
    }
  }, [voci, onClose])
  return (
    <div ref={ref} className="menu" role="menu" style={pos} onContextMenu={e => e.preventDefault()}>
      {voci.map((v, i) => (v === '-' ? <hr key={i} /> : v.titolo ? <small key={i}>{v.titolo}</small> : (
        <button key={i} role="menuitem" disabled={v.spento} className={(attiva === i ? 'on' : '') + (v.pericolo ? ' pericolo' : '')}
          onPointerEnter={() => vai(i)} onClick={() => premi(v)}>
          <span>{v.testo}</span>{v.tasti && <kbd>{v.tasti}</kbd>}</button>)))}
    </div>
  )
}
