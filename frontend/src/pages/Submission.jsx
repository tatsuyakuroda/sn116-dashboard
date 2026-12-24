import React, { useCallback, useEffect, useState } from 'react'
import { api, short } from '../api.js'
import { useChallenge } from '../challenge.jsx'

// Polls fn every ms. A new fn (another challenge) clears what is shown first, and a reply that arrives after the
// switch is dropped, so one challenge's door or kits are never shown under another's name. fn null: wait.
function usePoll(fn, ms) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const live = React.useRef(fn)
  live.current = fn
  const load = useCallback(async () => {
    if (!fn) return
    try {
      const value = await fn()
      if (live.current !== fn) return
      setData(value)
      setError(null)
    } catch (e) {
      if (live.current === fn) setError(e.message)
    }
  }, [fn])
  useEffect(() => {
    setData(null)
    setError(null)
    load()
    const t = setInterval(load, ms)
    return () => clearInterval(t)
  }, [load, ms])
  return [data, error, load]
}

// The recipe's training settings, whatever the challenge's trainer calls them.
const TRAINING_LABEL = { learning_rate: 'lr', polish_lbfgs_steps: 'L-BFGS', train_fraction: 'train', batch_size: 'batch', weight_decay: 'decay' }
const trainingLine = (t) =>
  Object.entries(t || {})
    .filter(([k, v]) => v != null && typeof v !== 'object' && k !== 'min_lr_ratio')
    .sort(([a], [b]) => (a === 'steps' ? -1 : b === 'steps' ? 1 : 0))
    .slice(0, 6)
    .map(([k, v]) => `${TRAINING_LABEL[k] || k.replace(/_/g, ' ')} ${v}`)
    .join(' · ')

function CopyBox({ text }) {
  const [done, setDone] = useState(false)
  return (
    <div className="cmd">
      <code>{text}</code>
      <button
        className="btn btn-small"
        onClick={() => {
          navigator.clipboard?.writeText(text)
          setDone(true)
          setTimeout(() => setDone(false), 1200)
        }}
      >
        {done ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(t)
  }, [ms])
  return now
}

const mmss = (ms) => {
  if (ms == null) return '—'
  if (ms <= 0) return 'now'
  const s = Math.round(ms / 1000)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h ? `${h} h ${String(m).padStart(2, '0')} min` : `${m}:${sec}`
}
const hhmm = (iso) => (iso ? `${iso.slice(11, 16)} UTC` : '—')
const dayHhmm = (iso) => (iso ? `${iso.slice(5, 10)} ${iso.slice(11, 16)} UTC` : '—')
const fmtInt = (n) => (n == null ? '—' : n.toLocaleString('en-US'))

