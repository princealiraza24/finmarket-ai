import { createContext, useContext, useState, useCallback } from 'react'
import client, { errorMessage } from '../api/client'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem('token'))
  const [user, setUser] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem('user'))
    } catch {
      return null
    }
  })
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  const isAuthenticated = !!token

  // NOTE: the backend logs in with EMAIL. OAuth2 calls the form field 'username',
  // so the email is sent in that field.
  const login = useCallback(async (email, password) => {
    setLoading(true)
    setError(null)
    try {
      // OAuth2PasswordRequestForm requires form-encoded body
      const params = new URLSearchParams()
      params.append('username', email)
      params.append('password', password)

      const { data } = await client.post('/auth/login', params, {
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      })

      localStorage.setItem('token', data.access_token)
      setToken(data.access_token)

      // Fetch user profile
      const meRes = await client.get('/auth/me', {
        headers: { Authorization: `Bearer ${data.access_token}` },
      })
      localStorage.setItem('user', JSON.stringify(meRes.data))
      setUser(meRes.data)

      return { success: true }
    } catch (err) {
      const message = errorMessage(err, 'Login failed')
      setError(message)
      return { success: false, message }
    } finally {
      setLoading(false)
    }
  }, [])

  const register = useCallback(async (name, email, password) => {
    setLoading(true)
    setError(null)
    try {
      await client.post('/auth/register', { name, email, password })
      return { success: true }
    } catch (err) {
      const message = errorMessage(err, 'Registration failed')
      setError(message)
      return { success: false, message }
    } finally {
      setLoading(false)
    }
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('token')
    localStorage.removeItem('user')
    setToken(null)
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ token, user, isAuthenticated, loading, error, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
