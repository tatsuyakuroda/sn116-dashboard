import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useChallenge } from '../challenge.jsx'

const fmt = (v) => (typeof v === 'number' ? v.toFixed(3) : '—')

function held(utc) {
  if (!utc) return '—'
  const h = (Date.now() - new Date(utc).getTime()) / 36e5
  return h < 48 ? `${h.toFixed(1)} h` : `${(h / 24).toFixed(1)} d`
}

function Door({ c }) {
  if (!c.door) return <span className="status status-neutral" title="Carbon's published_endpoints.json has no finney door for it: update the Carbon checkout"><span aria-hidden>○</span> No door published</span>
  if (c.door.open === true) return <span className="status status-good"><span aria-hidden>●</span> Open · v{c.door.version}</span>
  if (c.door.open === false) return <span className="status status-critical"><span aria-hidden>■</span> Closed · v{c.door.version}</span>
  return <span className="muted" title="The door is checked every round only for managed challenges">v{c.door.version}</span>
}

export default function Challenges() {
  const { list, managed, id, setCurrent, setData, loaded, error, roots } = useChallenge()
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState(null)
  const [burned, setBurned] = useState(null)

  useEffect(() => {
    const load = () => api.burns().then(setBurned).catch(() => {})
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [])

  const toggle = async (c) => {
    const ids = c.managed ? managed.filter((m) => m.id !== c.id).map((m) => m.id) : [...managed.map((m) => m.id), c.id]
    setBusy(true)
    setNote(null)
    try {
      setData(await api.setManaged(ids))
    } catch (e) {
      setNote(e.message)
    } finally {
      setBusy(false)
    }
  }

  const crowns = managed.filter((c) => c.king_mine).length
  const ranked = managed.filter((c) => c.my?.length).length
  const closest = managed
    .filter((c) => c.my?.length && typeof c.to_beat === 'number' && typeof c.my[0].score === 'number')
    .map((c) => ({ c, gap: c.to_beat - c.my[0].score }))
    .sort((a, b) => a.gap - b.gap)[0]

  return (
    <div className="page">
      <div className="page-head">
        <h1>Challenges</h1>
        <p className="muted">
          Every SN116 challenge with a door. Tick the ones you mine: their door, king and your rank are watched for alerts,
          and they appear in the sidebar, where you pick the one Submission and Leaderboard work on.
        </p>
      </div>

      {error && <div className="banner banner-critical">■ {error}</div>}
      {note && <div className="banner banner-critical">■ {note}</div>}

      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">Managed challenges</div>
          <div className="tile-value hero">{loaded ? `${managed.length} of ${list.length}` : '—'}</div>
          <div className="tile-note">{managed.map((c) => c.name).join(' · ') || '—'}</div>
        </div>
        <div className="tile">
          <div className="tile-label">👑 Crowns I hold</div>
          <div className="tile-value">{loaded ? crowns : '—'}</div>
          <div className="tile-note">{crowns ? managed.filter((c) => c.king_mine).map((c) => c.name).join(' · ') : 'None right now'}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Boards I'm ranked on</div>
          <div className="tile-value">{loaded ? `${ranked} of ${managed.length}` : '—'}</div>
          <div className="tile-note">Managed challenges with one of my hotkeys on the ladder</div>
        </div>
        <div className="tile">
          <div className="tile-label">TAO burned</div>
          <div className="tile-value">{burned ? `${burned.total_tao.toFixed(4)} τ` : '—'}</div>
          <div className="tile-note">
            {burned
              ? <>{burned.exam_burns} exam fee{burned.exam_burns === 1 ? '' : 's'} + {burned.registrations} registration{burned.registrations === 1 ? '' : 's'} · <a className="link" href="#/burned"><u>details</u></a></>
              : 'Exam fees and registrations'}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Closest to a crown</div>
          <div className="tile-value">{closest ? closest.c.name : '—'}</div>
          <div className="tile-note">
            {closest ? <>Best {fmt(closest.c.my[0].score)}, to beat {fmt(closest.c.to_beat)}: {closest.gap > 0 ? `${fmt(closest.gap)} short` : 'above the bar'}</> : 'No ranked hotkey yet'}
          </div>
        </div>
      </div>

      <section className="card">
        <header className="card-head">
          <h2>All challenges</h2>
          <span className="muted">Kits are exported envelopes found under {roots?.join(', ') || '…'}</span>
        </header>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th title="Watch this challenge and show it in the sidebar">Manage</th>
                <th>Challenge</th>
                <th>Door</th>
                <th className="num">King</th>
                <th className="num">To beat</th>
                <th className="num" title="How long the current king has held the crown; its pay halves every 24 h">Held</th>
                <th>My best</th>
                <th className="num" title="Hotkeys on the ladder">Ranked</th>
                <th className="num" title="Exported envelopes on this machine built for this challenge">Kits</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {list.map((c) => {
                const mine = c.my?.[0]
                return (
                  <tr key={c.id} className={c.id === id ? 'row-mine' : ''}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Manage ${c.full_name}`}
                        checked={c.managed}
                        disabled={busy || !c.door || (c.managed && managed.length === 1)}
                        title={c.managed && managed.length === 1 ? 'Keep at least one challenge' : ''}
                        onChange={() => toggle(c)}
                      />
                    </td>
                    <td>
                      <b>{c.full_name}</b> <span className="badge">{c.version ? `v${c.version}` : 'no board yet'}</span>
                      {c.king_mine && <span className="badge badge-king">my crown</span>}
                      <div className="owner-meta muted" style={{ maxWidth: 250 }} title={c.about || c.id}>{c.about || c.id}</div>
                    </td>
                    <td className="nowrap"><Door c={c} /></td>
                    <td className="num" title={c.king ? `King ${c.king}` : ''}>
                      {fmt(c.king_total)}
                    </td>
                    <td className="num">{fmt(c.to_beat)}</td>
                    <td className="num">{held(c.crowned_utc)}</td>
                    <td className="nowrap">
                      {mine
                        ? <span title={mine.name}>#{mine.rank} · <span className="num-inline">{fmt(mine.score)}</span></span>
                        : <span className="muted">—</span>}
                    </td>
                    <td className="num">{c.live ? c.ranked : '—'}</td>
                    <td className="num">{c.kits ?? '—'}</td>
                    <td className="nowrap">
                      {c.managed && (
                        <>
                          <a className="link" href="#/submission" onClick={() => setCurrent(c.id)}>Submit</a>
                          {' · '}
                          <a className="link" href="#/leaderboard" onClick={() => setCurrent(c.id)}>Ladder</a>
                        </>
                      )}
                    </td>
                  </tr>
                )
              })}
              {!list.length && <tr><td colSpan={10} className="muted empty-row">{loaded ? 'No challenge found.' : 'Loading…'}</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="muted small">
          A challenge can be managed once Carbon's checkout lists a finney door for it (git pull in Carbon/ after a new challenge or version opens).
          Kits for a new challenge are found when their folder is under one of the scanned folders (PREPARED_ROOTS).
        </p>
      </section>
    </div>
  )
}
