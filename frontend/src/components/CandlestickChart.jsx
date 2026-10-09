import { useEffect, useRef, useState } from 'react'
// lightweight-charts v5: series types are imported and passed to chart.addSeries()
// (the old chart.addCandlestickSeries / addLineSeries helpers were removed in v5).
import { createChart, CrosshairMode, CandlestickSeries, LineSeries } from 'lightweight-charts'
import client, { errorMessage } from '../api/client'

const INDICATOR_COLORS = {
  sma20: '#f59e0b',
  sma50: '#8b5cf6',
  ema12: '#06b6d4',
  ema26: '#f97316',
}

export default function CandlestickChart({ symbol, interval, period, activeIndicators }) {
  const containerRef = useRef(null)
  const chartRef = useRef(null)
  const seriesRef = useRef({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  // Initialize chart once
  useEffect(() => {
    if (!containerRef.current) return

    const chart = createChart(containerRef.current, {
      width: containerRef.current.clientWidth,
      height: containerRef.current.clientHeight || 400,
      layout: {
        background: { color: '#1e2130' },
        textColor: '#94a3b8',
      },
      grid: {
        vertLines: { color: '#2a2d3e' },
        horzLines: { color: '#2a2d3e' },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: '#2a2d3e' },
      timeScale: { borderColor: '#2a2d3e', timeVisible: true, secondsVisible: false },
    })

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    })

    seriesRef.current.candle = candleSeries
    chartRef.current = chart

    // Resize observer
    const ro = new ResizeObserver(() => {
      if (containerRef.current) {
        chart.resize(containerRef.current.clientWidth, containerRef.current.clientHeight || 400)
      }
    })
    ro.observe(containerRef.current)

    return () => {
      ro.disconnect()
      chart.remove()
      chartRef.current = null
      seriesRef.current = {}
    }
  }, [])

  // Fetch and render data when symbol/interval/period changes
  useEffect(() => {
    if (!chartRef.current) return

    const fetchData = async () => {
      setLoading(true)
      setError(null)
      try {
        const [ohlcvRes, indRes] = await Promise.all([
          client.get('/market/ohlcv', { params: { symbol, interval, period } }),
          client.get(`/indicators/${symbol}`, {
            params: { interval, period, indicators: 'sma20,sma50,ema12,ema26,rsi,macd,bb' },
          }),
        ])

        const candles = ohlcvRes.data.data
        seriesRef.current.candle?.setData(candles)

        const inds = indRes.data.indicators

        // Remove old overlay series
        for (const [key, series] of Object.entries(seriesRef.current)) {
          if (key !== 'candle' && series) {
            try { chartRef.current?.removeSeries(series) } catch {}
          }
        }
        seriesRef.current = { candle: seriesRef.current.candle }

        // Add MA overlays on main pane
        for (const key of ['sma20', 'sma50', 'ema12', 'ema26']) {
          if (inds[key] && activeIndicators.includes(key)) {
            const times = inds[key].times
            const values = inds[key].values
            const lineData = times
              .map((t, i) => values[i] != null ? { time: t, value: values[i] } : null)
              .filter(Boolean)

            const series = chartRef.current.addSeries(LineSeries, {
              color: INDICATOR_COLORS[key],
              lineWidth: 2,
              priceLineVisible: false,
              lastValueVisible: false,
            })
            series.setData(lineData)
            seriesRef.current[key] = series
          }
        }

        // Bollinger Bands
        if (inds.bb && activeIndicators.includes('bb')) {
          for (const [bkey, color] of [['upper', '#818cf8'], ['middle', '#6366f1'], ['lower', '#818cf8']]) {
            const times = inds.bb.times
            const values = inds.bb[bkey]
            const lineData = times
              .map((t, i) => values[i] != null ? { time: t, value: values[i] } : null)
              .filter(Boolean)
            const series = chartRef.current.addSeries(LineSeries, {
              color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
              lineStyle: bkey === 'middle' ? 1 : 0,
            })
            series.setData(lineData)
            seriesRef.current[`bb_${bkey}`] = series
          }
        }

        chartRef.current.timeScale().fitContent()
      } catch (err) {
        setError(errorMessage(err, 'Failed to load chart data'))
      } finally {
        setLoading(false)
      }
    }

    fetchData()
  }, [symbol, interval, period, activeIndicators])

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', minHeight: 380 }}>
      {loading && (
        <div style={{
          position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
          backgroundColor: 'rgba(30,33,48,0.8)', zIndex: 10, borderRadius: 8,
        }}>
          <div style={{ color: 'var(--color-text-muted)', fontSize: 14 }}>Loading chart…</div>
        </div>
      )}
      {error && (
        <div style={{
          position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center',
          backgroundColor: 'var(--color-bg-card)', zIndex: 10, borderRadius: 8,
        }}>
          <div style={{ color: 'var(--color-red)', fontSize: 14 }}>{error}</div>
        </div>
      )}
      <div ref={containerRef} style={{ width: '100%', height: '100%', minHeight: 380 }} />
    </div>
  )
}
