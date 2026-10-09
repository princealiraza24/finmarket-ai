const INDICATORS = [
  { key: 'sma20', label: 'SMA 20', color: '#f59e0b' },
  { key: 'sma50', label: 'SMA 50', color: '#8b5cf6' },
  { key: 'ema12', label: 'EMA 12', color: '#06b6d4' },
  { key: 'ema26', label: 'EMA 26', color: '#f97316' },
  { key: 'rsi', label: 'RSI 14', color: '#22c55e' },
  { key: 'macd', label: 'MACD', color: '#6366f1' },
  { key: 'bb', label: 'Bollinger Bands', color: '#818cf8' },
  { key: 'atr', label: 'ATR 14', color: '#94a3b8' },
]

export default function IndicatorPanel({ activeIndicators, onToggle }) {
  return (
    <div style={{ padding: '10px 0', borderBottom: '1px solid var(--color-border)' }}>
      <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em', marginBottom: 8 }}>
        Indicators
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {INDICATORS.map(({ key, label, color }) => {
          const active = activeIndicators.includes(key)
          return (
            <button
              key={key}
              onClick={() => onToggle(key)}
              style={{
                display: 'flex', alignItems: 'center', gap: 5, padding: '4px 10px',
                borderRadius: 20, border: `1px solid ${active ? color : 'var(--color-border)'}`,
                backgroundColor: active ? `${color}22` : 'transparent',
                color: active ? color : 'var(--color-text-muted)',
                cursor: 'pointer', fontSize: 12, fontWeight: 500, transition: 'all 0.15s',
              }}
            >
              <span style={{
                width: 8, height: 8, borderRadius: '50%',
                backgroundColor: active ? color : 'var(--color-border)',
              }} />
              {label}
            </button>
          )
        })}
      </div>
    </div>
  )
}
