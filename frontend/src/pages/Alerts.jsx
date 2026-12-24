import React, { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'

const RULE_ICON = {
  new_version: '🆕',
  door: '🚪',
  king_change: '👑',
  bar_raised: '📈',
  my_rank: '🎯',
  challenges: '➕',
  submission: '📬',
  test: '🔔',
  watcher: '◉',
}
const RULE_SHORT = {
  new_version: 'New version',
  door: 'Door',
  king_change: 'King change',
  bar_raised: 'Bar raised',
  my_rank: 'My rank',
  challenges: 'Challenges',
  submission: 'Submission',
  test: 'Test',
  watcher: 'Watcher',
}
const INTERVALS = [30, 60, 120, 300, 600]

export const SEEN_KEY = 'sn116.alerts.seen'

function TelegramStatus({ tg }) {
  if (!tg) return <span className="muted">—</span>
  if (!tg.configured) return <span className="status status-critical"><span aria-hidden>■</span> Not set up</span>
  if (tg.last_error && (!tg.last_ok || tg.last_error > tg.last_ok))
    return <span className="status status-warning"><span aria-hidden>▲</span> Last send failed</span>
  return <span className="status status-good"><span aria-hidden>●</span> Connected</span>
}

function SendStatus({ s }) {
  if (s === 'sent') return <span className="status status-good"><span aria-hidden>●</span> Sent</span>
  if (s === 'off') return <span className="status status-neutral"><span aria-hidden>○</span> Dashboard only</span>
  if (s === 'not configured') return <span className="status status-neutral"><span aria-hidden>○</span> Not set up</span>
  return <span className="status status-critical" title={s}><span aria-hidden>■</span> Failed</span>
}

export default function Alerts() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null)
  const [note, setNote] = useState(null)
  const [filter, setFilter] = useState('all')

  const load = useCallback(async () => {
    try {
      const d = await api.alerts()
      setData(d)
      setError(null)
      if (d.events?.[0]) localStorage.setItem(SEEN_KEY, d.events[0].ts)
      window.dispatchEvent(new Event('alerts-seen'))
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [load])

  const act = async (name, fn, ok) => {
    setBusy(name)
    setNote(null)
    try {
      setData(await fn())
      if (ok) setNote({ kind: 'good', text: ok })
    } catch (e) {
      setNote({ kind: 'critical', text: e.message })
    } finally {
      setBusy(null)
    }
  }

  const tg = data?.telegram
  const w = data?.watcher
  const st = w?.state
  const watched = Object.entries(st?.managed || {})
  const events = data?.events || []
  const dayAgo = Date.now() - 864e5
  const recent = events.filter((e) => new Date(e.ts.replace(' UTC', 'Z').replace(' ', 'T')).getTime() > dayAgo)
  const shown = filter === 'all' ? events : events.filter((e) => e.rule === filter)
  const rulesSeen = [...new Set(events.map((e) => e.rule))]

  return (
    <div className="page">
      <div className="page-head">
        <h1>Alerts</h1>
        <p className="muted">
          Watches the Carbon feed, the door of every managed challenge and the chain (read-only) and alerts here and on Telegram · same bot as SN67
        </p>
      </div>

      {error && <div className="banner banner-critical">■ {error}</div>}

      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">Telegram</div>
          <div className="tile-value"><TelegramStatus tg={tg} /></div>
          <div className="tile-note">
            {tg?.configured
              ? tg.last_error && (!tg.last_ok || tg.last_error > tg.last_ok)
                ? tg.last_error
                : tg.last_ok ? `Last sent ${tg.last_ok}` : 'Nothing sent yet'
              : 'Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to dashboard/.env'}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Watcher</div>
          <div className="tile-value">
            {w?.running
              ? <span className="status status-good"><span aria-hidden>●</span> Running</span>
              : <span className="status status-critical"><span aria-hidden>■</span> Stopped</span>}
          </div>
          <div className="tile-note">
            {w?.last_error ? `▲ ${w.last_error}` : `Every ${w?.interval_s ?? '—'} s · last check ${w?.last_check?.slice(11, 19) ?? '—'}`}
            {w?.next_check_in_s != null ? ` · next in ${w.next_check_in_s} s` : ''}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Watching</div>
          <div className="tile-value">{st ? `${watched.length} challenge${watched.length === 1 ? '' : 's'}` : '—'}</div>
          {watched.map(([cid, c]) => (
            <div key={cid} className="tile-note">
              <b>{c.name || cid}</b> {c.version ? `v${c.version}` : ''} · to beat {c.to_beat ?? '—'} · door {c.door?.open ? 'open' : 'closed'}
              {Object.values(c.my || {}).length ? ` · me #${Math.min(...Object.values(c.my).map((m) => m.rank ?? 999))}` : ''}
              {c.board_error ? ' · ▲ board not read' : ''}
            </div>
          ))}
          <div className="tile-note">
            {st ? <>{Object.keys(st.challenges || {}).length} challenges on SN116 · <a className="link" href="#/challenges">choose which to watch</a></> : '—'}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Alerts, last 24 h</div>
          <div className="tile-value">{data ? recent.filter((e) => e.rule !== 'watcher').length : '—'}</div>
          <div className="tile-note">{events[0] ? `Latest ${events[0].ts}` : 'None yet'}</div>
        </div>
      </div>

      <section className="card">
        <header className="card-head">
          <h2>What gets sent to Telegram</h2>
          <div className="toolbar">
            <label className="inline-label">
              Check every
              <select
                value={w?.interval_s ?? 60}
                onChange={(e) => act('interval', () => api.alertSettings({ interval_s: Number(e.target.value) }))}
              >
                {INTERVALS.map((s) => <option key={s} value={s}>{s < 60 ? `${s} s` : `${s / 60} min`}</option>)}
              </select>
            </label>
            <button className="btn" disabled={!!busy} onClick={() => act('check', api.alertCheck, 'Checked.')}>
              {busy === 'check' ? 'Checking…' : 'Check now'}
            </button>
            <button className="btn btn-primary" disabled={!!busy || !tg?.configured} onClick={() => act('test', api.alertTest, 'Test message sent. Check Telegram.')}>
              {busy === 'test' ? 'Sending…' : 'Send test message'}
            </button>
          </div>
        </header>
        {note && <div className={`banner banner-${note.kind}`}>{note.kind === 'good' ? '●' : '■'} {note.text}</div>}
        <div className="rules">
          {(data?.rules || []).map((r) => (
            <label key={r.id} className="rule">
              <input
                type="checkbox"
                checked={r.telegram}
                disabled={!!busy}
                onChange={(e) => act('rule', () => api.alertSettings({ telegram: { [r.id]: e.target.checked } }))}
              />
              <span className="rule-icon" aria-hidden>{RULE_ICON[r.id]}</span>
              <span>{r.label}</span>
            </label>
          ))}
        </div>
        <p className="muted small">Every alert is listed below whether or not it goes to Telegram. Unticked ones stay on the dashboard only.</p>
      </section>

      <section className="card">
        <header className="card-head">
          <h2>Alert history</h2>
          <div className="chips">
            {['all', ...rulesSeen].map((r) => (
              <button key={r} className={`chip ${filter === r ? 'on' : ''}`} onClick={() => setFilter(r)}>
                {r === 'all' ? `All (${events.length})` : `${RULE_ICON[r] || ''} ${RULE_SHORT[r] || r}`}
              </button>
            ))}
          </div>
        </header>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Type</th>
                <th>Alert</th>
                <th>Telegram</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((e, i) => (
                <tr key={`${e.ts}-${i}`}>
                  <td className="mono nowrap">{e.ts.replace(' UTC', '')}</td>
                  <td className="nowrap">{RULE_ICON[e.rule]} {RULE_SHORT[e.rule] || e.rule}</td>
                  <td>
                    <div className="alert-title">{e.title}</div>
                    {e.text && <div className="alert-text muted">{e.text}</div>}
                  </td>
                  <td className="nowrap"><SendStatus s={e.telegram} /></td>
                </tr>
              ))}
              {!shown.length && <tr><td colSpan={4} className="muted empty-row">{data ? 'No alerts yet.' : 'Loading…'}</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
