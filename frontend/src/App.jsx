import { useState, useRef, useEffect, useCallback } from 'react'

const API_BASE = '/chat'
const PANEL_COUNTS = [2, 4, 6, 8]
const MODES = {
  concurrent: 'Concurrent',
  sequential: 'Sequential',
}

const mean = (xs) => {
  const vals = xs.filter((x) => typeof x === 'number')
  return vals.length ? Math.round(vals.reduce((a, b) => a + b, 0) / vals.length) : null
}

// Condense one run's per-panel results into the numbers the comparison table shows.
function summarizeRun(run) {
  const done = run.panels.filter((p) => p.status === 'completed')
  const batch = done.filter((p) => p.kind === 'batch')
  const stream = done.filter((p) => p.kind === 'stream')
  return {
    ...run,
    completed: done.length,
    maxInflight: Math.max(0, ...done.map((p) => p.summary?.inflight_at_start ?? 0)),
    coldLoads: done.filter((p) => p.summary?.cold_load).length,
    batchResponse: mean(batch.map((p) => p.ttlt)),
    batchServerTtft: mean(batch.map((p) => p.internalTtft)),
    streamTtft: mean(stream.map((p) => p.ttft)),
    streamTtlt: mean(stream.map((p) => p.ttlt)),
  }
}

async function fetchModels() {
  const resp = await fetch('/models')
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  return resp.json()
}

const STATS_POLL_MS = 500
const STATS_IDLE_POLL_MS = 3000
const MAX_SAMPLES = 600 // 5 minutes at 500 ms

// One /stats response → one point on the telemetry charts (server clock).
function toSample(data) {
  const gpu = data.gpu?.available ? data.gpu : null
  const resident = data.ollama_resident?.available ? data.ollama_resident : null
  return {
    t: gpu?.sampled_at_ms ?? data.sampled_at_ms,
    gpuUtil: gpu?.utilization_pct ?? null,
    gpuMem: gpu?.memory_used_mb ?? null,
    residentMb: resident?.vram_mb ?? null,
    models: resident ? resident.models.map((m) => m.name) : null,
  }
}

