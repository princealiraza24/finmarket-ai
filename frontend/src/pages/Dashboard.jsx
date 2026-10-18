import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import Watchlist from '../components/Watchlist'
import CandlestickChart from '../components/CandlestickChart'
import IndicatorPanel from '../components/IndicatorPanel'
import SignalPanel from '../components/SignalPanel'
import RiskCalculator from '../components/RiskCalculator'
import AlertsPanel from '../components/AlertsPanel'
import { LogOut, TrendingUp } from 'lucide-react'

const INTERVALS = ['1d', '1h', '15m', '5m']
const DEFAULT_SYMBOLS = ['AAPL', 'EURUSD=X', 'GC=F', 'MSFT']

// Derive the WebSocket origin from the configured API URL so both stay in sync.
const WS_BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/^http/, 'ws')

export default function Dashboard() {
  const { user, token, logout } = useAuth()
  const navigate = useNavigate()
  const [selectedSymbol, setSelectedSymbol] = useState(DEFAULT_SYMBOLS[0])
  const [selectedInterval, setSelectedInterval] = useState('1d')
  const [activeIndicators, setActiveIndicators] = useState(['sma20', 'ema12', 'rsi'])
  const [liveQuote, setLiveQuote] = useState(null)

  const toggleIndicator = (key) => {
    setActiveIndicators(prev =>
      prev.includes(key) ? prev.filter(k => k !== key) : [...prev, key]
    )
  }

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  // Live price feed over WebSocket — reconnects whenever the symbol changes.
  useEffect(() => {
    let socket
    let retryTimer

    const connect = () => {
      // Browsers cannot set headers on a WebSocket, so the login token goes in the URL.
      socket = new WebSocket(
        `${WS_BASE}/market/ws/${encodeURIComponent(selectedSymbol)}?token=${encodeURIComponent(token)}`
      )

      socket.onmessage = (event) => {
        try {
          setLiveQuote(JSON.parse(event.data))
        } catch {
          /* ignore malformed frames */
        }
      }

      socket.onclose = (event) => {
        // 1008 = "policy violation": server rejected our token/symbol. Retrying
        // would just repeat the rejection, so only retry on other disconnects.
        if (event.code !== 1008) retryTimer = setTimeout(connect, 5000)
      }
    }

    setLiveQuote(null)
    connect()

    return () => {
      clearTimeout(retryTimer)
      socket.onclose = null
      socket.close()
    }
  }, [selectedSymbol, token])

  return (
    <div style={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
      {/* Sidebar */}
      <Watchlist selectedSymbol={selectedSymbol} onSelectSymbol={setSelectedSymbol} />

      {/* Main Content */}
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
        {/* Header */}
        <header style={{
          height: 64, backgroundColor: 'var(--color-bg-secondary)', borderBottom: '1px solid var(--color-border)',
          display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 20px',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <TrendingUp size={24} color="var(--color-accent)" />
            <div>
              <h1 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>FinMarket AI</h1>
              <p style={{ margin: 0, fontSize: 12, color: 'var(--color-text-muted)' }}>
                Market Analysis & Risk Management System
              </p>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>{user?.name}</span>
              <span style={{ fontSize: 11, padding: '2px 8px', borderRadius: 12, backgroundColor: 'var(--color-accent)', color: 'white' }}>
                {user?.role || 'user'}
              </span>
            </div>

            <button onClick={() => navigate('/backtest')} style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '6px 12px',
              borderRadius: 6, border: 'none', backgroundColor: 'var(--color-accent)',
              color: 'white', cursor: 'pointer', fontSize: 13, fontWeight: 600,
            }}>
              Backtester →
            </button>
            <button onClick={() => navigate('/model-performance')} style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '6px 12px',
              borderRadius: 6, border: '1px solid var(--color-border)', backgroundColor: 'transparent',
              color: 'var(--color-text-primary)', cursor: 'pointer', fontSize: 13, fontWeight: 600,
            }}>
              Model Performance
            </button>
            <button onClick={handleLogout} style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '6px 12px',
              borderRadius: 6, border: '1px solid var(--color-border)', backgroundColor: 'transparent',
              color: 'var(--color-text-muted)', cursor: 'pointer', fontSize: 13,
            }}>
              <LogOut size={14} /> Log Out
            </button>
          </div>
        </header>

        {/* Toolbar */}
        <div style={{
          padding: '10px 20px', backgroundColor: 'var(--color-bg-secondary)', borderBottom: '1px solid var(--color-border)',
          display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap',
        }}>
          {/* Symbol selector */}
          <select
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            style={{
              padding: '6px 12px', borderRadius: 6, border: '1px solid var(--color-border)',
              backgroundColor: 'var(--color-bg-card)', color: 'var(--color-text-primary)',
              cursor: 'pointer', fontSize: 13,
            }}
          >
            {['AAPL', 'MSFT', 'GOOGL', 'TSLA', 'EURUSD=X', 'GBPUSD=X', 'USDJPY=X', 'GC=F', 'CL=F'].map(s => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>

          {/* Interval selector */}
          <div style={{ display: 'flex', gap: 4 }}>
            {INTERVALS.map(i => (
              <button
                key={i}
                onClick={() => setSelectedInterval(i)}
                style={{
                  padding: '6px 12px', borderRadius: 6, border: '1px solid',
                  backgroundColor: selectedInterval === i ? 'var(--color-accent)' : 'var(--color-bg-card)',
                  borderColor: selectedInterval === i ? 'var(--color-accent)' : 'var(--color-border)',
                  color: selectedInterval === i ? 'white' : 'var(--color-text-primary)',
                  cursor: 'pointer', fontSize: 12, fontWeight: 500,
                }}
              >
                {i.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        {/* Content Grid */}
        <main style={{ flex: 1, padding: 20, overflowY: 'auto', backgroundColor: 'var(--color-bg-primary)' }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 320px', gap: 20, height: '100%' }}>
            {/* Chart Section */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {/* Chart Container */}
              <div style={{
                flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0,
                backgroundColor: 'var(--color-bg-card)', border: '1px solid var(--color-border)', borderRadius: 12,
                overflow: 'hidden',
              }}>
                <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--color-border)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text-primary)' }}>
                      {selectedSymbol} Price Action
                    </span>
                    <span style={{
                      fontSize: 11, padding: '2px 8px', borderRadius: 6,
                      backgroundColor: 'rgba(99,102,241,0.15)', color: 'var(--color-accent)'
                    }}>
                      {selectedInterval.toUpperCase()}
                    </span>

                    {liveQuote?.price != null && (
                      <span style={{
                        display: 'flex', alignItems: 'center', gap: 6, marginLeft: 'auto',
                        fontSize: 13, fontWeight: 700,
                        color: (liveQuote.change_pct ?? 0) >= 0 ? 'var(--color-green)' : 'var(--color-red)',
                      }}>
                        <span style={{
                          width: 7, height: 7, borderRadius: '50%', backgroundColor: 'currentColor',
                          animation: 'livePulse 1.6s ease-in-out infinite',
                        }} />
                        {liveQuote.price.toFixed(4)}
                        <span style={{ fontSize: 11, fontWeight: 500 }}>
                          {liveQuote.change_pct >= 0 ? '+' : ''}{liveQuote.change_pct?.toFixed(2)}%
                        </span>
                      </span>
                    )}
                  </div>
                  <IndicatorPanel activeIndicators={activeIndicators} onToggle={toggleIndicator} />
                </div>
                <div style={{ flex: 1, padding: 8, position: 'relative' }}>
                  <CandlestickChart
                    symbol={selectedSymbol}
                    interval={selectedInterval}
                    period={selectedInterval === '1d' ? '2y' : '1mo'}
                    activeIndicators={activeIndicators}
                  />
                </div>
              </div>
            </div>

            {/* Sidebar Panels */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12, overflowY: 'auto', minHeight: 0 }}>
              <SignalPanel symbol={selectedSymbol} interval={selectedInterval} />
              <RiskCalculator symbol={selectedSymbol} interval={selectedInterval} />
              <AlertsPanel symbol={selectedSymbol} interval={selectedInterval} />
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}
