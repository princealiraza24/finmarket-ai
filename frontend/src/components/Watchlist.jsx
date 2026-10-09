import { useEffect, useState, useCallback } from 'react'
import client from '../api/client'
import { TrendingUp, TrendingDown, Minus } from 'lucide-react'

const ASSET_LABELS = {
  'EURUSD=X': 'EUR/USD',
  'GBPUSD=X': 'GBP/USD',
  'USDJPY=X': 'USD/JPY',
  'GC=F': 'Gold',
  'CL=F': 'Crude Oil',
  'AAPL': 'Apple',
  'MSFT': 'Microsoft',
  'GOOGL': 'Google',
  'TSLA': 'Tesla',
}

export default function Watchlist({ selectedSymbol, onSelectSymbol }) {
  const [quotes, setQuotes] = useState({})
  const [loading, setLoading] = useState(true)

  const fetchQuotes = useCallback(async () => {
    try {
      const { data } = await client.get('/market/quotes')
      const map = {}
      data.forEach((q) => { map[q.symbol] = q })
      setQuotes(map)
    } catch (err) {
      console.error('Watchlist fetch error:', err)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchQuotes()
    const interval = setInterval(fetchQuotes, 30000)
    return () => clearInterval(interval)
  }, [fetchQuotes])

  const symbols = Object.keys(ASSET_LABELS)

  return (
    <div style={{
      width: 220, minWidth: 220, backgroundColor: 'var(--color-bg-secondary)',
      borderRight: '1px solid var(--color-border)',
      display: 'flex', flexDirection: 'column', height: '100%', overflowY: 'auto',
    }}>
      <div style={{ padding: '16px 12px 8px', borderBottom: '1px solid var(--color-border)' }}>
        <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
          Watchlist
        </span>
      </div>

      {/* Asset groups */}
      {[
        { label: 'Forex', keys: ['EURUSD=X', 'GBPUSD=X', 'USDJPY=X'] },
        { label: 'Commodities', keys: ['GC=F', 'CL=F'] },
        { label: 'Stocks', keys: ['AAPL', 'MSFT', 'GOOGL', 'TSLA'] },
      ].map(({ label, keys }) => (
        <div key={label}>
          <div style={{ padding: '10px 12px 4px', fontSize: 10, color: 'var(--color-text-muted)', textTransform: 'uppercase', fontWeight: 600, letterSpacing: '0.08em' }}>
            {label}
          </div>
          {keys.map((sym) => {
            const q = quotes[sym]
            const isSelected = selectedSymbol === sym
            const change = q?.change_pct ?? 0
            const isUp = change > 0
            const isDown = change < 0

            return (
              <button
                key={sym}
                onClick={() => onSelectSymbol(sym)}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                  padding: '10px 12px', border: 'none', cursor: 'pointer', textAlign: 'left',
                  backgroundColor: isSelected ? 'rgba(99,102,241,0.15)' : 'transparent',
                  borderLeft: isSelected ? '3px solid var(--color-accent)' : '3px solid transparent',
                  transition: 'background-color 0.1s',
                }}
              >
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>
                    {ASSET_LABELS[sym]}
                  </div>
                  <div style={{ fontSize: 10, color: 'var(--color-text-muted)', marginTop: 1 }}>{sym}</div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  {loading ? (
                    <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>—</div>
                  ) : (
                    <>
                      <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>
                        {q?.price != null ? q.price.toFixed(4) : '—'}
                      </div>
                      <div style={{
                        fontSize: 11, fontWeight: 500, display: 'flex', alignItems: 'center', gap: 2, justifyContent: 'flex-end',
                        color: isUp ? 'var(--color-green)' : isDown ? 'var(--color-red)' : 'var(--color-text-muted)',
                      }}>
                        {isUp ? <TrendingUp size={10} /> : isDown ? <TrendingDown size={10} /> : <Minus size={10} />}
                        {change > 0 ? '+' : ''}{change.toFixed(2)}%
                      </div>
                    </>
                  )}
                </div>
              </button>
            )
          })}
        </div>
      ))}
    </div>
  )
}