function Sparkline({ title, source, samples, field, unit, max, events }) {
  const W = 260
  const H = 44
  const pts = samples.filter((s) => s[field] != null)
  const latest = pts.length ? pts[pts.length - 1][field] : null
  const [hover, setHover] = useState(null)
  if (pts.length < 2) {
    return (
      <div className="min-w-[200px]">
        <div className="text-[10px] text-gray-400">{title}</div>
        <div className="text-[9px] text-gray-600">{source}</div>
        <div className="h-[44px] flex items-center text-[10px] text-gray-600">Collecting samples…</div>
      </div>
    )
  }
  const t0 = pts[0].t
  const span = Math.max(1, pts[pts.length - 1].t - t0)
  const top = max ?? (Math.max(...pts.map((p) => p[field])) * 1.1 || 1)
  const x = (t) => ((t - t0) / span) * W
  const y = (v) => H - 2 - (v / top) * (H - 4)
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p[field]).toFixed(1)}`).join(' ')
  const onMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const t = t0 + ((e.clientX - rect.left) / rect.width) * span
    let best = pts[0]
    for (const p of pts) if (Math.abs(p.t - t) < Math.abs(best.t - t)) best = p
    setHover(best)
  }
  return (
    <div className="min-w-[200px]">
      <div className="flex items-baseline gap-2 text-[10px] text-gray-400">
        <span>{title}</span>
        <span className="font-mono text-gray-200">
          {hover
            ? `${hover[field].toLocaleString()} ${unit} at +${((hover.t - t0) / 1000).toFixed(1)} s`
            : `${latest.toLocaleString()} ${unit}`}
        </span>
      </div>
      <div className="text-[9px] text-gray-600">{source}</div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        className="w-[260px] max-w-full h-[44px] block"
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
        role="img"
        aria-label={`${title}, latest ${latest} ${unit}`}
      >
        <line x1="0" x2={W} y1={H - 2} y2={H - 2} stroke="#374151" strokeWidth="1" />
        {events
          .filter((ev) => ev.t >= t0)
          .map((ev) => (
            <line key={`${ev.t}-${ev.model}`} x1={x(ev.t)} x2={x(ev.t)} y1="0" y2={H} stroke="#f59e0b" strokeWidth="1.5" strokeDasharray="3 2" />
          ))}
        <path d={path} fill="none" stroke="#22d3ee" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        {hover && <line x1={x(hover.t)} x2={x(hover.t)} y1="0" y2={H} stroke="#9ca3af" strokeWidth="1" />}
      </svg>
    </div>
  )
}

function Telemetry({ stats, samples, loadEvents, peakGpuMb, onResetPeak }) {
  const gpu = stats?.gpu
  const resident = stats?.ollama_resident
  const mb = (v) => (v != null ? `${Math.round(v).toLocaleString()} MB` : '—')
  return (
    <div className="flex flex-wrap items-start gap-x-8 gap-y-2 px-6 py-2 bg-gray-900/40 border-b border-gray-800 shrink-0 text-[10px] text-gray-400">
      <div>
        <div>
          Ollama resident model memory:{' '}
          <span className="font-mono text-cyan-400">{resident?.available ? mb(resident.vram_mb) : '—'}</span>
        </div>
        <div className="text-[9px] text-gray-600 max-w-[230px]">
          {resident?.available
            ? `Loaded models, not inference activity: ${resident.models.map((m) => m.name).join(', ') || 'none loaded'}. Source: Ollama /api/ps.`
            : `Unavailable (${resident?.error || 'not polled yet'}). Source: Ollama /api/ps.`}
        </div>
      </div>
      <div>
        <div>
          GPU memory used:{' '}
          <span className="font-mono text-cyan-400">
            {gpu?.available ? `${mb(gpu.memory_used_mb)} / ${mb(gpu.memory_total_mb)}` : '—'}
          </span>
        </div>
        <div>
          Peak GPU memory used: <span className="font-mono text-rose-400">{mb(peakGpuMb || null)}</span>{' '}
          <button onClick={onResetPeak} className="ml-1 underline text-gray-500 hover:text-gray-300 transition">
            reset
          </button>
        </div>
        <div className="text-[9px] text-gray-600 max-w-[230px]">
          {gpu?.available
            ? `${gpu.name}, all processes. Source: nvidia-smi on the backend host.`
            : `Unavailable (${gpu?.error || 'not polled yet'}). Source: nvidia-smi on the backend host.`}
        </div>
      </div>
      <Sparkline
        title="GPU utilization"
        source="nvidia-smi, whole GPU"
        samples={samples}
        field="gpuUtil"
        unit="%"
        max={100}
        events={loadEvents}
      />
      <Sparkline
        title="GPU memory used"
        source="nvidia-smi, whole GPU"
        samples={samples}
        field="gpuMem"
        unit="MB"
        max={gpu?.memory_total_mb}
        events={loadEvents}
      />
      {loadEvents.length > 0 && (
        <div className="text-[10px]">
          <div className="text-amber-300">Model load events</div>
          {loadEvents.slice(-3).map((ev) => (
            <div key={`${ev.t}-${ev.model}`} className="text-gray-400">
              <span className="font-mono">{new Date(ev.t).toLocaleTimeString()}</span> {ev.model}
            </div>
          ))}
          <div className="text-[9px] text-gray-600">Dashed lines on the charts. Source: new model in /api/ps.</div>
        </div>
      )}
    </div>
  )
}

function ChatMessage({ role, text, truncated, cancelled }) {
  return (
    <div className={`flex ${role === 'user' ? 'justify-end' : 'justify-start'} mb-2`}>
      <div
        className={`max-w-[90%] rounded-2xl px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap ${
          role === 'user'
            ? 'bg-indigo-600 text-white rounded-br-md'
            : 'bg-gray-800 text-gray-100 rounded-bl-md'
        } ${truncated ? 'opacity-40' : ''}`}
      >
        {text}
        {truncated && (
          <span className="ml-1.5 text-[9px] text-gray-400 italic font-medium not-italic">
            {cancelled ? '[cancelled]' : '[interrupted]'}
          </span>
        )}
      </div>
    </div>
  )
}

function TimingBar({ timing, loading, isBatch }) {
  const { ttft, ttlt, internalTtft, summary } = timing
  const show = (v) => (v != null ? `${v} ms` : loading ? '...' : '—')
  return (
    <div className="border-t border-gray-800 bg-gray-900/60">
      {isBatch ? (
        // A batch reply arrives all at once: its first visible token is its last,
        // so it gets one client-visible number rather than a TTFT equal to TTLT.
        <div className="flex items-center gap-3 px-2 py-1.5 text-[10px] text-gray-400">
          <span title="Backend-measured: request received → last token from Ollama. The client sees nothing before this.">
            Full response (backend):{' '}
            <span className="font-mono text-amber-400">{show(ttlt)}</span>
          </span>
        </div>
      ) : (
        <div className="flex items-center gap-3 px-2 py-1.5 text-[10px] text-gray-400">
          <span title="Backend-measured: request received → first token from Ollama">
            TTFT (backend): <span className="font-mono text-emerald-400">{show(ttft)}</span>
          </span>
          <span title="Backend-measured: request received → last token from Ollama">
            TTLT (backend): <span className="font-mono text-amber-400">{show(ttlt)}</span>
          </span>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-3 px-2 pb-1.5 text-[9px] text-gray-600">
        {isBatch && (
          <span title="When Ollama produced its first token. The batch client never sees this moment.">
            Server first token (hidden from client):{' '}
            <span className="font-mono text-gray-500">{show(internalTtft)}</span>
          </span>
        )}
        {summary && (
          <span title="Generations this backend had open against Ollama when this request arrived, including this one">
            In flight at start (backend): <span className="font-mono text-gray-500">{summary.inflight_at_start}</span>
          </span>
        )}
        {summary?.cold_load && (
          <span
            className="text-amber-300"
            title="Ollama's load_duration for this request. The model had to be loaded into memory first, which inflates every timing above."
          >
            Cold model load (Ollama): <span className="font-mono">{summary.ollama.load_ms} ms</span>
          </span>
        )}
      </div>
    </div>
  )
}

function Methodology({ open, onToggle }) {
  return (
    <div className="px-6 py-1.5 bg-gray-900/30 border-b border-gray-800 shrink-0 text-[11px] text-gray-400">
      <button onClick={onToggle} className="text-gray-400 hover:text-gray-200 transition">
        {open ? '▾' : '▸'} How these numbers are measured
      </button>
      {open && (
        <ul className="mt-1.5 mb-1 space-y-1 list-disc pl-5 text-gray-400 max-w-5xl">
          <li>
            The backend times every request, starting when it receives the request and stopping at the first and last
            token it gets from Ollama. Browser rendering and network delay to the browser are not included.
          </li>
          <li>
            Streaming panels report TTFT (first token) and TTLT (last token). A batch reply reaches the browser in one
            piece, so its only client-visible number is the full response time. The server-side first token is shown for
            reference only.
          </li>
          <li>
            Concurrent mode sends all N requests at once to one Ollama instance, so they compete for the same GPU and
            the timings include time spent waiting in Ollama's queue. Sequential mode sends one request at a time, so each gets the GPU
            to itself. Run the same prompt in both modes to separate contention from the effect of streaming.
          </li>
          <li>
            "In flight at start" counts how many generations this backend had open against Ollama when the request
            arrived, including that request.
          </li>
        </ul>
      )}
    </div>
  )
}

function RunComparison({ runs }) {
  const rows = ['concurrent', 'sequential'].map((m) => runs[m]).filter(Boolean)
  if (rows.length === 0) return null
  const cell = (v) => (v != null ? `${v.toLocaleString()} ms` : '—')
  return (
    <div className="px-6 py-2 bg-gray-900/30 border-b border-gray-800 shrink-0 overflow-x-auto">
      <table className="text-[11px] text-gray-400 whitespace-nowrap">
        <thead>
          <tr className="text-left text-gray-500">
            <th className="pr-5 font-medium">Last run</th>
            <th className="pr-5 font-medium">Panels (N)</th>
            <th className="pr-5 font-medium">Concurrency</th>
            <th className="pr-5 font-medium">Model</th>
            <th className="pr-5 font-medium">Stream TTFT (backend, mean)</th>
            <th className="pr-5 font-medium">Stream TTLT (backend, mean)</th>
            <th className="pr-5 font-medium">Batch full response (backend, mean)</th>
            <th className="pr-5 font-medium">Cold loads (Ollama)</th>
            <th className="pr-5 font-medium">Completed</th>
            <th className="pr-5 font-medium">Saved to runs/</th>
          </tr>
        </thead>
        <tbody className="font-mono">
          {rows.map((r) => (
            <tr key={r.mode}>
              <td className="pr-5 font-sans text-gray-300">{MODES[r.mode]}</td>
              <td className="pr-5">{r.panelCount}</td>
              <td className="pr-5">
                {r.mode === 'concurrent' ? `${r.panelCount} sent at once` : '1 at a time'}
                {r.maxInflight ? ` (max in flight ${r.maxInflight})` : ''}
              </td>
              <td className="pr-5">{r.model || 'default'}</td>
              <td className="pr-5 text-emerald-400">{cell(r.streamTtft)}</td>
              <td className="pr-5 text-amber-400">{cell(r.streamTtlt)}</td>
              <td className="pr-5 text-amber-400">{cell(r.batchResponse)}</td>
              <td className="pr-5">{r.coldLoads}</td>
              <td className="pr-5">
                {r.completed}/{r.panelCount}
              </td>
              <td className="pr-5 font-sans text-gray-500">{r.saved || 'saving…'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const STATUS_BADGES = {
  completed: { label: 'Completed', className: 'border-emerald-800 text-emerald-400 bg-emerald-950/40' },
  cancelled: { label: 'Cancelled', className: 'border-amber-700 text-amber-300 bg-amber-950/50' },
  error: { label: 'Error', className: 'border-rose-800 text-rose-400 bg-rose-950/40' },
}

function StatusBadge({ status }) {
  const badge = STATUS_BADGES[status]
  if (!badge) return null
  return <span className={`text-[9px] px-1.5 py-0.5 rounded border ${badge.className}`}>{badge.label}</span>
}

function ChatPanel({ title, messages, timing, loading, status, isBatch, prefix, prefixOpen, onPrefixChange, onTogglePrefix }) {
  const scrollRef = useRef(null)

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [messages])

  return (
    <div className="flex flex-col min-w-0 min-h-0 border border-gray-800 rounded-xl overflow-hidden bg-gray-900">
      <div className="px-3 py-1.5 text-xs font-semibold bg-gray-800/80 border-b border-gray-700 flex items-center gap-1.5 shrink-0">
        <span className={isBatch ? 'text-blue-400' : 'text-purple-400'}>●</span>
        <span className="truncate">{title}</span>
        <button
          onClick={onTogglePrefix}
          title="Toggle prompt prefix"
          className={`ml-auto text-[9px] px-1.5 py-0.5 rounded border transition ${
            prefixOpen || prefix
              ? 'border-indigo-600 text-indigo-400 bg-indigo-900/30 hover:bg-indigo-900/50'
              : 'border-gray-700 text-gray-500 hover:text-gray-300 hover:border-gray-500'
          }`}
        >
          {prefixOpen ? '▾ prefix' : '▸ prefix'}{prefix && !prefixOpen ? ' •' : ''}
        </button>
        {loading ? (
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
        ) : (
          <StatusBadge status={status} />
        )}
      </div>
      {prefixOpen && (
        <div className="shrink-0 border-b border-gray-700/60 bg-gray-800/40 px-2 py-1.5">
          <textarea
            value={prefix}
            onChange={(e) => onPrefixChange(e.target.value)}
            placeholder="Prompt prefix (prepended before shared message, not shown in history)…"
            rows={2}
            className="w-full rounded-lg bg-gray-900 border border-gray-700 px-2 py-1.5 text-[10px] text-gray-200 placeholder-gray-600 outline-none focus:ring-1 focus:ring-indigo-500 resize-none leading-relaxed"
          />
        </div>
      )}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-2 space-y-1 min-h-0">
        {messages.length === 0 && (
          <p className="text-gray-600 text-[10px] text-center mt-4">Waiting…</p>
        )}
        {messages.map((m, i) => (
          <ChatMessage key={i} role={m.role} text={m.text} truncated={m.truncated} cancelled={m.cancelled} />
        ))}
      </div>
      <TimingBar timing={timing} loading={loading} isBatch={isBatch} />
    </div>
  )
}

function initPanels(count) {
  return Array.from({ length: count }, () => ({
    messages: [],
    timing: { ttft: null, ttlt: null, internalTtft: null, summary: null },
    loading: false,
    status: 'idle', // idle | running | completed | cancelled | error
    prefix: '',
    prefixOpen: false,
  }))
}

export default function App() {
  const [input, setInput] = useState('')
  const [panelCount, setPanelCount] = useState(2)
  const [panels, setPanels] = useState(() => initPanels(2))
  const [stats, setStats] = useState(null)
  const [samples, setSamples] = useState([])
  const [loadEvents, setLoadEvents] = useState([])
  const [peakGpuMb, setPeakGpuMb] = useState(0)
  const samplesRef = useRef([])
  const loadEventsRef = useRef([])
  const [pendingCount, setPendingCount] = useState(null)
  const [availableModels, setAvailableModels] = useState([])
  const [selectedModel, setSelectedModel] = useState('')
  const [mode, setMode] = useState('concurrent')
  const [lastRuns, setLastRuns] = useState({})
  const [methodologyOpen, setMethodologyOpen] = useState(true)
  const abortRef = useRef(null)
  const pollRef = useRef(null)
  // Per-panel token accumulators (keyed by panel index). Streaming tokens land
  // here synchronously; a single requestAnimationFrame batches the flush to
  // React state so we render ~once per frame instead of once per token.
  const streamAccRef = useRef({})
  const rafPendingRef = useRef(false)
  const rafIdRef = useRef(null)

  // Fetch available models on mount
  useEffect(() => {
    fetchModels()
      .then(({ models, default: def }) => {
        setAvailableModels(models)
        setSelectedModel(def || models[0] || '')
      })
      .catch(() => {})
  }, [])

  const anyLoading = panels.some((p) => p.loading)
  const half = panelCount / 2
  const hasMessages = panels.some((p) => p.messages.length > 0)

  const resetPeak = useCallback(() => setPeakGpuMb(0), [])

  const pollStats = useCallback(async () => {
    try {
      const resp = await fetch('/stats')
      const data = await resp.json()
      const sample = toSample(data)
      setStats(data)
      if (sample.gpuMem != null) setPeakGpuMb((prev) => Math.max(prev, sample.gpuMem))
      // Refs hold the series so a finished run can export it synchronously.
      const prev = samplesRef.current
      const last = prev[prev.length - 1]
      if (last && last.t === sample.t && last.residentMb === sample.residentMb) return
      // A model present now but not in the previous sample was just loaded.
      if (last?.models && sample.models) {
        const added = sample.models.filter((m) => !last.models.includes(m))
        if (added.length) {
          loadEventsRef.current = [...loadEventsRef.current, ...added.map((model) => ({ t: sample.t, model }))]
          setLoadEvents(loadEventsRef.current)
        }
      }
      samplesRef.current = [...prev, sample].slice(-MAX_SAMPLES)
      setSamples(samplesRef.current)
    } catch {}
  }, [])

  // Poll fast while requests are active and slowly when idle, so the readouts
  // are live before the first run and the settled value is captured after it.
  useEffect(() => {
    pollStats()
    pollRef.current = setInterval(pollStats, anyLoading ? STATS_POLL_MS : STATS_IDLE_POLL_MS)
    return () => clearInterval(pollRef.current)
  }, [anyLoading, pollStats])

  // Abort every in-flight request. The browser closes each connection, the
  // backend sees the disconnect, and it closes its Ollama request in turn.
  const abortRun = useCallback(() => {
    if (abortRef.current) abortRef.current.abort()
  }, [])

  // Closing or navigating away aborts too, so no generation outlives the page.
  useEffect(() => {
    window.addEventListener('pagehide', abortRun)
    return () => {
      window.removeEventListener('pagehide', abortRun)
      abortRun()
    }
  }, [abortRun])

  const applyCountChange = useCallback((n) => {
    abortRun()
    setPanelCount(n)
    setPanels(initPanels(n))
    setPendingCount(null)
  }, [abortRun])

  const handleCountChange = useCallback(
    (e) => {
      const n = Number(e.target.value)
      if (!hasMessages) {
        applyCountChange(n)
      } else {
        setPendingCount(n)
      }
    },
    [hasMessages, applyCountChange],
  )

  const confirmCountChange = useCallback(() => {
    if (pendingCount !== null) applyCountChange(pendingCount)
  }, [pendingCount, applyCountChange])

  const cancelCountChange = useCallback(() => {
    setPendingCount(null)
  }, [])

  const updatePanel = useCallback((idx, updater) => {
    setPanels((prev) => {
      const next = [...prev]
      next[idx] = { ...next[idx], ...updater(next[idx]) }
      return next
    })
  }, [])

  // Flush all dirty stream accumulators to React state in a single setPanels
  // call. Runs either from a rAF (steady-state streaming) or synchronously
  // (to commit trailing tokens at stream end).
  const flushAllDirty = useCallback(() => {
    rafPendingRef.current = false
    const acc = streamAccRef.current
    const dirtyIdx = []
    for (const key in acc) {
      if (acc[key].dirty) {
        acc[key].dirty = false
        dirtyIdx.push(Number(key))
      }
    }
    if (dirtyIdx.length === 0) return
    setPanels((prev) => {
      const next = [...prev]
      for (const idx of dirtyIdx) {
        const entry = acc[idx]
        const panel = next[idx]
        if (!entry || !panel) continue
        const msgs = [...panel.messages]
        if (msgs.length > 0 && msgs[msgs.length - 1].role === 'assistant') {
          msgs[msgs.length - 1] = { role: 'assistant', text: entry.text }
        }
        next[idx] = {
          ...panel,
          messages: msgs,
          timing: { ...panel.timing, ttft: entry.ttft, ttlt: entry.ttlt },
        }
      }
      return next
    })
  }, [])

  // Schedule a flush on the next animation frame; idempotent while one is pending.
  const scheduleFlush = useCallback(() => {
    if (rafPendingRef.current) return
    rafPendingRef.current = true
    rafIdRef.current = requestAnimationFrame(flushAllDirty)
  }, [flushAllDirty])

  const handlePrefixChange = useCallback((idx, val) => {
    updatePanel(idx, () => ({ prefix: val }))
  }, [updatePanel])

  const handleTogglePrefix = useCallback((idx) => {
    updatePanel(idx, (p) => ({ prefixOpen: !p.prefixOpen }))
  }, [updatePanel])

  const handleSubmit = useCallback(
    async (e) => {
      e.preventDefault()
      const msg = input.trim()
      if (!msg) return

      setInput('')

      abortRun()
      // Cancel any pending flush and drop stale accumulators from the prior run.
      if (rafIdRef.current) cancelAnimationFrame(rafIdRef.current)
      rafPendingRef.current = false
      streamAccRef.current = {}
      const controller = new AbortController()
      abortRef.current = controller

      // Keep the last reading as the pre-run baseline for load-event detection.
      samplesRef.current = samplesRef.current.slice(-1)
      loadEventsRef.current = []
      setSamples(samplesRef.current)
      setLoadEvents([])

      const userMsg = { role: 'user', text: msg }
      const panelPrefixes = panels.map((p) => p.prefix.trim())

      // Snapshot each panel's conversation history before mutating state.
      // Skip truncated messages and any user turn whose following assistant reply is
      // truncated or missing (aborted batch with no response yet).
      const panelHistories = panels.map((p) => {
        const history = []
        const msgs = p.messages
        for (let j = 0; j < msgs.length; j++) {
          const m = msgs[j]
          if (m.truncated) continue
          if (m.role === 'user') {
            const next = msgs[j + 1]
            if (!next || next.truncated) continue
          }
          history.push({ role: m.role, content: m.text })
        }
        return history
      })

      // Reset all panels: mark any in-progress partial assistant message as truncated,
      // then add the new user message and reset timing/loading.
      setPanels((prev) =>
        prev.map((p) => {
          const msgs = [...p.messages]
          if (p.loading && msgs.length > 0 && msgs[msgs.length - 1].role === 'assistant') {
            msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], truncated: true }
          }
          return {
            messages: [...msgs, userMsg],
            timing: { ttft: null, ttlt: null, internalTtft: null, summary: null },
            loading: true,
            status: 'running',
            prefix: p.prefix,
            prefixOpen: p.prefixOpen,
          }
        })
      )

      const runMode = mode
      const runModel = selectedModel
      const startedAt = new Date().toISOString()

      // Run one panel to completion; resolves with its result, never rejects.
      const runPanel = async (i) => {
        const isBatch = i < half
        const result = { index: i, kind: isBatch ? 'batch' : 'stream', status: 'completed' }
        const body = JSON.stringify({
          message: msg,
          prefix: panelPrefixes[i] || undefined,
          history: panelHistories[i],
          model: runModel || undefined,
        })
        // fetch() is called before this function's first await, so in concurrent
        // mode every request leaves the browser in the same tick.
        const fetchPromise = fetch(`${API_BASE}/${isBatch ? 'batch' : 'stream'}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body,
          signal: controller.signal,
        })

        const fail = (message) => {
          result.status = 'error'
          result.error = message
          updatePanel(i, (p) => {
            const msgs = [...p.messages]
            // Replace the empty streaming placeholder rather than leaving a blank bubble.
            if (msgs.length > 0 && msgs[msgs.length - 1].role === 'assistant' && !msgs[msgs.length - 1].text) msgs.pop()
            return { messages: [...msgs, { role: 'assistant', text: `Error: ${message}` }] }
          })
        }

        try {
          const resp = await fetchPromise
          if (!resp.ok) {
            let errMsg = `HTTP ${resp.status}`
            try {
              const errJson = await resp.json()
              if (errJson.detail) errMsg = errJson.detail
            } catch {}
            fail(errMsg)
            return result
          }

          if (isBatch) {
            const data = await resp.json()
            Object.assign(result, {
              ttft: data.client_ttft_ms,
              ttlt: data.time_to_last_token_ms,
              internalTtft: data.internal_ttft_ms,
              summary: data.summary,
            })
            updatePanel(i, (p) => ({
              messages: [...p.messages, { role: 'assistant', text: data.response }],
              timing: {
                ttft: data.client_ttft_ms,
                ttlt: data.time_to_last_token_ms,
                internalTtft: data.internal_ttft_ms,
                summary: data.summary,
              },
            }))
            return result
          }

          const reader = resp.body.getReader()
          const decoder = new TextDecoder()

          // Accumulate tokens here (not in React state); the rAF flush reads this.
          const acc = { text: '', ttft: null, ttlt: null, dirty: false }
          streamAccRef.current[i] = acc

          // Add placeholder assistant message that the flush will fill in.
          updatePanel(i, (p) => ({
            messages: [...p.messages, { role: 'assistant', text: '' }],
          }))

          let buffer = ''
          let summary = null
          outer: while (true) {
            const { done, value } = await reader.read()
            if (done) break

            buffer += decoder.decode(value, { stream: true })
            const lines = buffer.split('\n')
            buffer = lines.pop() || ''

            for (const line of lines) {
              if (!line.startsWith('data: ')) continue
              const payload = JSON.parse(line.slice(6))

              if (payload.error) {
                // Drop the accumulator so no pending flush overwrites the error.
                delete streamAccRef.current[i]
                result.status = 'error'
                result.error = payload.error
                updatePanel(i, (p) => {
                  const msgs = [...p.messages]
                  msgs[msgs.length - 1] = { role: 'assistant', text: `Error: ${payload.error}` }
                  return { messages: msgs }
                })
                break outer
              }

              acc.text += payload.token
              acc.ttft = payload.time_to_first_token_ms
              acc.ttlt = payload.time_to_last_token_ms
              acc.dirty = true
              if (payload.summary) summary = payload.summary
              scheduleFlush()
            }
          }
          // Commit any trailing tokens synchronously so the final text is exact.
          flushAllDirty()
          if (result.status === 'completed') {
            Object.assign(result, { ttft: acc.ttft, ttlt: acc.ttlt, summary })
            updatePanel(i, (p) => ({ timing: { ...p.timing, summary } }))
          }
          return result
        } catch (err) {
          if (err.name === 'AbortError') {
            result.status = 'cancelled'
            flushAllDirty()
            // Keep whatever streamed so far, marked as cancelled; it stays out of history.
            if (!isBatch) {
              updatePanel(i, (p) => {
                const msgs = [...p.messages]
                const last = msgs[msgs.length - 1]
                if (last && last.role === 'assistant') msgs[msgs.length - 1] = { ...last, truncated: true, cancelled: true }
                return { messages: msgs }
              })
            }
          } else {
            fail(err.message)
          }
          return result
        } finally {
          delete streamAccRef.current[i]
          updatePanel(i, () => ({ loading: false, status: result.status }))
        }
      }

      const indices = Array.from({ length: panelCount }, (_, i) => i)
      let results
      if (runMode === 'concurrent') {
        results = await Promise.all(indices.map(runPanel))
      } else {
        // One panel at a time: each request has Ollama to itself.
        results = []
        for (const i of indices) {
          if (controller.signal.aborted) {
            results.push({ index: i, kind: i < half ? 'batch' : 'stream', status: 'cancelled' })
            updatePanel(i, () => ({ loading: false, status: 'cancelled' }))
            continue
          }
          results.push(await runPanel(i))
        }
      }

      // A newer run has replaced this one; don't report stale numbers.
      if (abortRef.current !== controller) return
      const run = summarizeRun({ mode: runMode, panelCount, model: runModel, prompt: msg, panels: results })
      setLastRuns((prev) => ({ ...prev, [runMode]: run }))

      // Save the run as a JSON artifact on the backend (runs/…json).
      const telemetry = samplesRef.current
      const events = loadEventsRef.current
      try {
        const resp = await fetch('/runs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt: msg,
            model: runModel || null,
            panel_count: panelCount,
            mode: runMode,
            started_at: startedAt,
            panels: results.map((r) => ({
              index: r.index,
              kind: r.kind,
              status: r.status,
              ttft_ms: r.ttft ?? null,
              ttlt_ms: r.ttlt ?? null,
              server_ttft_ms: r.internalTtft ?? r.summary?.server_ttft_ms ?? null,
              error: r.error ?? null,
              summary: r.summary ?? null,
            })),
            telemetry,
            load_events: events,
            client: { user_agent: navigator.userAgent },
          }),
        })
        const saved = resp.ok ? (await resp.json()).saved : `not saved (HTTP ${resp.status})`
        setLastRuns((prev) => (prev[runMode] === run ? { ...prev, [runMode]: { ...run, saved } } : prev))
      } catch (err) {
        setLastRuns((prev) => (prev[runMode] === run ? { ...prev, [runMode]: { ...run, saved: `not saved (${err.message})` } } : prev))
      }
    },
    [input, panelCount, half, panels, updatePanel, scheduleFlush, flushAllDirty, selectedModel, mode, abortRun],
  )

  // Grid layout: batch panels on left, stream panels on right
  const batchPanels = panels.slice(0, half)
  const streamPanels = panels.slice(half)

  return (
    <div className="flex flex-col h-screen max-h-screen">
      {/* Header */}
      <header className="px-6 py-2.5 bg-gray-900 border-b border-gray-800 shrink-0 flex items-center justify-between">
        <h1 className="text-lg font-bold tracking-tight">
          N-Streams{' '}
          <span className="text-gray-500 font-normal text-sm">— Batch vs Streaming</span>
        </h1>
        <div className="flex items-center gap-4 text-xs text-gray-400">
          {availableModels.length > 0 && (
            <select
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              disabled={anyLoading}
              className="rounded-lg bg-gray-800 border border-gray-700 px-2 py-1 text-[10px] text-gray-200 outline-none focus:ring-1 focus:ring-indigo-500 transition cursor-pointer"
            >
              {availableModels.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          )}
        </div>
      </header>

      <Telemetry
        stats={stats}
        samples={samples}
        loadEvents={loadEvents}
        peakGpuMb={peakGpuMb}
        onResetPeak={resetPeak}
      />

      {/* Input area */}
      <form
        onSubmit={handleSubmit}
        className="flex items-center gap-3 px-6 py-3 bg-gray-900/50 border-b border-gray-800 shrink-0"
      >
        <select
          value={pendingCount ?? panelCount}
          onChange={handleCountChange}
          disabled={anyLoading}
          className="rounded-xl bg-gray-800 border border-gray-700 px-3 py-2.5 text-sm text-gray-100 outline-none focus:ring-2 focus:ring-indigo-500 transition cursor-pointer"
        >
          {PANEL_COUNTS.map((n) => (
            <option key={n} value={n}>
              {n} panels
            </option>
          ))}
        </select>
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value)}
          disabled={anyLoading}
          title="Concurrent sends every panel's request at once. Sequential sends one at a time."
          className="rounded-xl bg-gray-800 border border-gray-700 px-3 py-2.5 text-sm text-gray-100 outline-none focus:ring-2 focus:ring-indigo-500 transition cursor-pointer"
        >
          {Object.entries(MODES).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask something…"
          className="flex-1 rounded-xl bg-gray-800 border border-gray-700 px-4 py-2.5 text-sm text-gray-100 placeholder-gray-500 outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent transition"
          disabled={anyLoading}
        />
        {anyLoading ? (
          <button
            type="button"
            onClick={abortRun}
            className="rounded-xl bg-rose-700 hover:bg-rose-600 px-5 py-2.5 text-sm font-medium transition"
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={!input.trim()}
            className="rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed px-5 py-2.5 text-sm font-medium transition"
          >
            Send
          </button>
        )}
      </form>

      <Methodology open={methodologyOpen} onToggle={() => setMethodologyOpen((v) => !v)} />
      <RunComparison runs={lastRuns} />

      {/* Panel count confirmation banner */}
      {pendingCount !== null && (
        <div className="flex items-center gap-3 px-6 py-2 bg-amber-950/60 border-b border-amber-700/50 shrink-0 text-xs">
          <span className="text-amber-300">
            Switch to <span className="font-semibold">{pendingCount} panels</span>? This will clear all conversation history.
          </span>
          <button
            onClick={confirmCountChange}
            className="rounded-lg bg-amber-600 hover:bg-amber-500 px-3 py-1 font-medium text-white transition"
          >
            Confirm
          </button>
          <button
            onClick={cancelCountChange}
            className="rounded-lg bg-gray-700 hover:bg-gray-600 px-3 py-1 font-medium text-gray-200 transition"
          >
            Cancel
          </button>
        </div>
      )}

      {/* Panel grid */}
      <div className="flex flex-1 gap-3 p-3 min-h-0 overflow-hidden">
        {/* Batch column */}
        <div className="flex-1 flex flex-col gap-3 min-w-0 min-h-0">
          <div className="text-[11px] font-semibold text-blue-400 uppercase tracking-wider px-1">
            Batch ({half})
          </div>
          <div
            className="flex-1 grid gap-3 min-h-0"
            style={{ gridTemplateRows: `repeat(${half}, 1fr)` }}
          >
            {batchPanels.map((p, i) => (
              <ChatPanel
                key={`batch-${i}`}
                title={`Batch #${i + 1}`}
                messages={p.messages}
                timing={p.timing}
                loading={p.loading}
                status={p.status}
                isBatch={true}
                prefix={p.prefix}
                prefixOpen={p.prefixOpen}
                onPrefixChange={(val) => handlePrefixChange(i, val)}
                onTogglePrefix={() => handleTogglePrefix(i)}
              />
            ))}
          </div>
        </div>

        {/* Stream column */}
        <div className="flex-1 flex flex-col gap-3 min-w-0 min-h-0">
          <div className="text-[11px] font-semibold text-purple-400 uppercase tracking-wider px-1">
            Streaming ({half})
          </div>
          <div
            className="flex-1 grid gap-3 min-h-0"
            style={{ gridTemplateRows: `repeat(${half}, 1fr)` }}
          >
            {streamPanels.map((p, i) => (
              <ChatPanel
                key={`stream-${i}`}
                title={`Stream #${i + 1}`}
                messages={p.messages}
                timing={p.timing}
                loading={p.loading}
                status={p.status}
                isBatch={false}
                prefix={p.prefix}
                prefixOpen={p.prefixOpen}
                onPrefixChange={(val) => handlePrefixChange(half + i, val)}
                onTogglePrefix={() => handleTogglePrefix(half + i)}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
