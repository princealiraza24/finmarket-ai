import axios from 'axios'

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

const client = axios.create({
  baseURL: BASE_URL,
  headers: { 'Content-Type': 'application/json' },
})

// Attach JWT token to every request
client.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Redirect to login on 401
client.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

/**
 * Turn any API error into a readable string.
 * FastAPI returns `detail` as a string for normal errors but as an ARRAY of
 * objects for validation errors (HTTP 422). Rendering that array in React
 * would crash the page, so we flatten it here.
 */
function errorMessage(err, fallback = 'Something went wrong') {
  const detail = err?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join('; ')
  return detail || fallback
}

function getLatestComparison(symbol, interval = '1d') {
  return client.get(`/analysis/compare/${encodeURIComponent(symbol)}/latest`, {
    params: { interval },
  })
}

function runComparison(symbol, interval = '1d', nSplits = 5) {
  return client.post(`/analysis/compare/${encodeURIComponent(symbol)}`, null, {
    params: { interval, n_splits: nSplits },
  })
}

export default client
export { BASE_URL, errorMessage, getLatestComparison, runComparison }
