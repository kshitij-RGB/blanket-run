import { Suspense, lazy, useMemo, useState } from 'react'
import MapOverlay, { MapLegend } from './MapOverlay'

// The real map (MapLibre + Amazon Location) is a separate chunk, loaded only when a map key is set.
const LocationMap = lazy(() => import('./LocationMap'))
const MAP_KEY = import.meta.env.VITE_LOCATION_KEY
const REGION = import.meta.env.VITE_AWS_REGION

const W = 1000
const H = 600
const PAD = 0.014 // degrees around the points

// Schematic Hyderabad context (approximate, for orientation only).
const MUSI = [
  [17.3706, 78.43], [17.3716, 78.445], [17.3745, 78.458], [17.372, 78.47], [17.3742, 78.4795],
  [17.3785, 78.4862], [17.3802, 78.4935], [17.3832, 78.505], [17.3795, 78.518], [17.383, 78.53],
]
const LAKE = { lat: 17.4239, lng: 78.4738, rLat: 0.009, rLng: 0.0085 }

/**
 * Supply-lines map. With an Amazon Location key: a real dark Hyderabad street map. Without one, or if
 * the map can't load (blocked key, no WebGL), the built-in schematic. Same markers and lines on both.
 */
export default function SupplyMap(props) {
  const [failed, setFailed] = useState(false)
  if (!props.hubs.length && !props.shelters.length) {
    return <div className="map-empty">Board is empty. A coordinator can reset the demo board.</div>
  }
  if (MAP_KEY && !failed) {
    return (
      <Suspense fallback={<figure className="map map-live map-loading" />}>
        <LocationMap {...props} apiKey={MAP_KEY} region={REGION} onFail={(why) => {
          console.warn('Location map unavailable, using schematic:', why)
          setFailed(true)
        }} />
      </Suspense>
    )
  }
  return <Schematic {...props} />
}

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

function Schematic({ hubs, shelters, claims }) {
  const proj = useProjection(useMemo(() => [...hubs, ...shelters], [hubs, shelters]))
  const at = (p) => [proj.x(p.lng), proj.y(p.lat)]
  const river = MUSI.map(([lat, lng]) => at({ lat, lng }).join(',')).join(' ')
  const [lx, ly] = at(LAKE)

  return (
    <figure className="map map-schematic">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Supply lines between hubs and shelters">
        <defs>
          <pattern id="grid" width="50" height="50" patternUnits="userSpaceOnUse">
            <path d="M 50 0 L 0 0 0 50" className="map-grid" />
          </pattern>
        </defs>
        <rect width={W} height={H} fill="url(#grid)" />
        <polyline points={river} className="map-river" />
        <text x={at({ lat: 17.3712, lng: 78.4405 })[0]} y={at({ lat: 17.3712, lng: 78.4405 })[1]} className="map-context">Musi River</text>
        <ellipse cx={lx} cy={ly} rx={LAKE.rLng * proj.sx} ry={LAKE.rLat * proj.sy} className="map-lake" />
        <text x={lx} y={ly + 4} textAnchor="middle" className="map-context">Hussain Sagar</text>
        <MapOverlay hubs={hubs} shelters={shelters} claims={claims} at={at} />
      </svg>
      <MapLegend note="Schematic · square = blankets on shelf · circle = blankets still needed" />
    </figure>
  )
}
