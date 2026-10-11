import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer,
  CartesianGrid, ReferenceLine
} from 'recharts'
import client from '../api/client'
import { ArrowLeft, Play, TrendingUp, TrendingDown, BarChart2, Activity } from 'lucide-react'

const SYMBOLS = ['AAPL', 'MSFT', 'GOOGL', 'TSLA', 'EURUSD=X', 'GBPUSD=X', 'GC=F', 'CL=F']

export default function Backtest() {
  const navigate = useNavigate()
  const [form, setForm] = useState({
    symbol: 'AAPL',
    interval: '1d',
    period: '2y',
    initial_capital: 10000,
    risk_pct: 1,
    fee_pct: 0,
    slippage_pct: 0,
    max_leverage: 1,
  })
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const handleChange = (e) => setForm({ ...form, [e.target.name]: e.target.value })

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError(null)
    setResult(null)
    try {
      const { data } = await client.post('/backtest/run', {
        ...form,
        initial_capital: parseFloat(form.initial_capital),
        risk_pct: parseFloat(form.risk_pct),
        fee_pct: parseFloat(form.fee_pct),
        slippage_pct: parseFloat(form.slippage_pct),
        max_leverage: parseFloat(form.max_leverage),
      })
      setResult(data)
    } catch (err) {
      setError(err.response?.data?.detail || 'Backtest failed')
    } finally {
      setLoading(false)
    }
  }

  const metrics = result?.metrics

  const MetricCard = ({ label, value, color, icon: Icon }) => (
    <div className="card" style={{ textAlign: 'center' }}>
      {Icon && <Icon size={18} color={color || 'var(--color-accent)'} style={{ marginBottom: 6 }} />}
      <div style={{ fontSize: 22, fontWeight: 800, color: color || 'var(--color-text-primary)' }}>{value}</div>
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', fontWeight: 500, textTransform: 'uppercase', letterSpacing: '0.06em' }}>
        {label}
      </div>
    </div>
  )

  return (
    <div style={{ minHeight: '100vh', backgroundColor: 'var(--color-bg-primary)', padding: 20 }}>
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
        <button
          onClick={() => navigate('/dashboard')}
          style={{
            display: 'flex', alignItems: 'center', gap: 6, padding: '8px 14px',
            borderRadius: 8, border: '1px solid var(--color-border)', backgroundColor: 'transparent',
            color: 'var(--color-text-muted)', cursor: 'pointer', fontSize: 13,
          }}
        >
          <ArrowLeft size={14} /> Dashboard
        </button>
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700 }}>Strategy Backtester</h1>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--color-text-muted)' }}>
            RSI + MACD crossover strategy with ATR-based stop-loss
          </p>
        </div>
      </div>

      {/* Config Form */}
      <div className="card" style={{ marginBottom: 24 }}>
        <form onSubmit={handleSubmit}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12, marginBottom: 16 }}>
            <div>
              <label className="label">Symbol</label>
              <select className="input-field" name="symbol" value={form.symbol} onChange={handleChange}>
                {SYMBOLS.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
            <div>
              <label className="label">Interval</label>
              <select className="input-field" name="interval" value={form.interval} onChange={handleChange}>
                {['1d', '1h', '1wk'].map(i => <option key={i} value={i}>{i}</option>)}
              </select>
            </div>
            <div>
              <label className="label">Period</label>
              <select className="input-field" name="period" value={form.period} onChange={handleChange}>
                {['1y', '2y', '5y'].map(p => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>
            <div>
              <label className="label">Initial Capital ($)</label>
              <input className="input-field" name="initial_capital" type="number" min="100" value={form.initial_capital} onChange={handleChange} />
            </div>
            <div>
              <label className="label">Risk Per Trade (%)</label>
              <input className="input-field" name="risk_pct" type="number" min="0.1" max="10" step="0.1" value={form.risk_pct} onChange={handleChange} />
            </div>
            <div>
              <label className="label">Fee Per Side (%)</label>
              <input className="input-field" name="fee_pct" type="number" min="0" max="10" step="0.01" value={form.fee_pct} onChange={handleChange} />
            </div>
            <div>
              <label className="label">Slippage Per Side (%)</label>
              <input className="input-field" name="slippage_pct" type="number" min="0" max="10" step="0.01" value={form.slippage_pct} onChange={handleChange} />
            </div>
            <div>
              <label className="label">Max Leverage (x)</label>
              <input className="input-field" name="max_leverage" type="number" min="1" max="20" step="0.1" value={form.max_leverage} onChange={handleChange} />
            </div>
          </div>

          <button className="btn-primary" type="submit" disabled={loading} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Play size={14} /> {loading ? 'Running Backtest…' : 'Run Backtest'}
          </button>
        </form>
      </div>

      {error && (
        <div style={{
          backgroundColor: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)',
          borderRadius: 8, padding: '12px 16px', color: 'var(--color-red)', marginBottom: 20, fontSize: 14,
        }}>
          {error}
        </div>
      )}

      {/* Results */}
      {result && (
        <>
          {/* Metrics Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 12, marginBottom: 24 }}>
            <MetricCard
              label="Total Return"
              value={`${metrics.total_return_pct >= 0 ? '+' : ''}${metrics.total_return_pct}%`}
              color={metrics.total_return_pct >= 0 ? '#22c55e' : '#ef4444'}
              icon={metrics.total_return_pct >= 0 ? TrendingUp : TrendingDown}
            />
            <MetricCard label="Final Equity" value={`$${metrics.final_equity.toLocaleString()}`} />
            <MetricCard label="Win Rate" value={`${metrics.win_rate}%`} color={metrics.win_rate >= 50 ? '#22c55e' : '#f59e0b'} icon={Activity} />
            <MetricCard label="Total Trades" value={metrics.total_trades} icon={BarChart2} />
            <MetricCard label="Max Drawdown" value={`-${metrics.max_drawdown_pct}%`} color="#ef4444" />
            <MetricCard label="Sharpe Ratio" value={metrics.sharpe_ratio.toFixed(2)} color={metrics.sharpe_ratio >= 1 ? '#22c55e' : metrics.sharpe_ratio >= 0 ? '#f59e0b' : '#ef4444'} />
            <MetricCard label="Profit Factor" value={metrics.profit_factor == null ? '∞' : metrics.profit_factor.toFixed(2)} />
            <MetricCard label="Average Trade" value={`$${metrics.average_trade.toFixed(2)}`} color={metrics.average_trade >= 0 ? '#22c55e' : '#ef4444'} />
            <MetricCard label="Buy & Hold" value={`${metrics.benchmark_return_pct >= 0 ? '+' : ''}${metrics.benchmark_return_pct}%`} />
            <MetricCard label="Winners" value={metrics.winning_trades} color="#22c55e" />
            <MetricCard label="Losers" value={metrics.losing_trades} color="#ef4444" />
          </div>

          {/* Equity Curve */}
          {result.equity_curve?.length > 0 && (
            <div className="card" style={{ marginBottom: 24 }}>
              <h3 style={{ margin: '0 0 16px', fontSize: 14, fontWeight: 600 }}>Equity Curve</h3>
              <ResponsiveContainer width="100%" height={280}>
                <AreaChart data={result.equity_curve}>
                  <defs>
                    <linearGradient id="equityGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6366f1" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
                  <XAxis
                    dataKey="date"
                    tick={{ fill: '#94a3b8', fontSize: 11 }}
                    tickFormatter={(v) => v?.slice(0, 7) ?? ''}
                    interval="preserveStartEnd"
                  />
                  <YAxis tick={{ fill: '#94a3b8', fontSize: 11 }} tickFormatter={(v) => `$${v.toLocaleString()}`} />
                  <Tooltip
                    contentStyle={{ backgroundColor: 'var(--color-bg-card)', border: '1px solid var(--color-border)', borderRadius: 8, fontSize: 12 }}
                    formatter={(v) => [`$${v.toLocaleString()}`, 'Equity']}
                  />
                  <ReferenceLine y={form.initial_capital} stroke="#6366f1" strokeDasharray="4 4" />
                  <Area
                    type="monotone" dataKey="equity" stroke="#6366f1" strokeWidth={2}
                    fill="url(#equityGrad)"
                  />
                  <Area
                    type="monotone" dataKey="benchmark" stroke="#f59e0b" strokeWidth={2}
                    strokeDasharray="5 5" fill="none" name="Buy & Hold"
                  />
                </AreaChart>
              </ResponsiveContainer>
              {result.assumptions && (
                <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 8 }}>
                  Fees: {result.assumptions.fee_pct_per_side}% per side · Slippage: {result.assumptions.slippage_pct_per_side}% per side · Max leverage: {result.assumptions.max_leverage}x
                </div>
              )}
            </div>
          )}

          {/* Trades Table */}
          {result.trades?.length > 0 && (
            <div className="card">
              <h3 style={{ margin: '0 0 12px', fontSize: 14, fontWeight: 600 }}>Trade History ({result.trades.length} trades)</h3>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
                      {['#', 'Entry Date', 'Exit Date', 'Entry', 'Exit', 'PnL', 'Return %', 'Reason'].map(h => (
                        <th key={h} style={{ padding: '8px 12px', textAlign: 'left', color: 'var(--color-text-muted)', fontWeight: 500, fontSize: 11, textTransform: 'uppercase' }}>
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.trades.map((t, i) => (
                      <tr key={i} style={{ borderBottom: '1px solid rgba(42,45,62,0.5)' }}>
                        <td style={{ padding: '8px 12px', color: 'var(--color-text-muted)' }}>{i + 1}</td>
                        <td style={{ padding: '8px 12px' }}>{t.entry_date}</td>
                        <td style={{ padding: '8px 12px' }}>{t.exit_date}</td>
                        <td style={{ padding: '8px 12px', fontFamily: 'monospace' }}>{t.entry_price.toFixed(4)}</td>
                        <td style={{ padding: '8px 12px', fontFamily: 'monospace' }}>{t.exit_price.toFixed(4)}</td>
                        <td style={{ padding: '8px 12px', color: t.pnl >= 0 ? '#22c55e' : '#ef4444', fontWeight: 600 }}>
                          {t.pnl >= 0 ? '+' : ''}${t.pnl.toFixed(2)}
                        </td>
                        <td style={{ padding: '8px 12px', color: t.pnl_pct >= 0 ? '#22c55e' : '#ef4444' }}>
                          {t.pnl_pct >= 0 ? '+' : ''}{t.pnl_pct.toFixed(2)}%
                        </td>
                        <td style={{ padding: '8px 12px', color: 'var(--color-text-muted)', fontSize: 11 }}>
                          {t.exit_reason?.replace('_', ' ')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {result.trades?.length === 0 && (
            <div className="card" style={{ textAlign: 'center', color: 'var(--color-text-muted)', padding: 40 }}>
              No trades were generated. The strategy conditions were never met for this symbol/period.
            </div>
          )}
        </>
      )}
    </div>
  )
}
