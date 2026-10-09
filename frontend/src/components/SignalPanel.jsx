import { useEffect, useState } from 'react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from 'recharts'
import client from '../api/client'
import { RefreshCw, TrendingUp, TrendingDown, Minus } from 'lucide-react'

const SIGNAL_CONFIG = {
  BUY:  { color: '#22c55e', bg: 'rgba(34,197,94,0.12)',  border: 'rgba(34,197,94,0.3)',  Icon: TrendingUp },
  SELL: { color: '#ef4444', bg: 'rgba(239,68,68,0.12)',  border: 'rgba(239,68,68,0.3)',  Icon: TrendingDown },
  HOLD: { color: '#94a3b8', bg: 'rgba(148,163,184,0.08)', border: 'rgba(148,163,184,0.2)', Icon: Minus },
}

export default function SignalPanel({ symbol, interval }) {
  const [data, setData] = useState(null)
  const [features, setFeatures] = useState([])
  const [loading, setLoading] = useState(false)
  const [training, setTraining] = useState(false)
  const [error, setError] = useState(null)

  const fetchSignal = async () => {
    setLoading(true)
    setError(null)
    try {
      const [predRes, featRes] = await Promise.all([
        client.get(`/analysis/predict/${symbol}`, { params: { interval, period: '2y' } }),
        client.get(`/analysis/feature-importance/${symbol}`, { params: { interval, period: '2y' } }),
      ])
      setData(predRes.data)
      setFeatures(featRes.data.features.slice(0, 6)) // top 6 features
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to fetch signal')
    } finally {
      setLoading(false)
    }
  }

  const handleRetrain = async () => {
    setTraining(true)
    setError(null)
    try {
      await client.post('/analysis/train', { symbol, interval, period: '2y' })
      await fetchSignal()
    } catch (err) {
      setError(err.response?.data?.detail || 'Training failed')
    } finally {
      setTraining(false)
    }
  }

  useEffect(() => {
    if (symbol) fetchSignal()
  }, [symbol, interval])

  const signal = data?.signal || 'HOLD'
  const cfg = SIGNAL_CONFIG[signal] || SIGNAL_CONFIG.HOLD
  const { Icon } = cfg
  const confidence = data?.confidence_pct ?? 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* Signal Badge */}
      <div className="card" style={{ border: `1px solid ${cfg.border}`, backgroundColor: cfg.bg }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
          <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
            AI Signal
          </span>
          <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{interval?.toUpperCase()}</span>
        </div>

        {loading ? (
          <div style={{ textAlign: 'center', color: 'var(--color-text-muted)', padding: '20px 0', fontSize: 13 }}>
            Analyzing…
          </div>
        ) : error ? (
          <div style={{ color: 'var(--color-red)', fontSize: 13 }}>{error}</div>
        ) : (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
              <Icon size={28} color={cfg.color} />
              <span style={{ fontSize: 28, fontWeight: 800, color: cfg.color }}>{signal}</span>
            </div>

            {/* Confidence bar */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>Confidence</span>
                <span style={{ fontSize: 11, fontWeight: 600, color: cfg.color }}>{confidence.toFixed(1)}%</span>
              </div>
              <div style={{ height: 6, backgroundColor: 'var(--color-border)', borderRadius: 3, overflow: 'hidden' }}>
                <div style={{
                  height: '100%', width: `${confidence}%`,
                  backgroundColor: cfg.color, borderRadius: 3,
                  transition: 'width 0.4s ease',
                }} />
              </div>
            </div>
          </>
        )}
      </div>

      {/* Feature Importance Chart */}
      {features.length > 0 && (
        <div className="card">
          <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', marginBottom: 10 }}>
            Feature Importance
          </div>
          <ResponsiveContainer width="100%" height={140}>
            <BarChart data={features} layout="vertical" margin={{ left: 0, right: 10 }}>
              <XAxis type="number" hide />
              <YAxis type="category" dataKey="name" tick={{ fill: '#94a3b8', fontSize: 11 }} width={80} />
              <Tooltip
                contentStyle={{ backgroundColor: 'var(--color-bg-card)', border: '1px solid var(--color-border)', borderRadius: 8, fontSize: 12 }}
                formatter={(v) => [v.toFixed(4), 'Importance']}
              />
              <Bar dataKey="importance" radius={[0, 4, 4, 0]}>
                {features.map((_, i) => (
                  <Cell key={i} fill={`hsl(${240 + i * 20}, 70%, 65%)`} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* Retrain button */}
      <button
        className="btn-primary"
        onClick={handleRetrain}
        disabled={training || loading}
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}
      >
        <RefreshCw size={14} style={{ animation: training ? 'spin 1s linear infinite' : 'none' }} />
        {training ? 'Training…' : 'Retrain Model'}
      </button>

      <style>{`@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }`}</style>
    </div>
  )
}
