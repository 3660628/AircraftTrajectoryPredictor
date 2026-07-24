import { useEffect, useRef, useState } from 'react'
import type { TrajectorySample } from '../api/types'
import { toLineString, toPointCollection } from '../lib/trajectory'

const basicStyle: import('maplibre-gl').StyleSpecification = {
  version: 8,
  sources: {},
  layers: [
    {
      id: 'background',
      type: 'background',
      paint: { 'background-color': '#07151d' },
    },
  ],
}

type TrajectoryMapProps = {
  samples: TrajectorySample[]
  activeSampleId?: string | null
  onHover: (id: string | null) => void
  onSelect: (id: string | null) => void
}

export function TrajectoryMap({
  samples,
  activeSampleId,
  onHover,
  onSelect,
}: TrajectoryMapProps) {
  const container = useRef<HTMLDivElement>(null)
  const [fallback, setFallback] = useState(false)

  useEffect(() => {
    let map: import('maplibre-gl').Map | undefined
    let disposed = false

    void Promise.all([import('maplibre-gl'), import('pmtiles')]).then(([maplibre, pmtiles]) => {
      if (disposed || !container.current) return

      const protocol = new pmtiles.Protocol()
      maplibre.addProtocol('pmtiles', protocol.tile)
      const configuredStyle = import.meta.env.VITE_MAP_STYLE_URL
      map = new maplibre.Map({
        container: container.current,
        style: configuredStyle || basicStyle,
        attributionControl: false,
      })
      const currentMap = map
      currentMap.addControl(
        new maplibre.NavigationControl({ showCompass: false }),
        'top-right',
      )
      currentMap.once('load', () => {
        currentMap.addSource('trajectory', { type: 'geojson', data: toLineString(samples) })
        currentMap.addLayer({
          id: 'trajectory-line',
          type: 'line',
          source: 'trajectory',
          paint: { 'line-color': '#45e0d7', 'line-width': 3 },
        })
        currentMap.addSource('points', { type: 'geojson', data: toPointCollection(samples) })
        currentMap.addLayer({
          id: 'trajectory-points',
          type: 'circle',
          source: 'points',
          paint: {
            'circle-radius': ['case', ['==', ['get', 'sampleId'], activeSampleId ?? ''], 9, 5],
            'circle-color': [
              'case',
              ['==', ['get', 'sampleId'], activeSampleId ?? ''],
              '#fff',
              '#f5a623',
            ],
            'circle-stroke-width': 2,
            'circle-stroke-color': '#07151d',
          },
        })
        const bounds = new maplibre.LngLatBounds()
        samples.forEach((sample) =>
          bounds.extend([sample.longitudeDegrees, sample.latitudeDegrees]),
        )
        if (!bounds.isEmpty()) currentMap.fitBounds(bounds, { padding: 45, duration: 0 })
      })
      currentMap.on('mouseenter', 'trajectory-points', (event) => {
        currentMap.getCanvas().style.cursor = 'pointer'
        onHover(String(event.features?.[0]?.properties?.sampleId ?? ''))
      })
      currentMap.on('mouseleave', 'trajectory-points', () => {
        currentMap.getCanvas().style.cursor = ''
        onHover(null)
      })
      currentMap.on('click', 'trajectory-points', (event) =>
        onSelect(String(event.features?.[0]?.properties?.sampleId ?? '')),
      )
      if (configuredStyle) {
        currentMap.on('error', () => {
          setFallback(true)
          currentMap.setStyle(basicStyle)
        })
      }
    })

    return () => {
      disposed = true
      map?.remove()
    }
  }, [samples, activeSampleId, onHover, onSelect])

  return (
    <div className="map-wrap">
      <div ref={container} className="map" aria-label="轨迹地图" />
      <div className="geo-grid" aria-hidden="true" />
      <span className="map-mode">
        {import.meta.env.VITE_MAP_STYLE_URL ? 'MapLibre · PMTiles ready' : '离线经纬网'}
      </span>
      {fallback && <div className="map-warning">地图样式不可用，已切换离线经纬网</div>}
    </div>
  )
}
