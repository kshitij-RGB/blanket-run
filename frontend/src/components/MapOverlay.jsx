import { URGENCY, URGENCY_ORDER } from '../lib'

// Label side per node so neighbouring markers don't collide (seed layout); default below.
const LABEL_SIDE = { 'H-1': 'left', 'H-2': 'left', 'H-3': 'right', 'S-1': 'left', 'S-2': 'right', 'S-3': 'right' }

/**
 * Hubs, shelters and claim lines, drawn in SVG on top of either map. `at(node)` returns [x, y] in the
 * SVG's coordinates: the schematic projection, or the MapLibre camera (map.project) on the real map.
 * Markers that would overlap are nudged apart and keep a leader line to their true location.
 */
export default function MapOverlay({ hubs, shelters, claims, at, k = 1 }) {
  // k < 1 shrinks markers and labels around their own centre (phones); positions are unchanged.
  const spot = spread([...hubs.map((h) => [h.hub_id, at(h)]), ...shelters.map((s) => [s.shelter_id, at(s)])], MIN_GAP * k)
  const shrink = (x, y) => (k === 1 ? undefined : `translate(${x} ${y}) scale(${k}) translate(${-x} ${-y})`)
  const hubById = Object.fromEntries(hubs.map((h) => [h.hub_id, h]))
  const shelterById = Object.fromEntries(shelters.map((s) => [s.shelter_id, s]))

  // Several claims on the same hub->shelter pair are fanned out side by side.
  const lines = []
  const pairs = {}
  for (const c of claims) (pairs[`${c.hub_id}>${c.shelter_id}`] ||= []).push(c)
  for (const group of Object.values(pairs)) {
    group.forEach((c, i) => {
      const h = hubById[c.hub_id]
      const s = shelterById[c.shelter_id]
      if (!h || !s) return
      const [x1, y1] = spot[h.hub_id]
      const [x2, y2] = spot[s.shelter_id]
      const len = Math.hypot(x2 - x1, y2 - y1) || 1
      const off = (i - (group.length - 1) / 2) * 9
      const [nx, ny] = [(-(y2 - y1) / len) * off, ((x2 - x1) / len) * off]
      // Spread quantity labels along the line so parallel runs don't stack their numbers.
      const t = 0.5 + (i - (group.length - 1) / 2) * 0.16
      lines.push({ c, t, x1: x1 + nx, y1: y1 + ny, x2: x2 + nx, y2: y2 + ny })
    })
  }

  return (
    <g className="overlay">
      {lines.map(({ c, t, x1, y1, x2, y2 }) => (
        <g key={c.claim_id} className={`run run-${c.status === 'IN_TRANSIT' ? 'road' : 'leased'}`}>
          <line x1={x1} y1={y1} x2={x2} y2={y2} />
          <text x={x1 + (x2 - x1) * t} y={y1 + (y2 - y1) * t - 6} textAnchor="middle" className="run-qty">{c.quantity}</text>
        </g>
      ))}

      {[...hubs, ...shelters].map((n) => {
        const id = n.hub_id || n.shelter_id
        const [tx, ty] = at(n)
        const [x, y] = spot[id]
        return Math.hypot(x - tx, y - ty) > 3 && (
          <g key={`lead-${id}`} className="leader">
            <line x1={tx} y1={ty} x2={x} y2={y} />
            <circle cx={tx} cy={ty} r="3" />
          </g>
        )
      })}

      {shelters.map((s) => {
        const [x, y] = spot[s.shelter_id]
        const covered = s.open_need === 0
        const pulse = s.urgency === 'CRITICAL' && !covered
        return (
          <g key={s.shelter_id} className={`node shelter ${covered ? 'shelter-covered' : ''}`} style={{ '--u': URGENCY[s.urgency]?.color }} transform={shrink(x, y)}>
            {pulse && <circle cx={x} cy={y} r="26" className="pulse" />}
            <circle cx={x} cy={y} r="22" className="shelter-dot" />
            <text x={x} y={y + 6} textAnchor="middle" className="node-num">{covered ? '✓' : s.open_need}</text>
            <NodeLabel x={x} y={y} side={LABEL_SIDE[s.shelter_id]}
              title={`${s.shelter_id} · ${covered ? '✓ covered' : `needs ${s.open_need}`}`}
              name={`${s.name}${s.delivered_qty ? ` · ${s.delivered_qty} delivered` : ''}`} />
          </g>
        )
      })}
      {hubs.map((h) => {
        const [x, y] = spot[h.hub_id]
        return (
          <g key={h.hub_id} className={`node hub ${h.available_qty === 0 ? 'hub-empty' : ''}`} transform={shrink(x, y)}>
            <rect x={x - 20} y={y - 20} width="40" height="40" rx="6" className="hub-box" />
            <text x={x} y={y + 6} textAnchor="middle" className="node-num">{h.available_qty}</text>
            <NodeLabel x={x} y={y} side={LABEL_SIDE[h.hub_id]}
              title={`${h.hub_id} · ${h.available_qty ? `${h.available_qty} on shelf` : 'empty'}`} name={h.name} />
          </g>
        )
      })}
    </g>
  )
}

export function MapLegend({ note }) {
  return (
    <figcaption className="legend">
      {URGENCY_ORDER.map((u) => (
        <span key={u}><i className="lg-dot" style={{ background: URGENCY[u].color }} />{URGENCY[u].label}</span>
      ))}
      <span><i className="lg-hub" />Hub (stock)</span>
      <span><i className="lg-line lg-leased" />Leased</span>
      <span><i className="lg-line lg-road" />In transit</span>
      <span><i className="lg-dot lg-covered" />Covered</span>
      <span className="lg-note">{note}</span>
    </figcaption>
  )
}

/** Push markers apart until no two are closer than MIN_GAP (a few passes are plenty for a handful of nodes). */
const MIN_GAP = 62
function spread(entries, gap = MIN_GAP) {
  const pts = entries.map(([id, [x, y]]) => ({ id, x, y }))
  for (let pass = 0; pass < 20; pass++) {
    let moved = false
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i]
        const b = pts[j]
        let dx = b.x - a.x
        let dy = b.y - a.y
        const d = Math.hypot(dx, dy) || 0.01
        if (d >= gap) continue
        if (d < 0.1) [dx, dy] = [1, 0]
        const push = (gap - d) / 2 / (Math.hypot(dx, dy) || 1)
        a.x -= dx * push
        a.y -= dy * push
        b.x += dx * push
        b.y += dy * push
        moved = true
      }
    }
    if (!moved) break
  }
  return Object.fromEntries(pts.map((p) => [p.id, [p.x, p.y]]))
}

function NodeLabel({ x, y, side = 'below', title, name }) {
  const pos = {
    left: { x: x - 30, y: y - 2, anchor: 'end' },
    right: { x: x + 30, y: y - 2, anchor: 'start' },
    below: { x, y: y + 40, anchor: 'middle' },
  }[side]
  return (
    <text x={pos.x} y={pos.y} textAnchor={pos.anchor} className="node-label">
      <tspan>{title}</tspan>
      <tspan x={pos.x} dy="18" className="node-name">{name}</tspan>
    </text>
  )
}
