import { useEffect, useRef } from 'react'
import type { JobViewModel } from '../api/types'
import { axisValue, toProfile, type AxisMode, type ProfileMetric } from '../lib/trajectory'

const palette = ['#45e0d7', '#f5a623', '#9b8cff', '#ef6f6c']
const metricConfig = {
  altitude: { label: '高度', unit: 'ft', key: 'altitudeFeet' },
  speed: { label: '速度', unit: 'kt', key: 'speedKnots' },
  mass: { label: '质量', unit: 'kg', key: 'massKg' },
  quality: { label: '质量评分', unit: '%', key: 'qualityPercent' },
  forces: { label: '推力 / 阻力', unit: 'kN', key: 'thrustKn' },
} as const

type ProfileChartProps = {
  jobs: JobViewModel[]
  axis: AxisMode
  metric: ProfileMetric
  activeSampleId?: string | null
  onHover: (id: string | null) => void
  onSelect: (id: string | null) => void
}

export function ProfileChart({
  jobs,
  axis,
  metric,
  activeSampleId,
  onHover,
  onSelect,
}: ProfileChartProps) {
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let disposed = false
    let chart: import('echarts').ECharts | undefined
    const resize = () => chart?.resize()

    void import('echarts').then((echarts) => {
      if (disposed || !ref.current) return
      const currentChart = echarts.init(ref.current)
      chart = currentChart
      const config = metricConfig[metric]
      const series = jobs
        .filter((job) => job.result)
        .flatMap((job, index) => {
          const profile = toProfile(job.result!.samples)
          const keys = metric === 'forces' ? (['thrustKn', 'dragKn'] as const) : ([config.key] as const)
          return keys.map((key, keyIndex) => ({
            name: `${job.id} ${metric === 'forces' ? (keyIndex ? '阻力' : '推力') : config.label}`,
            type: 'line',
            showSymbol: false,
            data: profile.map((point) => [axisValue(point, axis), point[key], point.id]),
            lineStyle: {
              color: palette[index],
              width: keyIndex ? 1 : 2,
              type: keyIndex ? 'dashed' : 'solid',
            },
            markPoint: activeSampleId
              ? {
                  symbolSize: 10,
                  data: profile
                    .filter((point) => point.id === activeSampleId)
                    .map((point) => ({ coord: [axisValue(point, axis), point[key]] })),
                }
              : undefined,
          }))
        })
      currentChart.setOption({
        animation: false,
        grid: { left: 58, right: 24, top: 42, bottom: 42 },
        tooltip: { trigger: 'axis' },
        legend: { textStyle: { color: '#8fa6b2' }, top: 4 },
        xAxis: {
          type: 'value',
          name: axis === 'time' ? '时间 / min' : axis === 'distance' ? '距离 / NM' : '进度 / %',
          axisLabel: { color: '#78909c' },
          splitLine: { lineStyle: { color: '#16313e' } },
        },
        yAxis: {
          type: 'value',
          name: `${config.label} / ${config.unit}`,
          axisLabel: { color: '#78909c' },
          splitLine: { lineStyle: { color: '#16313e' } },
        },
        series,
      })
      const sampleId = (event: unknown) => {
        if (!event || typeof event !== 'object' || !('data' in event)) return ''
        const data = (event as { data?: unknown }).data
        return Array.isArray(data) ? String(data[2] ?? '') : ''
      }
      currentChart.on('mouseover', (event) => onHover(sampleId(event)))
      currentChart.on('mouseout', () => onHover(null))
      currentChart.on('click', (event) => onSelect(sampleId(event)))
      window.addEventListener('resize', resize)
    })

    return () => {
      disposed = true
      window.removeEventListener('resize', resize)
      chart?.off('mouseover')
      chart?.off('mouseout')
      chart?.off('click')
      chart?.dispose()
    }
  }, [jobs, axis, metric, activeSampleId, onHover, onSelect])

  return <div ref={ref} className="profile-chart" aria-label="轨迹性能剖面图" />
}
