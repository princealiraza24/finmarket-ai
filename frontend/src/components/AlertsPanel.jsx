import { useCallback, useEffect, useRef, useState } from 'react'
import client, { errorMessage } from '../api/client'
import { Bell, X } from 'lucide-react'

const TYPES = [
  ['price_above', 'Price above'],
  ['price_below', 'Price below'],
  ['rsi_above', 'RSI above'],
  ['rsi_below', 'RSI below'],
]

export default function AlertsPanel({ symbol, interval }) {
  const [alerts, setAlerts] = useState([])
  const [type, setType] = useState('price_above')
  const [threshold, setThreshold] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const firstLoad = useRef(true)
  const alertsRef = useRef([])

  const loadAlerts = useCallback(async () => {
    try {
      const { data } = await client.get('/alerts')
      if (!firstLoad.current) {
        const triggered = data.find((item) =>
          item.status === 'triggered' &&
          !alertsRef.current.some((previous) => previous.alert_id === item.alert_id && previous.status === 'triggered')
        )
        if (triggered) setNotice(triggered.message || `${triggered.symbol} alert triggered`)
      }
      firstLoad.current = false
      alertsRef.current = data
      setAlerts(data)
    } catch (err) {
      setError(errorMessage(err, 'Could not load alerts'))
    }
  }, [])

  useEffect(() => {
    loadAlerts()
    const timer = setInterval(loadAlerts, 30000)
    return () => clearInterval(timer)
  }, [loadAlerts])

  const createAlert = async (event) => {
    event.preventDefault()
    setError(null)
    try {
      await client.post('/alerts', {
        symbol,
        alert_type: type,
        threshold: Number(threshold),
        interval,
        message,
      })
      setThreshold('')
      setMessage('')
      await loadAlerts()
    } catch (err) {
      setError(errorMessage(err, 'Could not create alert'))
    }
  }

  const cancelAlert = async (alertId) => {
    setError(null)
    try {
      await client.delete(`/alerts/${alertId}`)
      await loadAlerts()
    } catch (err) {
      setError(errorMessage(err, 'Could not cancel alert'))
    }
  }

  return (
    <div className="card">
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
        <Bell size={14} color="var(--color-accent)" />
        <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>Alerts</span>
      </div>
      {notice && (
        <div style={{ color: 'var(--color-green)', fontSize: 12, marginBottom: 8 }}>{notice}</div>
      )}
      <form onSubmit={createAlert} style={{ display: 'grid', gap: 7, marginBottom: 10 }}>
        <select className="input-field" value={type} onChange={(event) => setType(event.target.value)}>
          {TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <input className="input-field" type="number" step="any" min="0" max={type.startsWith('rsi') ? 100 : undefined} value={threshold} onChange={(event) => setThreshold(event.target.value)} placeholder={type.startsWith('rsi') ? 'RSI 0-100' : 'Price'} required />
        <input className="input-field" value={message} onChange={(event) => setMessage(event.target.value)} placeholder={`${symbol} alert note (optional)`} />
        <button className="btn-primary" type="submit">Add alert</button>
      </form>
      {error && <div style={{ color: 'var(--color-red)', fontSize: 12, marginBottom: 8 }}>{error}</div>}
      <div style={{ display: 'grid', gap: 6 }}>
        {alerts.map((alert) => (
          <div key={alert.alert_id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, fontSize: 12 }}>
            <span>{alert.symbol} {alert.alert_type.replace('_', ' ')} {alert.threshold} <strong>({alert.status})</strong></span>
            {alert.status === 'active' && <button onClick={() => cancelAlert(alert.alert_id)} aria-label="Cancel alert" style={{ border: 0, background: 'transparent', color: 'var(--color-text-muted)', cursor: 'pointer' }}><X size={14} /></button>}
          </div>
        ))}
      </div>
    </div>
  )
}
