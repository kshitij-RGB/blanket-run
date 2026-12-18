import { useEffect, useRef, useState } from 'react'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import MapOverlay, { MapLegend } from './MapOverlay'

const LOAD_TIMEOUT_MS = 12000

/**
 * Real Hyderabad street map: MapLibre GL rendering Amazon Location Service's dark Monochrome style.
 * The browser key can only fetch map tiles, and only from our site's pages. Hubs, shelters and claim
 * lines are the same SVG overlay as the schematic, positioned with the map camera (map.project).
 */
export default function LocationMap({ hubs, shelters, claims, apiKey, region, onFail }) {
  const box = useRef(null)
  const [map, setMap] = useState(null) // set once the style has loaded
  const failRef = useRef(onFail)
  const [frame, setFrame] = useState(null) // { w, h } after load; changes on every camera move
  const nodes = [...hubs, ...shelters]
  const initial = useRef(nodes)

  useEffect(() => {
    failRef.current = onFail
  })

  useEffect(() => {
    const pts = initial.current
    const lngs = pts.map((p) => p.lng)
    const lats = pts.map((p) => p.lat)
    const w = box.current.clientWidth
    const h = box.current.clientHeight
    const map = new maplibregl.Map({
      container: box.current,
      style: `https://maps.geo.${region}.amazonaws.com/v2/styles/Monochrome/descriptor?key=${encodeURIComponent(apiKey)}&color-scheme=Dark`,
      bounds: [[Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]],
      // Room for the labels beside each marker, proportional on small screens.
      fitBoundsOptions: { padding: { top: Math.min(60, h * 0.12), bottom: Math.min(60, h * 0.12), left: Math.min(170, w * 0.24), right: Math.min(170, w * 0.24) } },
      dragRotate: false,
      pitchWithRotate: false,
      cooperativeGestures: true, // page scroll stays page scroll; ctrl+scroll or two fingers to move the map
      attributionControl: { compact: true },
    })
    map.touchZoomRotate.disableRotation()
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')

    let loaded = false
    const fail = (why) => !loaded && failRef.current?.(why)
    const timer = setTimeout(() => fail('timed out loading the map'), LOAD_TIMEOUT_MS)
    const redraw = () => setFrame({ w: box.current.clientWidth, h: box.current.clientHeight, t: performance.now() })
    map.on('load', () => {
      loaded = true
      clearTimeout(timer)
      setMap(map)
      redraw()
    })
    map.on('error', (e) => fail(e.error?.message || 'map error'))
    map.on('move', redraw)
    map.on('resize', redraw)
    return () => {
      clearTimeout(timer)
      map.remove()
    }
  }, [apiKey, region])

  const at = (p) => {
    const pt = map.project([p.lng, p.lat])
    return [pt.x, pt.y]
  }

  return (
    <figure className="map map-live">
      <div className="map-canvas" ref={box}>
        {frame && map && (
          <svg className="map-overlay" viewBox={`0 0 ${frame.w} ${frame.h}`} width={frame.w} height={frame.h}
            role="img" aria-label="Supply lines between hubs and shelters on a Hyderabad street map">
            <MapOverlay hubs={hubs} shelters={shelters} claims={claims} at={at} k={frame.w < 560 ? 0.7 : 1} />
          </svg>
        )}
      </div>
      <MapLegend note="Map: Amazon Location Service · square = blankets on shelf · circle = blankets still needed" />
    </figure>
  )
}
