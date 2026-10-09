import { useState, useEffect, useCallback } from 'react'
import client, { errorMessage } from '../api/client'
import { Calculator, Save } from 'lucide-react'

export default function RiskCalculator({ symbol, interval }) {
  const [form, setForm] = useState({
    account_size: 10000,
    risk_pct: 1,
    entry: '',
    stop_loss: '',
    take_profit: '',
    direction: 'LONG',
  })
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  // --- Saved trade plans (stored in the `risk_records` table) ---
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState(null)   // { ok: boolean, text: string }
  const [plans, setPlans] = useState([])

  const loadPlans = useCallback(async () => {
    try {
      const { data } = await client.get('/risk/records')
      setPlans(data.slice(0, 5))                  // show the 5 most recent
    } catch {
      /* the list is optional; ignore errors */
    }
  }, [])

  useEffect(() => { loadPlans() }, [loadPlans])

  const handleChange = (e) => {
    setForm({ ...form, [e.target.name]: e.target.value })
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError(null)
    setResult(null)
    setSaveMsg(null)

    try {
      const entry = parseFloat(form.entry)
      const stop = parseFloat(form.stop_loss)
      const tp = form.take_profit ? parseFloat(form.take_profit) : null

      const [posRes, atrRes] = await Promise.all([
        client.post('/risk/position-size', {
          account_size: parseFloat(form.account_size),
          risk_pct: parseFloat(form.risk_pct),
          entry,
          stop_loss: stop,
        }),
        symbol ? client.post('/risk/atr-stop', {
          symbol,
          interval: interval || '1d',
          period: '3mo',
          direction: form.direction,
          entry,
          multiplier: 2.0,
        }) : null,
      ])

      let rrResult = null
      if (tp) {
        const rrRes = await client.post('/risk/risk-reward', { entry, stop_loss: stop, take_profit: tp })
        rrResult = rrRes.data
      }

      setResult({
        position: posRes.data,
        rr: rrResult,
        atr: atrRes?.data ?? null,
      })
    } catch (err) {
      setError(errorMessage(err, 'Calculation failed'))
    } finally {
      setLoading(false)
    }
  }

  // Save the current plan to the database for the logged-in user
  const handleSave = async () => {
    setSaveMsg(null)
    const entry = parseFloat(form.entry)
    const stop = parseFloat(form.stop_loss)
    const tp = parseFloat(form.take_profit)

    // Client-side sanity check (the server validates again): the chosen
    // direction must match the order of the three price levels.
    const validLong = stop < entry && entry < tp
    const validShort = tp < entry && entry < stop
    if ((form.direction === 'LONG' && !validLong) || (form.direction === 'SHORT' && !validShort)) {
      setSaveMsg({
        ok: false,
        text: form.direction === 'LONG'
          ? 'For a LONG trade: stop-loss < entry < take-profit.'
          : 'For a SHORT trade: take-profit < entry < stop-loss.',
      })
      return
    }

    setSaving(true)
    try {
      await client.post('/risk/records', {
        symbol,
        account_size: parseFloat(form.account_size),
        risk_pct: parseFloat(form.risk_pct),
        entry,
        stop_loss: stop,
        take_profit: tp,
      })
      setSaveMsg({ ok: true, text: 'Trade plan saved.' })
      loadPlans()
    } catch (err) {
      setSaveMsg({ ok: false, text: errorMessage(err, 'Could not save the plan') })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="card">
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
        <Calculator size={14} color="var(--color-accent)" />
        <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
          Risk Calculator
        </span>
      </div>

      <form onSubmit={handleSubmit}>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 8 }}>
          <div>
            <label className="label">Account ($)</label>
            <input className="input-field" name="account_size" type="number" value={form.account_size} onChange={handleChange} min="1" required />
          </div>
          <div>
            <label className="label">Risk %</label>
            <input className="input-field" name="risk_pct" type="number" value={form.risk_pct} onChange={handleChange} min="0.1" max="10" step="0.1" required />
          </div>
        </div>

        <div style={{ marginBottom: 8 }}>
          <label className="label">Direction</label>
          <div style={{ display: 'flex', gap: 6 }}>
            {['LONG', 'SHORT'].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setForm({ ...form, direction: d })}
                style={{
                  flex: 1, padding: '6px 0', borderRadius: 6, border: '1px solid',
                  borderColor: form.direction === d ? (d === 'LONG' ? '#22c55e' : '#ef4444') : 'var(--color-border)',
                  backgroundColor: form.direction === d ? (d === 'LONG' ? 'rgba(34,197,94,0.1)' : 'rgba(239,68,68,0.1)') : 'transparent',
                  color: form.direction === d ? (d === 'LONG' ? '#22c55e' : '#ef4444') : 'var(--color-text-muted)',
                  cursor: 'pointer', fontSize: 13, fontWeight: 600,
                }}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 8 }}>
          <div>
            <label className="label">Entry Price</label>
            <input className="input-field" name="entry" type="number" step="any" value={form.entry} onChange={handleChange} required placeholder="0.00" />
          </div>
          <div>
            <label className="label">Stop Loss</label>
            <input className="input-field" name="stop_loss" type="number" step="any" value={form.stop_loss} onChange={handleChange} required placeholder="0.00" />
          </div>
        </div>

        <div style={{ marginBottom: 12 }}>
          <label className="label">Take Profit (optional)</label>
          <input className="input-field" name="take_profit" type="number" step="any" value={form.take_profit} onChange={handleChange} placeholder="0.00" />
        </div>

        <button className="btn-primary" type="submit" style={{ width: '100%' }} disabled={loading}>
          {loading ? 'Calculating…' : 'Calculate'}
        </button>
      </form>

      {error && (
        <div style={{ color: 'var(--color-red)', fontSize: 13, marginTop: 10 }}>{error}</div>
      )}

      {result && (
        <div style={{ marginTop: 14, display: 'flex', flexDirection: 'column', gap: 8 }}>
          {/* Position Size */}
          <div style={{ backgroundColor: 'var(--color-bg-secondary)', borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 6, fontWeight: 600, textTransform: 'uppercase' }}>Position</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
              {[
                ['Units', result.position.units.toFixed(4)],
                ['Risk $', `$${result.position.risk_amount.toFixed(2)}`],
                ['Risk/Unit', result.position.risk_per_unit.toFixed(5)],
                ['Pos Value', `$${result.position.position_value.toFixed(2)}`],
              ].map(([k, v]) => (
                <div key={k}>
                  <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>{k}</div>
                  <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>{v}</div>
                </div>
              ))}
            </div>
          </div>

          {/* R:R Ratio */}
          {result.rr && (
            <div style={{
              backgroundColor: result.rr.is_favorable ? 'rgba(34,197,94,0.08)' : 'rgba(239,68,68,0.08)',
              border: `1px solid ${result.rr.is_favorable ? 'rgba(34,197,94,0.2)' : 'rgba(239,68,68,0.2)'}`,
              borderRadius: 8, padding: 10,
            }}>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 4, fontWeight: 600, textTransform: 'uppercase' }}>Risk/Reward</div>
              <div style={{ fontSize: 20, fontWeight: 800, color: result.rr.is_favorable ? '#22c55e' : '#ef4444' }}>
                {result.rr.risk_label}
              </div>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 2 }}>
                {result.rr.is_favorable ? '✓ Favorable (≥ 1:2)' : '✗ Unfavorable (< 1:2)'}
              </div>
            </div>
          )}

          {/* Save plan: needs a take-profit so the plan is complete */}
          {result.rr && (
            <div>
              <button
                type="button"
                className="btn-primary"
                style={{ width: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6 }}
                onClick={handleSave}
                disabled={saving}
              >
                <Save size={14} /> {saving ? 'Saving…' : `Save ${symbol || ''} trade plan`}
              </button>
              {saveMsg && (
                <div style={{ fontSize: 12, marginTop: 6, color: saveMsg.ok ? '#22c55e' : 'var(--color-red)' }}>
                  {saveMsg.text}
                </div>
              )}
            </div>
          )}

          {/* ATR Stop Suggestion */}
          {result.atr && (
            <div style={{ backgroundColor: 'var(--color-bg-secondary)', borderRadius: 8, padding: 10 }}>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 6, fontWeight: 600, textTransform: 'uppercase' }}>ATR Suggestion</div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                {[
                  ['ATR Stop', result.atr.suggested_stop.toFixed(5)],
                  ['ATR TP', result.atr.suggested_tp.toFixed(5)],
                  ['ATR Value', result.atr.atr_used.toFixed(5)],
                  ['Multiplier', `${result.atr.atr_multiplier}x`],
                ].map(([k, v]) => (
                  <div key={k}>
                    <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>{k}</div>
                    <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-primary)' }}>{v}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Recent saved plans */}
      {plans.length > 0 && (
        <div style={{ marginTop: 16, borderTop: '1px solid var(--color-border)', paddingTop: 10 }}>
          <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 6, fontWeight: 600, textTransform: 'uppercase' }}>
            Saved plans
          </div>
          {plans.map((p) => (
            <div key={p.risk_id} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '3px 0', color: 'var(--color-text-primary)' }}>
              <span style={{ fontWeight: 600 }}>{p.symbol}</span>
              <span style={{ color: 'var(--color-text-muted)' }}>
                {p.entry} → SL {p.stop_loss} / TP {p.take_profit}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
