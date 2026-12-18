import { useMemo } from 'react'
import { URGENCY, URGENCY_ORDER } from '../lib'

const W = 1000
const H = 600
const PAD = 0.014 // degrees around the points

// Schematic Hyderabad context (approximate, for orientation only).
const MUSI = [
  [17.3706, 78.43], [17.3716, 78.445], [17.3745, 78.458], [17.372, 78.47], [17.3742, 78.4795],
  [17.3785, 78.4862], [17.3802, 78.4935], [17.3832, 78.505], [17.3795, 78.518], [17.383, 78.53],
]
const LAKE = { lat: 17.4239, lng: 78.4738, rLat: 0.009, rLng: 0.0085 }
// Label side per node so neighbouring markers don't collide (seed layout); default below.
const LABEL_SIDE = { 'H-1': 'left', 'H-2': 'left', 'H-3': 'right', 'S-1': 'left', 'S-2': 'right', 'S-3': 'right' }

function useProjection(points) {
  return useMemo(() => {
    if (!points.length) return null
    const lats = points.map((p) => p.lat)
    const lngs = points.map((p) => p.lng)
    let [lat0, lat1] = [Math.min(...lats) - PAD, Math.max(...lats) + PAD]
    let [lng0, lng1] = [Math.min(...lngs) - PAD, Math.max(...lngs) + PAD]
    const k = Math.cos((((lat0 + lat1) / 2) * Math.PI) / 180) // shrink longitude to keep shapes true
    // Expand the shorter side so the box matches the W:H aspect.
    const spanX = (lng1 - lng0) * k
    const spanY = lat1 - lat0
    if (spanX / spanY < W / H) {
      const extra = ((spanY * W) / H - spanX) / k / 2
      lng0 -= extra
      lng1 += extra
    } else {
      const extra = ((spanX * H) / W - spanY) / 2
      lat0 -= extra
      lat1 += extra
    }
    const sx = W / ((lng1 - lng0) * k)
    const sy = H / (lat1 - lat0)
    return { x: (lng) => (lng - lng0) * k * sx, y: (lat) => (lat1 - lat) * sy, sx: sx * k, sy }
  }, [points])
}

export default function SupplyMap({ hubs, shelters, claims }) {
  const proj = useProjection(useMemo(() => [...hubs, ...shelters], [hubs, shelters]))
  if (!proj) return <div className="map-empty">Board is empty. A coordinator can reset the demo board.</div>
  const at = (p) => [proj.x(p.lng), proj.y(p.lat)]
  const spot = spread([...hubs.map((h) => [h.hub_id, at(h)]), ...shelters.map((s) => [s.shelter_id, at(s)])])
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

  const river = MUSI.map(([lat, lng]) => at({ lat, lng }).join(',')).join(' ')
  const [lx, ly] = at(LAKE)

  return (
    <figure className="map">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Supply lines between hubs and shelters">
        <defs>
          <pattern id="grid" width="50" height="50" patternUnits="userSpaceOnUse">
            <path d="M 50 0 L 0 0 0 50" className="map-grid" />
          </pattern>
        </defs>
        <rect width={W} height={H} fill="url(#grid)" />
        <polyline points={river} className="map-river" />
        <text {...labelAt(at({ lat: 17.3712, lng: 78.4405 }))} className="map-context">Musi River</text>
        <ellipse cx={lx} cy={ly} rx={LAKE.rLng * proj.sx} ry={LAKE.rLat * proj.sy} className="map-lake" />
        <text x={lx} y={ly + 4} textAnchor="middle" className="map-context">Hussain Sagar</text>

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
          // Markers nudged apart to stay readable keep a leader to their true location.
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
            <g key={s.shelter_id} className={`node shelter ${covered ? 'shelter-covered' : ''}`} style={{ '--u': URGENCY[s.urgency]?.color }}>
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
            <g key={h.hub_id} className={`node hub ${h.available_qty === 0 ? 'hub-empty' : ''}`}>
              <rect x={x - 20} y={y - 20} width="40" height="40" rx="6" className="hub-box" />
              <text x={x} y={y + 6} textAnchor="middle" className="node-num">{h.available_qty}</text>
              <NodeLabel x={x} y={y} side={LABEL_SIDE[h.hub_id]}
                title={`${h.hub_id} · ${h.available_qty ? `${h.available_qty} on shelf` : 'empty'}`} name={h.name} />
            </g>
          )
        })}
      </svg>
      <figcaption className="legend">
        {URGENCY_ORDER.map((u) => (
          <span key={u}><i className="lg-dot" style={{ background: URGENCY[u].color }} />{URGENCY[u].label}</span>
        ))}
        <span><i className="lg-hub" />Hub (stock)</span>
        <span><i className="lg-line lg-leased" />Leased</span>
        <span><i className="lg-line lg-road" />In transit</span>
        <span><i className="lg-dot lg-covered" />Covered</span>
        <span className="lg-note">Schematic · square = blankets on shelf · circle = blankets still needed</span>
      </figcaption>
    </figure>
  )
}

function labelAt([x, y]) {
  return { x, y }
}

/** Push markers apart until no two are closer than MIN_GAP (a few passes are plenty for a handful of nodes). */
const MIN_GAP = 62
function spread(entries) {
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
        if (d >= MIN_GAP) continue
        if (d < 0.1) [dx, dy] = [1, 0]
        const push = (MIN_GAP - d) / 2 / (Math.hypot(dx, dy) || 1)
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
