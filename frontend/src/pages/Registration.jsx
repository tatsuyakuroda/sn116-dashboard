import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { api, short, tao } from '../api.js'

function usePoll(fn, ms) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const load = useCallback(async () => {
    try {
      setData(await fn())
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [fn])
  useEffect(() => {
    load()
    const t = setInterval(load, ms)
    return () => clearInterval(t)
  }, [load, ms])
  return [data, error, load]
}

function Tile({ label, value, note }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {note && <div className="tile-note">{note}</div>}
    </div>
  )
}

function Status({ kind, children }) {
  const icon = { good: '●', warning: '▲', critical: '■', neutral: '○' }[kind]
  return (
    <span className={`status status-${kind}`}>
      <span aria-hidden>{icon}</span> {children}
    </span>
  )
}

function SubnetStats({ subnet, error }) {
  if (error) return <div className="banner banner-critical">Chain read failed: {error}</div>
  if (!subnet) return <div className="tiles"><Tile label="Loading chain state…" value="—" /></div>
  const full = subnet.neurons >= subnet.max_uids
  return (
    <div className="tiles">
      <Tile label="Registration burn" value={tao(subnet.burn_tao)} note={`${subnet.burn_rao.toLocaleString()} rao`} />
      <Tile
        label="UID slots"
        value={`${subnet.neurons} / ${subnet.max_uids}`}
        note={full ? 'Full: a new key replaces the lowest-pruned non-immune UID' : 'Open slots available'}
      />
      <Tile label="Registrations this interval" value={subnet.regs_this_interval ?? 0} note={`Interval ${subnet.adjustment_interval} blocks`} />
      <Tile
        label="Registration"
        value={subnet.registration_allowed ? <Status kind="good">Open</Status> : <Status kind="critical">Closed</Status>}
        note={`Immunity ${subnet.immunity_period.toLocaleString()} blocks`}
      />
      <Tile label="Block" value={subnet.block.toLocaleString()} note="Refreshes every 12 s" />
    </div>
  )
}

function LogBox({ lines }) {
  if (!lines?.length) return <div className="log empty">No activity yet.</div>
  return (
    <pre className="log">
      {[...lines].reverse().join('\n')}
    </pre>
  )
}

