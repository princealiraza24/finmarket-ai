import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Play } from 'lucide-react'
import {
  errorMessage,
  getLatestComparison,
  runComparison,
} from '../api/client'

const SYMBOLS = ['AAPL', 'MSFT', 'GOOGL', 'TSLA', 'EURUSD=X', 'GBPUSD=X', 'USDJPY=X', 'GC=F', 'CL=F']
const INTERVALS = ['1d', '1h', '15m', '5m']
const MODEL_ORDER = ['logistic_regression', 'random_forest', 'gradient_boosting', 'baseline']
const MODEL_LABELS = {
  logistic_regression: 'Logistic Regression',
  random_forest: 'Random Forest',
  gradient_boosting: 'Gradient Boosting',
  baseline: 'Baseline',
}

function percentage(value) {
  return value == null ? 'n/a' : `${(value * 100).toFixed(1)}%`
}

function accuracyWithStd(summary) {
  if (summary?.mean == null) return 'n/a'
  return `${percentage(summary.mean)} +/- ${percentage(summary.std)}`
}

function auc(value) {
  return value == null ? 'n/a' : value.toFixed(3)
}

function combinedConfusionMatrix(folds = []) {
  return folds.reduce((total, fold) => {
    const matrix = fold?.metrics?.confusion_matrix
    if (!Array.isArray(matrix) || matrix.length < 2) return total
    return [
      [total[0][0] + (matrix[0]?.[0] || 0), total[0][1] + (matrix[0]?.[1] || 0)],
      [total[1][0] + (matrix[1]?.[0] || 0), total[1][1] + (matrix[1]?.[1] || 0)],
    ]
  }, [[0, 0], [0, 0]])
}

