import { Component } from 'react'

/**
 * If any component crashes while rendering, React would normally unmount the
 * whole app and leave a blank page. This boundary catches the crash and shows
 * the error message instead, which makes bugs easy to find (and demo-safe).
 */
export default class ErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div style={{ padding: 32, color: '#f87171', fontFamily: 'monospace' }}>
        <h2>Something went wrong</h2>
        <pre style={{ whiteSpace: 'pre-wrap' }}>{String(this.state.error?.message || this.state.error)}</pre>
        <button onClick={() => window.location.reload()} style={{ marginTop: 12, padding: '8px 14px' }}>
          Reload page
        </button>
      </div>
    )
  }
}
