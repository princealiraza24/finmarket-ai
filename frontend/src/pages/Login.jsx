import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { TrendingUp } from 'lucide-react'

export default function Login() {
  const { login, register, loading, error } = useAuth()
  const navigate = useNavigate()
  const [mode, setMode] = useState('login') // 'login' | 'register'
  const [form, setForm] = useState({ name: '', email: '', password: '' })
  const [localError, setLocalError] = useState('')

  const handleChange = (e) => setForm({ ...form, [e.target.name]: e.target.value })

  const handleSubmit = async (e) => {
    e.preventDefault()
    setLocalError('')

    if (mode === 'login') {
      const res = await login(form.email, form.password)
      if (res.success) navigate('/dashboard')
      else setLocalError(res.message)
    } else {
      if (form.name.trim().length < 2) return setLocalError('Please enter your full name')
      if (form.password.length < 8) return setLocalError('Password must be at least 8 characters')
      const res = await register(form.name, form.email, form.password)
      if (res.success) {
        const loginRes = await login(form.email, form.password)
        if (loginRes.success) navigate('/dashboard')
      } else {
        setLocalError(res.message)
      }
    }
  }

  return (
    <div style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      backgroundColor: 'var(--color-bg-primary)',
    }}>
      <div style={{ width: '100%', maxWidth: 420, padding: '0 16px' }}>
        {/* Logo */}
        <div style={{ textAlign: 'center', marginBottom: 32 }}>
          <div style={{
            display: 'inline-flex', alignItems: 'center', gap: 10,
            backgroundColor: 'var(--color-accent)', borderRadius: 12,
            padding: '10px 20px', marginBottom: 16,
          }}>
            <TrendingUp size={24} color="white" />
            <span style={{ color: 'white', fontSize: 20, fontWeight: 700 }}>FinMarket AI</span>
          </div>
          <p style={{ color: 'var(--color-text-muted)', fontSize: 14, margin: 0 }}>
            Financial Market Analysis & Risk Management
          </p>
        </div>

        {/* Card */}
        <div className="card">
          {/* Tabs */}
          <div style={{ display: 'flex', marginBottom: 24, backgroundColor: 'var(--color-bg-secondary)', borderRadius: 8, padding: 4 }}>
            {['login', 'register'].map((m) => (
              <button
                key={m}
                onClick={() => { setMode(m); setLocalError('') }}
                style={{
                  flex: 1, padding: '8px 0', border: 'none', borderRadius: 6, cursor: 'pointer',
                  fontSize: 14, fontWeight: 500, transition: 'all 0.15s',
                  backgroundColor: mode === m ? 'var(--color-accent)' : 'transparent',
                  color: mode === m ? 'white' : 'var(--color-text-muted)',
                }}
              >
                {m === 'login' ? 'Sign In' : 'Register'}
              </button>
            ))}
          </div>

          <form onSubmit={handleSubmit}>
            {/* Full name: only needed when creating an account */}
            {mode === 'register' && (
              <div style={{ marginBottom: 16 }}>
                <label className="label">Full Name</label>
                <input
                  className="input-field"
                  name="name"
                  type="text"
                  placeholder="Enter your full name"
                  value={form.name}
                  onChange={handleChange}
                  required
                  autoFocus
                />
              </div>
            )}

            {/* Email is the login identifier in both modes */}
            <div style={{ marginBottom: 16 }}>
              <label className="label">Email</label>
              <input
                className="input-field"
                name="email"
                type="email"
                placeholder="Enter email"
                value={form.email}
                onChange={handleChange}
                required
                autoFocus={mode === 'login'}
              />
            </div>

            <div style={{ marginBottom: 24 }}>
              <label className="label">Password</label>
              <input
                className="input-field"
                name="password"
                type="password"
                placeholder={mode === 'register' ? 'At least 8 characters' : 'Enter password'}
                value={form.password}
                onChange={handleChange}
                required
              />
            </div>

            {(localError || error) && (
              <div style={{
                backgroundColor: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239,68,68,0.3)',
                borderRadius: 8, padding: '10px 14px', marginBottom: 16,
                color: 'var(--color-red)', fontSize: 14,
              }}>
                {localError || error}
              </div>
            )}

            <button className="btn-primary" type="submit" style={{ width: '100%' }} disabled={loading}>
              {loading ? 'Please wait...' : mode === 'login' ? 'Sign In' : 'Create Account'}
            </button>
          </form>
        </div>

        <p style={{ textAlign: 'center', marginTop: 16, color: 'var(--color-text-muted)', fontSize: 12 }}>
          Academic prototype · Not financial advice
        </p>
      </div>
    </div>
  )
}
