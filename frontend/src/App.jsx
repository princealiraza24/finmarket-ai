import { BrowserRouter, Routes, Route, Navigate, Link } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Backtest from './pages/Backtest'
import ErrorBoundary from './components/ErrorBoundary'

function ProtectedRoute({ children }) {
  const { isAuthenticated } = useAuth()
  return isAuthenticated ? children : <Navigate to="/login" replace />
}

function AppNav() {
  const { isAuthenticated } = useAuth()
  return (
    <>
      {/* Navigation bar for Backtest link — shown inside Dashboard via its own header */}
      {isAuthenticated && (
        <div style={{
          position: 'fixed', bottom: 20, right: 20, zIndex: 1000,
          display: 'flex', gap: 8,
        }}>
          <Link to="/backtest" style={{
            padding: '10px 16px', borderRadius: 8, textDecoration: 'none',
            backgroundColor: 'var(--color-accent)', color: 'white',
            fontSize: 13, fontWeight: 600, boxShadow: '0 4px 12px rgba(99,102,241,0.4)',
          }}>
            Backtester →
          </Link>
        </div>
      )}
    </>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppNav />
        <ErrorBoundary>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/backtest"
            element={
              <ProtectedRoute>
                <Backtest />
              </ProtectedRoute>
            }
          />
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
        </ErrorBoundary>
      </BrowserRouter>
    </AuthProvider>
  )
}