function EpochCard({ epoch, error }) {
  const now = useNow()
  if (error) return <div className="banner banner-warning">▲ Epoch: {error}</div>
  const e = epoch
  // Count down from the chain's own block time, so the clock doesn't depend on this machine's offset.
  const base = e ? e.block_time_ms || Date.now() : null
  const chainTarget = e ? base + e.blocks_left * e.block_seconds * 1000 : null
  const carbonTarget = e ? base + e.carbon.blocks_left * e.block_seconds * 1000 : null
  const chainLeft = e ? chainTarget - now : null
  const carbonLeft = e ? carbonTarget - now : null
  const elapsed = e ? Math.min(1, Math.max(0, 1 - chainLeft / (e.epoch_seconds * 1000))) : 0
  const k = e?.king
  const halvingLeft = k?.next_halving_utc ? new Date(k.next_halving_utc).getTime() - now : null

  return (
    <section className="card epoch-card">
      <header className="card-head">
        <h2>Epoch status</h2>
        <span className="muted small">
          Block <span className="num">{fmtInt(e?.block)}</span> · {e ? hhmm(e.block_utc) : '—'} · 12 s blocks
        </span>
      </header>
      <div className="epoch-grid">
        <div className="epoch-cell">
          <div className="tile-label">Next chain epoch (emission payout)</div>
          <div className="tile-value hero num-inline">{mmss(chainLeft)}</div>
          <div className="progress" title={`${Math.round(elapsed * 100)}% of this epoch has passed`}>
            <div className="progress-bar" style={{ width: `${elapsed * 100}%` }} />
          </div>
          <div className="tile-note">
            {e ? <>Block {fmtInt(e.next_step_block)} ≈ {hhmm(e.next_step_utc)} · last at {hhmm(e.last_step_utc)}</> : '—'}
          </div>
          <div className="tile-note">
            {e ? `Every ${e.tempo} blocks ≈ ${Math.round(e.epoch_seconds / 60)} min · ${e.epochs_per_day.toFixed(0)} a day. Rewards for the king are paid here.` : ''}
          </div>
        </div>
        <div className="epoch-cell">
          <div className="tile-label">Carbon epoch</div>
          <div className="tile-value num-inline">#{fmtInt(e?.carbon?.epoch)}</div>
          <div className="tile-note">
            {e ? <>{e.carbon.blocks_into} / 360 blocks · #{fmtInt(e.carbon.epoch + 1)} in {mmss(carbonLeft)} ({hhmm(e.carbon.next_utc)})</> : '—'}
          </div>
          <div className="tile-note">Carbon dates crowns with this counter (block ÷ 360), so it's what the board's “since epoch” refers to.</div>
        </div>
        <div className="epoch-cell">
          <div className="tile-label">👑 {e?.name ? `${e.name} king's` : "King's"} crown clock</div>
          {k?.error ? (
            <div className="tile-note">▲ {k.error}</div>
          ) : (
            <>
              <div className="tile-value num-inline">
                {k?.held_hours != null ? (k.held_hours < 48 ? `${k.held_hours.toFixed(1)} h` : `${(k.held_hours / 24).toFixed(1)} d`) : '—'}
                <span className="muted tile-sub"> held</span>
              </div>
              <div className="tile-note">
                {k ? <>Since Carbon epoch #{fmtInt(k.since_epoch)} ({dayHhmm(k.crowned_utc)}) · {k.epochs_held} epoch{k.epochs_held === 1 ? '' : 's'}</> : '—'}
              </div>
              <div className="tile-note">
                {k?.share_now != null
                  ? <>Pay now {Math.round(k.share_now * 100)}% of the slot · halves in {mmss(halvingLeft)} ({dayHhmm(k.next_halving_utc)})</>
                  : ''}
              </div>
              <div className="tile-note">
                {k?.alpha_last_epoch != null
                  ? <>Earned {k.alpha_last_epoch.toFixed(1)} α last epoch ≈ {(k.alpha_last_epoch * (k.alpha_price_tao || 0)).toFixed(3)} τ · score to beat {k.to_beat}</>
                  : ''}
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  )
}

function DoorTiles({ door, error, signers }) {
  if (error) return <div className="banner banner-critical">■ Door: {error}</div>
  const koth = door?.koth
  return (
    <div className="tiles">
      <div className="tile">
        <div className="tile-label">Live door</div>
        <div className="tile-value">{door ? `${door.name} v${door.version}` : '—'}</div>
        <div className="tile-note">
          {door?.open == null ? '…' : door.open
            ? <span className="status status-good"><span>●</span> Open to submissions</span>
            : <span className="status status-critical"><span>■</span> {door.error || 'Closed'}</span>}
        </div>
      </div>
      <div className="tile tile-hero">
        <div className="tile-label">Score to beat</div>
        <div className="tile-value hero">{koth?.to_beat?.toFixed(3) ?? '—'}</div>
        <div className="tile-note">King {koth?.king?.total?.toFixed(3) ?? '—'} + margin {koth?.margin ?? '—'}</div>
      </div>
      <div className="tile">
        <div className="tile-label">Fee per graded try</div>
        <div className="tile-value">{door?.fee_tao != null ? `${door.fee_tao} τ` : '—'}</div>
        <div className="tile-note">{door?.fee_gamma ? `or ${door.fee_gamma} Gamma` : ''} · 100 tries/day · 1 in flight per hotkey</div>
      </div>
      <div className="tile">
        <div className="tile-label">Signers running</div>
        <div className="tile-value">{signers ?? '—'}</div>
        <div className="tile-note">carbon-miner-signer holds your hotkey and signs the fee</div>
      </div>
    </div>
  )
}

function PreparedList({ data, error, selected, onSelect }) {
  const items = data?.items || []
  return (
    <section className="card">
      <header className="card-head">
        <h2>Prepared versions</h2>
        <span className="muted">{data ? `${data.name} envelopes` : 'Exported envelopes'} under {data?.roots?.join(', ') || '…'}</span>
      </header>
      {error && <div className="banner banner-critical">■ {error}</div>}
      {!items.length && data && (
        <div className="muted">
          No folder with a {data.name} recipe.json + source-envelope.json found. Export a kit's envelope into one of the folders above.
        </div>
      )}
      <div className="prepared">
        {items.map((it) => (
          <div
            key={it.path}
            role="button"
            tabIndex={0}
            className={`prep ${selected === it.path ? 'on' : ''} ${it.ready ? '' : 'blocked'}`}
            onClick={() => onSelect(it.path)}
            onKeyDown={(e) => e.key === 'Enter' && onSelect(it.path)}
          >
            <div className="prep-head">
              <span className="prep-name">{it.name}</span>
              <span className="badge">v{it.version}</span>
              {it.ready
                ? <span className="status status-good"><span>●</span> Ready</span>
                : <span className="status status-critical"><span>■</span> Not submittable</span>}
            </div>
            <div className="prep-meta mono">{short(it.submission_digest?.replace('sha256:', ''), 12)} · exported {it.exported}</div>
            <div className="prep-meta">{trainingLine(it.training)}</div>
            {it.warnings.map((w) => (
              <div key={w} className="prep-warn">▲ {w}</div>
            ))}
            {selected === it.path && it.warnings.some((w) => /export/i.test(w)) && (
              <div className="field" onClick={(e) => e.stopPropagation()}>
                <span className="hint">Re-export this folder's envelope from its recipe_v3.py / recipe_v3.json:</span>
                <CopyBox text={it.export_command} />
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

function Result({ result, kind }) {
  if (!result) return null
  const s = result.summary || {}
  if (kind === 'stage') {
    return (
      <div className={`banner ${result.ok ? 'banner-good' : 'banner-critical'}`}>
        {result.ok ? '● Staged on the door (nothing paid). Now run the free check.' : '■ Staging failed.'}
        {!result.ok && result.message && <div className="mono small">{result.message}</div>}
      </div>
    )
  }
  if (kind === 'preflight' && result.ok) {
    const fee = s.fee || {}
    return (
      <div className="banner banner-good">
        ● Preflight passed (nothing paid). Fee status <b>{fee.fee_status || '—'}</b>
        {fee.amount_tao != null && <> · {fee.amount_tao} τ</>}
        {s.rail?.rail && <> · rail <b>{s.rail.rail}</b> ({s.rail.reason})</>}
      </div>
    )
  }
  return (
    <div className={`banner ${result.ok ? 'banner-good' : 'banner-critical'}`}>
      {result.ok ? '● ' : '■ '}
      {result.ok ? 'Submitted.' : 'Failed.'}
      {s.state && <> State <b>{s.state}</b>.</>}
      {s.status && <> Exam <b>{s.status}</b>.</>}
      {s.total != null && <> Total <b>{typeof s.total === 'number' ? s.total.toFixed(3) : String(s.total)}</b>.</>}
      {s.gates && <> Gates: {[].concat(s.gates).join(', ')}.</>}
      {!result.ok && result.message && <div className="mono small">{result.message}</div>}
      {result.raw && (
        <details>
          <summary>Full reply</summary>
          <pre className="log">{JSON.stringify(result.raw, null, 2)}</pre>
        </details>
      )}
    </div>
  )
}

function SubmitCard({ challenge, door, prepared, selected, hotkeys, onFinished }) {
  const [hotkey, setHotkey] = useState('')
  const [rail, setRail] = useState('auto')
  const [error, setError] = useState(null)
  const [job, , reloadJob] = usePoll(api.submitJob, 2000)
  const item = prepared?.items?.find((x) => x.path === selected)
  const rows = hotkeys?.hotkeys || []
  const usable = rows.filter((h) => h.uid != null || h.signer)
  const hk = rows.find((h) => h.ss58 === hotkey)

  useEffect(() => {
    if (!hotkey && usable.length) {
      const best = usable.find((h) => h.signer && h.uid != null) || usable[0]
      setHotkey(best.ss58)
    }
  }, [usable, hotkey])

  const wasRunning = React.useRef(false)
  useEffect(() => {
    if (wasRunning.current && !job?.running) onFinished()
    wasRunning.current = !!job?.running
  }, [job?.running, onFinished])

  async function run(kind) {
    setError(null)
    if (kind === 'submit') {
      const warn = item?.warnings?.length ? `\n\nWarnings:\n- ${item.warnings.join('\n- ')}` : ''
      const ok = window.confirm(
        `Submit ${item.name} (v${item.version}) to the ${door?.name || ''} door with hotkey ${short(hotkey, 8)}?\n\n` +
          `This pays the door fee (${door?.fee_tao ?? 0.0125} τ or ${door?.fee_gamma ?? 2.25} Gamma) unless a retry credit applies.\n` +
          `Score to beat: ${door?.koth?.to_beat ?? '—'}.${warn}`,
      )
      if (!ok) return
    }
    try {
      await api.submitRun({ kind, challenge, folder: selected, hotkey, rail })
      reloadJob()
    } catch (e) {
      setError(e.message)
    }
  }

  const running = job?.running
  const blockers = []
  if (!item) blockers.push('Pick a prepared version.')
  else if (!item.ready) blockers.push('This version cannot be submitted (see its warnings).')
  if (!hk) blockers.push('Pick a hotkey.')
  else if (!hk.signer) blockers.push('Start carbon-miner-signer for this hotkey (command below).')
  if (door && !door.open) blockers.push('The door is not open.')
  if (!door) blockers.push('Waiting for the door.')
  const canPreflight = !blockers.length && !running
  const jobElsewhere = job?.meta?.challenge && job.meta.challenge !== challenge
  const canSubmit = canPreflight && hk?.uid != null

  return (
    <section className="card">
      <header className="card-head">
        <h2>Submit</h2>
        {running
          ? <span className="status status-warning"><span>▲</span> {jobElsewhere ? `${job.meta.name}: ` : ''}{job.kind === 'submit' ? 'Submitting… (build + grading can take up to 30 min)' : job.kind === 'stage' ? 'Staging…' : 'Checking…'}</span>
          : <span className="muted">to {door?.url || '…'}</span>}
      </header>
      <div className="form">
        <div className="field">
          <span>Version</span>
          <div className="selected-version">
            {item ? <><b>{item.name}</b> <span className="badge">v{item.version}</span> <span className="mono muted">{short(item.submission_digest?.replace('sha256:', ''), 12)}</span></> : <span className="muted">Pick one on the left</span>}
          </div>
        </div>
        <label>
          Hotkey
          <select value={hotkey} onChange={(e) => setHotkey(e.target.value)}>
            {!usable.length && <option value="">No registered hotkey and no running signer</option>}
            {usable.map((h) => (
              <option key={h.ss58} value={h.ss58}>
                {h.wallet ? `${h.wallet}/${h.name}` : short(h.ss58, 8)} · {h.uid != null ? `UID ${h.uid}` : 'not registered'} · {h.signer ? 'signer running' : 'no signer'}
              </option>
            ))}
          </select>
        </label>
        {hk && !hk.signer && hk.signer_command && (
          <div className="field">
            <span>Start the signer in your own terminal (it asks for the hotkey password there; the dashboard never sees it):</span>
            <CopyBox text={hk.signer_command} />
            <span className="hint">--max-daily-fee-tao 0.05 lets it pay up to 4 fees a day without asking. Leave it out to confirm each fee in that terminal.</span>
          </div>
        )}
        {hk && hk.uid == null && <div className="banner banner-warning">▲ This hotkey is not registered on SN116, so the door would refuse a submission. You can still run the free check.</div>}
        <label>
          Fee rail
          <select value={rail} onChange={(e) => setRail(e.target.value)}>
            <option value="auto">Auto: Gamma if the signer allows it, else TAO</option>
            <option value="tao">TAO burn ({door?.fee_tao ?? 0.0125} τ)</option>
            <option value="gamma">Gamma spend ({door?.fee_gamma ?? 2.25} Gamma)</option>
          </select>
        </label>
        {blockers.length > 0 && !running && <div className="hint">{blockers.join(' ')}</div>}
        {error && <div className="banner banner-critical">■ {error}</div>}
        <div className="btn-row">
          <button className="btn" disabled={!canPreflight} onClick={() => run('stage')} title="Uploads this kit's graph to the door. Needed once per kit before the first check or submission; no fee, no exam try.">Stage on the door (free)</button>
          <button className="btn" disabled={!canPreflight} onClick={() => run('preflight')}>Check door & fee (free)</button>
          <button className="btn btn-primary" disabled={!canSubmit} onClick={() => run('submit')}>Submit prepared version</button>
          {running && <button className="btn btn-danger" onClick={async () => { await api.submitCancel(); reloadJob() }}>Cancel</button>}
        </div>
      </div>
      {jobElsewhere && job?.log?.length > 0 && <div className="hint">The last job below was for {job.meta.name}.</div>}
      {!running && <Result result={job?.result} kind={job?.kind} />}
      {job?.log?.length > 0 && <pre className="log tall">{job.log.join('\n')}</pre>}
    </section>
  )
}

function History({ data }) {
  const items = data?.items || []
  return (
    <section className="card">
      <header className="card-head">
        <h2>Submission history</h2>
        <span className="muted">From this dashboard, all challenges</span>
      </header>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Finished</th><th>Challenge</th><th>Kit</th><th>Hotkey</th><th>State</th><th>Exam</th><th className="num">Total</th><th>Note</th></tr>
          </thead>
          <tbody>
            {items.map((r, i) => (
              <tr key={i}>
                <td>{r.finished}</td>
                <td>{r.name || 'Ribbed Bracket'}</td>
                <td>{r.folder?.split('/').slice(-1)[0]} <span className="badge">v{r.version}</span></td>
                <td className="mono">{short(r.hotkey, 8)}</td>
                <td>{r.ok ? <span className="status status-good"><span>●</span> {r.summary?.state || 'OK'}</span> : <span className="status status-critical"><span>■</span> {r.summary?.state || 'Failed'}</span>}</td>
                <td>{r.summary?.status || '—'}</td>
                <td className="num">{typeof r.summary?.total === 'number' ? r.summary.total.toFixed(3) : '—'}</td>
                <td className="muted small">{r.ok ? (r.summary?.gates ? [].concat(r.summary.gates).join(', ') : '') : r.message}</td>
              </tr>
            ))}
            {!items.length && <tr><td colSpan={8} className="muted empty-row">No submissions yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function Submission() {
  const { id, current } = useChallenge()
  // One fetcher per challenge: switching challenge restarts each poll from empty.
  const fetchers = React.useMemo(
    () => (id ? { door: () => api.door(id), epoch: () => api.epoch(id), prepared: () => api.prepared(id) } : {}),
    [id],
  )
  const [door, doorError] = usePoll(fetchers.door, 30000)
  const [epoch, epochError] = usePoll(fetchers.epoch, 12000)
  const [prepared, preparedError, reloadPrepared] = usePoll(fetchers.prepared, 30000)
  const [hotkeys, , reloadHotkeys] = usePoll(api.submitHotkeys, 10000)
  const [hist, , reloadHist] = usePoll(api.submitHistory, 60000)
  const [selected, setSelected] = useState(null)

  // A kit picked for one challenge must not stay picked for the next.
  useEffect(() => setSelected(null), [id])

  useEffect(() => {
    if (prepared && prepared.challenge !== id) return
    if (!selected && prepared?.items?.length) {
      // Default to the most recently exported clean kit: older kits are usually superseded.
      const newestFirst = [...prepared.items].sort((a, b) => String(b.exported || '').localeCompare(String(a.exported || '')))
      const ready = newestFirst.find((x) => x.ready && !x.warnings.length) || newestFirst.find((x) => x.ready) || newestFirst[0]
      setSelected(ready.path)
    }
  }, [prepared, selected, id])

  const onFinished = useCallback(() => {
    reloadHist()
    reloadHotkeys()
    reloadPrepared()
  }, [reloadHist, reloadHotkeys, reloadPrepared])

  return (
    <div className="page">
      <div className="page-head">
        <h1>Submission</h1>
        <p className="muted">
          Send a prepared <b>{current?.full_name || '…'}</b> envelope to its live SN116 validator door through your own carbon-miner-signer.
          Pick another challenge in the sidebar.
        </p>
      </div>
      <DoorTiles door={door} error={doorError} signers={hotkeys?.signers_running} />
      <EpochCard epoch={epoch} error={epochError} />
      <div className="grid2">
        <PreparedList data={prepared} error={preparedError} selected={selected} onSelect={setSelected} />
        <SubmitCard challenge={id} door={door} prepared={prepared} selected={selected} hotkeys={hotkeys} onFinished={onFinished} />
      </div>
      <History data={hist} />
    </div>
  )
}