function ModelBars({ model }) {
  const values = Object.entries(model.metrics.feature_importance || {})
    .sort(([, left], [, right]) => right - left)
  const maximum = values[0]?.[1] || 0
  const method = model.metrics.importance_source?.method || 'not available'

  return (
    <div className="card">
      <h3 style={{ margin: '0 0 4px', fontSize: 16 }}>{MODEL_LABELS[model.model_name]} Feature Importance</h3>
      <p style={{ margin: '0 0 14px', color: 'var(--color-text-muted)', fontSize: 12 }}>
        Importance method: {method}. Values are scaled within this model only.
      </p>
      {values.length === 0 ? (
        <p style={{ margin: 0, color: 'var(--color-text-muted)', fontSize: 13 }}>No feature importance is available.</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {values.map(([name, value]) => (
            <div key={name} style={{ display: 'grid', gridTemplateColumns: '130px 1fr 58px', gap: 8, alignItems: 'center', fontSize: 12 }}>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{name}</span>
              <div className="h-3 overflow-hidden rounded bg-slate-700">
                <div
                  className="h-full rounded bg-indigo-500"
                  style={{ width: `${maximum ? (value / maximum) * 100 : 0}%` }}
                />
              </div>
              <span style={{ color: 'var(--color-text-muted)', textAlign: 'right' }}>{value.toFixed(3)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function ConfusionMatrix({ model }) {
  const matrix = combinedConfusionMatrix(model.metrics.folds)
  return (
    <div className="card">
      <h3 style={{ margin: '0 0 4px', fontSize: 16 }}>{MODEL_LABELS[model.model_name]} Confusion Matrix</h3>
      <p style={{ margin: '0 0 12px', color: 'var(--color-text-muted)', fontSize: 12 }}>All test folds combined</p>
      <div style={{ display: 'grid', gridTemplateColumns: '72px repeat(2, minmax(56px, 1fr))', maxWidth: 300, textAlign: 'center', fontSize: 12 }}>
        <div />
        <div style={{ color: 'var(--color-text-muted)', paddingBottom: 6 }}>Down</div>
        <div style={{ color: 'var(--color-text-muted)', paddingBottom: 6 }}>Up</div>
        <div style={{ color: 'var(--color-text-muted)', display: 'flex', alignItems: 'center', justifyContent: 'flex-end', paddingRight: 8 }}>Down</div>
        <div className="rounded border border-slate-700 bg-slate-800 p-3">{matrix[0][0]}</div>
        <div className="rounded border border-slate-700 bg-slate-800 p-3">{matrix[0][1]}</div>
        <div style={{ color: 'var(--color-text-muted)', display: 'flex', alignItems: 'center', justifyContent: 'flex-end', paddingRight: 8 }}>Up</div>
        <div className="rounded border border-slate-700 bg-slate-800 p-3">{matrix[1][0]}</div>
        <div className="rounded border border-slate-700 bg-slate-800 p-3">{matrix[1][1]}</div>
      </div>
    </div>
  )
}

export default function ModelPerformance() {
  const navigate = useNavigate()
  const [symbol, setSymbol] = useState('AAPL')
  const [interval, setInterval] = useState('1d')
  const [comparison, setComparison] = useState(null)
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)
  const requestVersion = useRef(0)

  useEffect(() => {
    const version = ++requestVersion.current
    setLoading(true)
    setError(null)
    setComparison(null)

    getLatestComparison(symbol, interval)
      .then(({ data }) => {
        if (version === requestVersion.current) setComparison(data)
      })
      .catch((err) => {
        if (version !== requestVersion.current || err.name === 'CanceledError') return
        if (err.response?.status !== 404) setError(errorMessage(err, 'Could not load model comparison'))
      })
      .finally(() => {
        if (version === requestVersion.current) setLoading(false)
      })

  }, [symbol, interval])

  const handleRun = async () => {
    const version = requestVersion.current
    setRunning(true)
    setError(null)
    try {
      const { data } = await runComparison(symbol, interval, 5)
      if (version === requestVersion.current) setComparison(data)
    } catch (err) {
      if (version === requestVersion.current) setError(errorMessage(err, 'Could not run model comparison'))
    } finally {
      setRunning(false)
    }
  }

  const models = comparison?.models || []
  const baseline = models.find((model) => model.model_name === 'baseline')
  const baselineMean = baseline?.metrics?.baseline_accuracy_mean
  const winner = models.find((model) =>
    model.model_name !== 'baseline' && model.metrics.summary?.accuracy?.mean > baselineMean
  )

  return (
    <div style={{ minHeight: '100vh', backgroundColor: 'var(--color-bg-primary)', padding: 20 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
        <button onClick={() => navigate('/dashboard')} className="btn-primary" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <ArrowLeft size={14} /> Dashboard
        </button>
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700 }}>Model Performance</h1>
          <p style={{ margin: 0, color: 'var(--color-text-muted)', fontSize: 13 }}>Walk-forward comparison of stored model evaluations</p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div style={{ display: 'flex', alignItems: 'end', gap: 12, flexWrap: 'wrap' }}>
          <div style={{ minWidth: 160 }}>
            <label className="label" htmlFor="performance-symbol">Symbol</label>
            <select id="performance-symbol" className="input-field" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
              {SYMBOLS.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="performance-interval">Interval</label>
            <select id="performance-interval" className="input-field" value={interval} onChange={(event) => setInterval(event.target.value)}>
              {INTERVALS.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </div>
          <button className="btn-primary" type="button" onClick={handleRun} disabled={running} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <Play size={14} /> {running ? 'Running, this can take up to a minute' : 'Run comparison'}
          </button>
        </div>
      </div>

      {loading && <div className="card" style={{ marginBottom: 20 }}>Loading latest comparison…</div>}
      {error && (
        <div style={{ backgroundColor: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)', borderRadius: 8, padding: '12px 16px', color: 'var(--color-red)', marginBottom: 20, fontSize: 14 }}>
          {error}
        </div>
      )}
      {!loading && !error && !comparison && (
        <div className="card" style={{ marginBottom: 20 }}>
          <h2 style={{ margin: '0 0 8px', fontSize: 18 }}>No comparison available</h2>
          <p style={{ margin: 0, color: 'var(--color-text-muted)', fontSize: 14 }}>
            There is no stored model comparison for this symbol and interval. Run one to create the evaluation.
          </p>
        </div>
      )}

      {comparison && (
        <>
          <div className="card" style={{ marginBottom: 20 }}>
            <p style={{ margin: '0 0 10px', fontSize: 15, fontWeight: 600 }}>
              {winner
                ? `${MODEL_LABELS[winner.model_name]} had higher mean accuracy than the baseline. Check ROC-AUC and fold counts before trusting it.`
                : 'No model beat the baseline on average accuracy.'}
            </p>
            <p style={{ margin: 0, color: 'var(--color-text-muted)', fontSize: 12 }}>
              Rows used: {comparison.rows_used} · Splits: {comparison.n_splits} · Period: {comparison.period} · Horizon: {comparison.horizon}
            </p>
          </div>

          <div className="card" style={{ marginBottom: 20, overflowX: 'auto' }}>
            <table style={{ width: '100%', minWidth: 760, borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ color: 'var(--color-text-muted)', textAlign: 'left' }}>
                  {['Model', 'Accuracy (mean +/- std)', 'Balanced accuracy', 'ROC-AUC', 'F1', 'Folds beating baseline', 'Baseline mean accuracy'].map((heading) => (
                    <th key={heading} style={{ padding: '8px 10px', borderBottom: '1px solid var(--color-border)' }}>{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {MODEL_ORDER.map((name) => {
                  const model = models.find((item) => item.model_name === name)
                  if (!model) return null
                  const metrics = model.metrics
                  return (
                    <tr key={name} style={{ backgroundColor: name === 'baseline' ? 'rgba(99,102,241,0.16)' : 'transparent' }}>
                      <td style={{ padding: '10px', fontWeight: name === 'baseline' ? 700 : 500 }}>{MODEL_LABELS[name]}</td>
                      <td style={{ padding: '10px' }}>{accuracyWithStd(metrics.summary?.accuracy)}</td>
                      <td style={{ padding: '10px' }}>{percentage(metrics.summary?.balanced_accuracy?.mean)}</td>
                      <td style={{ padding: '10px' }}>{auc(metrics.summary?.roc_auc?.mean)}</td>
                      <td style={{ padding: '10px' }}>{percentage(metrics.summary?.f1?.mean)}</td>
                      <td style={{ padding: '10px' }}>{metrics.beats_baseline?.accuracy_folds ?? 0} / {comparison.n_splits}</td>
                      <td style={{ padding: '10px' }}>{percentage(metrics.baseline_accuracy_mean)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <p style={{ color: 'var(--color-text-muted)', fontSize: 12, margin: '0 0 16px' }}>
            Feature-importance values use each model’s own scale; the displayed method identifies how each model’s values were produced.
          </p>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16, marginBottom: 20 }}>
            {models.filter((model) => model.model_name !== 'baseline').map((model) => (
              <ModelBars key={model.model_name} model={model} />
            ))}
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 16 }}>
            {MODEL_ORDER.map((name) => {
              const model = models.find((item) => item.model_name === name)
              return model ? <ConfusionMatrix key={name} model={model} /> : null
            })}
          </div>
        </>
      )}

      <p style={{ margin: '24px 0 0', color: 'var(--color-text-muted)', fontSize: 12 }}>
        Simulated research output. Not financial advice. Accuracy near the baseline means no real predictive edge.
      </p>
    </div>
  )
}