function ManualCard({ wallets, subnet, onDone }) {
  const [wallet, setWallet] = useState('')
  const [hotkey, setHotkey] = useState('')
  const [maxBurn, setMaxBurn] = useState('0.01')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [state, , reload] = usePoll(api.manualStatus, 2000)

  const w = wallets.find((x) => x.name === wallet)
  const hk = w?.hotkeys.find((h) => h.name === hotkey)

  useEffect(() => {
    if (!wallet && wallets.length) setWallet(wallets[0].name)
  }, [wallets, wallet])
  useEffect(() => {
    const first = w?.hotkeys.find((h) => h.uid == null) || w?.hotkeys[0]
    setHotkey(first?.name || '')
  }, [wallet]) // eslint-disable-line react-hooks/exhaustive-deps

  const prevRunning = React.useRef(false)
  useEffect(() => {
    if (prevRunning.current && !state?.running) onDone()
    prevRunning.current = !!state?.running
  }, [state?.running, onDone])

  const over = subnet && Number(maxBurn) < subnet.burn_tao

  async function submit(e) {
    e.preventDefault()
    setError(null)
    try {
      await api.registerManual({ wallet, hotkey, password, max_burn_tao: Number(maxBurn) })
      setPassword('')
      reload()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <section className="card">
      <header className="card-head">
        <h2>Manual registration</h2>
        <span className="muted">Register one hotkey now</span>
      </header>
      <form onSubmit={submit} className="form">
        <label>
          Wallet
          <select value={wallet} onChange={(e) => setWallet(e.target.value)}>
            {wallets.map((x) => <option key={x.name}>{x.name}</option>)}
          </select>
        </label>
        <label>
          Hotkey
          <select value={hotkey} onChange={(e) => setHotkey(e.target.value)}>
            {w?.hotkeys.map((h) => (
              <option key={h.name} value={h.name}>
                {h.name} · {short(h.ss58)} {h.uid != null ? `· UID ${h.uid}` : ''}
              </option>
            ))}
          </select>
        </label>
        <label>
          Max burn (τ)
          <input type="number" step="0.0001" min="0" value={maxBurn} onChange={(e) => setMaxBurn(e.target.value)} />
          <span className="hint">Refused if the live burn is higher. Now {tao(subnet?.burn_tao)}</span>
        </label>
        <label>
          Coldkey password
          <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
          <span className="hint">Typed into btcli's prompt only; never stored.</span>
        </label>
        {hk?.uid != null && <div className="banner banner-warning">▲ {hotkey} is already registered (UID {hk.uid}).</div>}
        {over && <div className="banner banner-warning">▲ Live burn is above your max; nothing will be sent.</div>}
        {error && <div className="banner banner-critical">■ {error}</div>}
        <button className="btn btn-primary" disabled={!hotkey || !password || state?.running || hk?.uid != null}>
          {state?.running ? 'Registering… (btcli ~30–60 s)' : `Register ${hotkey || ''} on SN116`}
        </button>
      </form>
      {state?.result && (
        <div className={`banner ${state.result.success ? 'banner-good' : 'banner-critical'}`}>
          {state.result.success ? '● Registered: ' : '■ Failed: '}{String(state.result.msg ?? '').replace(/\u200e/g, '')}
        </div>
      )}
      <LogBox lines={state?.log} />
    </section>
  )
}

function AutoCard({ wallets, subnet, onChange }) {
  const [wallet, setWallet] = useState('')
  const [selected, setSelected] = useState([])
  const [maxBurn, setMaxBurn] = useState('0.005')
  const [interval, setIntervalS] = useState('24')
  const [maxRegs, setMaxRegs] = useState('1')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [state, , reload] = usePoll(api.autoStatus, 3000)
  const running = state?.running

  useEffect(() => {
    if (!wallet && wallets.length) setWallet(wallets[0].name)
  }, [wallets, wallet])
  const w = wallets.find((x) => x.name === wallet)
  const free = useMemo(() => w?.hotkeys.filter((h) => h.uid == null) || [], [w])
  useEffect(() => setSelected(free.slice(0, 1).map((h) => h.name)), [wallet]) // eslint-disable-line react-hooks/exhaustive-deps

  const doneCount = state?.done?.length || 0
  useEffect(() => { if (doneCount) onChange() }, [doneCount, onChange])

  const toggle = (name) =>
    setSelected((s) => (s.includes(name) ? s.filter((x) => x !== name) : [...s, name]))

  async function start(e) {
    e.preventDefault()
    setError(null)
    try {
      await api.autoStart({
        wallet, hotkeys: selected, password,
        max_burn_tao: Number(maxBurn), interval_s: Number(interval), max_registrations: Number(maxRegs),
      })
      setPassword('')
      reload()
    } catch (err) {
      setError(err.message)
    }
  }

  async function stop() {
    await api.autoStop()
    reload()
  }

  return (
    <section className="card">
      <header className="card-head">
        <h2>Auto registration</h2>
        {running ? <span className="status status-good">● {state.status}</span> : <span className="muted">Watch the burn, register when it is ≤ your max</span>}
      </header>

      {running ? (
        <div className="auto-running">
          <dl className="kv">
            <dt>Wallet</dt><dd>{state.config.wallet}</dd>
            <dt>Max burn</dt><dd>{tao(state.config.max_burn_tao)}</dd>
            <dt>Last burn seen</dt><dd>{tao(state.last_burn_tao)} <span className="muted">{state.last_check}</span></dd>
            <dt>Queue</dt><dd>{state.queue.join(', ') || '—'}</dd>
            <dt>Registered</dt><dd>{doneCount} / {state.config.max_registrations}</dd>
            <dt>Check every</dt><dd>{state.config.interval_s} s</dd>
          </dl>
          <button className="btn btn-danger" onClick={stop}>Stop auto registration</button>
        </div>
      ) : (
        <form onSubmit={start} className="form">
          <label>
            Wallet
            <select value={wallet} onChange={(e) => setWallet(e.target.value)}>
              {wallets.map((x) => <option key={x.name}>{x.name}</option>)}
            </select>
          </label>
          <div className="field">
            <span>Hotkeys to register, in order ({selected.length} selected)</span>
            <div className="chips">
              {free.length === 0 && <span className="muted">Every hotkey in this wallet is registered.</span>}
              {free.map((h) => (
                <button type="button" key={h.name} className={`chip ${selected.includes(h.name) ? 'on' : ''}`} onClick={() => toggle(h.name)} title={h.ss58}>
                  {selected.includes(h.name) ? '✓ ' : ''}{h.name}
                </button>
              ))}
            </div>
          </div>
          <div className="row3">
            <label>
              Max burn (τ)
              <input type="number" step="0.0001" min="0" value={maxBurn} onChange={(e) => setMaxBurn(e.target.value)} />
            </label>
            <label>
              Check every (s)
              <input type="number" min="12" value={interval} onChange={(e) => setIntervalS(e.target.value)} />
            </label>
            <label>
              Max registrations
              <input type="number" min="1" value={maxRegs} onChange={(e) => setMaxRegs(e.target.value)} />
            </label>
          </div>
          <label>
            Coldkey password
            <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
            <span className="hint">Held in the backend's memory only while auto mode runs; cleared on stop.</span>
          </label>
          <div className="hint">
            Total spend is capped at max burn × max registrations
            {' '}= <b>{tao(Number(maxBurn) * Number(maxRegs), 4)}</b>. Live burn now: {tao(subnet?.burn_tao)}.
          </div>
          {error && <div className="banner banner-critical">■ {error}</div>}
          <button className="btn btn-primary" disabled={!selected.length || !password}>Start auto registration</button>
        </form>
      )}
      {state?.done?.length > 0 && (
        <div className="banner banner-good">● Registered: {state.done.map((d) => `${d.hotkey} @ ${tao(d.burn_tao)}`).join(', ')}</div>
      )}
      <LogBox lines={state?.log} />
    </section>
  )
}

function HotkeyTable({ wallets, onRefresh, loading }) {
  const [filter, setFilter] = useState('all')
  const rows = wallets.flatMap((w) => w.hotkeys.map((h) => ({ wallet: w.name, ...h })))
  const shown = rows.filter((r) => filter === 'all' || (filter === 'reg' ? r.uid != null : r.uid == null))
  const regCount = rows.filter((r) => r.uid != null).length
  return (
    <section className="card">
      <header className="card-head">
        <h2>My hotkeys</h2>
        <div className="toolbar">
          <div className="segmented">
            {[['all', `All ${rows.length}`], ['reg', `Registered ${regCount}`], ['free', `Not registered ${rows.length - regCount}`]].map(([id, label]) => (
              <button key={id} className={filter === id ? 'on' : ''} onClick={() => setFilter(id)}>{label}</button>
            ))}
          </div>
          <button className="btn" onClick={onRefresh} disabled={loading}>{loading ? 'Refreshing…' : 'Refresh'}</button>
        </div>
      </header>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Wallet</th><th>Hotkey</th><th>Address</th><th>Status</th><th className="num">UID</th></tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.ss58}>
                <td>{r.wallet}</td>
                <td>{r.name}</td>
                <td className="mono" title={r.ss58}>{short(r.ss58, 8)}</td>
                <td>{r.uid != null ? <Status kind="good">Registered</Status> : <Status kind="neutral">Not registered</Status>}</td>
                <td className="num">{r.uid ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function Registration() {
  const [subnet, subnetError] = usePoll(api.subnet, 12000)
  const [walletData, walletError, reloadWallets] = usePoll(api.wallets, 60000)
  const [loading, setLoading] = useState(false)
  const wallets = walletData?.wallets || []

  const refresh = useCallback(async () => {
    setLoading(true)
    await reloadWallets()
    setLoading(false)
  }, [reloadWallets])

  return (
    <div className="page">
      <div className="page-head">
        <h1>Registration</h1>
        <p className="muted">Burned registration of your hotkeys on subnet 116 (finney) through btcli.</p>
      </div>
      <SubnetStats subnet={subnet} error={subnetError} />
      {walletError && <div className="banner banner-critical">■ Wallets: {walletError}</div>}
      <div className="grid2">
        <ManualCard wallets={wallets} subnet={subnet} onDone={refresh} />
        <AutoCard wallets={wallets} subnet={subnet} onChange={refresh} />
      </div>
      <HotkeyTable wallets={wallets} onRefresh={refresh} loading={loading} />
    </div>
  )
}
