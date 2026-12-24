import React, { useCallback, useEffect, useState } from 'react'
import { api, short } from '../api.js'
import { useChallenge } from '../challenge.jsx'
import Dominance from './Dominance.jsx'
import Shares from './Shares.jsx'

const STATE_LABEL = {
  IMPROVED: { kind: 'good', icon: '▲', text: 'Improved' },
  NO_IMPROVEMENT: { kind: 'neutral', icon: '○', text: 'No improvement' },
}

function ago(seconds) {
  if (seconds == null) return '—'
  if (seconds < 90) return `${seconds}s ago`
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`
  return `${(seconds / 3600).toFixed(1)} h ago`
}

function Copy({ text }) {
  const [done, setDone] = useState(false)
  return (
    <button
      className="copy"
      title="Copy address"
      onClick={() => {
        navigator.clipboard?.writeText(text)
        setDone(true)
        setTimeout(() => setDone(false), 1200)
      }}
    >
      {done ? '✓' : '⧉'}
    </button>
  )
}

function OwnerLink({ coldkey, name, onClick }) {
  if (!coldkey) return <span className="muted">—</span>
  return (
    <span className="owner">
      <button className="link" onClick={() => onClick(coldkey)} title={`${coldkey}\nShow this owner's hotkeys`}>
        {name ? <><b>{name}</b> <span className="mono muted">{short(coldkey, 5)}</span></> : <span className="mono">{short(coldkey, 8)}</span>}
      </button>
      <Copy text={coldkey} />
    </span>
  )
}

function OwnerTable({ owners, maxScore, onPick, loaded }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th className="num">Best rank</th>
            <th>Owner (coldkey)</th>
            <th>Ranked hotkeys</th>
            <th className="num" title="UIDs this coldkey holds on SN116 right now, ranked or not">UIDs on SN116</th>
            <th className="score-col">Best total score</th>
          </tr>
        </thead>
        <tbody>
          {owners.map((o) => (
            <tr key={o.coldkey || 'unknown'} className={o.mine ? 'row-mine' : ''}>
              <td className="num rank">{o.holds_king ? '👑' : o.best_rank}</td>
              <td>
                <OwnerLink coldkey={o.coldkey} name={o.name} onClick={onPick} />
                {o.holds_king && <span className="badge badge-king">King</span>}
                {o.mine && <span className="badge badge-mine">you · {o.mine}</span>}
                {o.identity?.url && <div className="owner-meta muted">{o.identity.url}</div>}
              </td>
              <td>
                <span className="num">{o.ranked_hotkeys}</span>
                <span className="muted ranks"> · {o.hotkeys.map((h) => `#${h.rank}`).join(', ')}</span>
              </td>
              <td className="num">{o.uids_on_subnet}</td>
              <td className="score-col">
                <div className="bar-cell" title={`Best rank ${o.best_rank} · score ${o.best_score.toFixed(3)}`}>
                  <div className="bar-track">
                    <div className="bar" style={{ width: `${(o.best_score / maxScore) * 100}%` }} />
                  </div>
                  <span className="num bar-value">{o.best_score.toFixed(3)}</span>
                </div>
              </td>
            </tr>
          ))}
          {!owners.length && (
            <tr><td colSpan={5} className="muted empty-row">{loaded ? 'No matching owners.' : 'Loading…'}</td></tr>
          )}
        </tbody>
      </table>
    </div>
  )
}

function ChallengeBoard({ id }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [mineOnly, setMineOnly] = useState(false)
  const [view, setView] = useState('hotkey')
  const [ownerFilter, setOwnerFilter] = useState(null)

  // The reply is kept only if it is still for the challenge on screen.
  const wanted = React.useRef(id)
  wanted.current = id
  const load = useCallback(async () => {
    if (!id) return
    setLoading(true)
    try {
      const d = await api.leaderboard(id)
      if (wanted.current !== id) return
      setData(d)
      setError(null)
    } catch (e) {
      if (wanted.current === id) setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    setData(null)
    setError(null)
    setOwnerFilter(null)
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [load])

  const entries = data?.entries || []
  const maxScore = Math.max(...entries.map((e) => e.score || 0), 0.001)
  const q = query.trim().toLowerCase()
  const owners = data?.owners || []
  const ownerByCk = Object.fromEntries(owners.map((o) => [o.coldkey, o]))
  const matches = (...fields) => !q || fields.some((f) => f != null && String(f).toLowerCase().includes(q))
  const shown = entries.filter(
    (e) =>
      (!mineOnly || e.mine || ownerByCk[e.coldkey]?.mine) &&
      (!ownerFilter || e.coldkey === ownerFilter) &&
      matches(e.hotkey, e.uid, e.mine, e.coldkey, e.owner_name),
  )
  const shownOwners = owners.filter(
    (o) => (!mineOnly || o.mine) && matches(o.coldkey, o.name, ...o.hotkeys.map((h) => h.hotkey)),
  )
  const myBest = entries.find((e) => e.mine || ownerByCk[e.coldkey]?.mine)
  const kingOwner = entries.find((e) => e.is_king)
  const multi = owners.filter((o) => o.ranked_hotkeys > 1).length
  const showOwner = (ck) => {
    setOwnerFilter(ck)
    setView('hotkey')
  }

  return (
    <>
      <p className="muted sub-head">
        {data ? `${data.name} v${data.version}` : ''} · {data?.section || 'best total per hotkey'} · source: Carbon public dashboard feed
      </p>

      {error && <div className="banner banner-critical">■ {error}</div>}

      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">👑 King</div>
          <div className="tile-value hero">{data?.king?.score?.toFixed(3) ?? '—'}</div>
          <div className="tile-note mono" title={data?.king?.hotkey}>
            {short(data?.king?.hotkey, 8)} {data?.king?.mine && <span className="badge badge-mine">mine · {data.king.mine}</span>}
          </div>
          {kingOwner?.coldkey && (
            <div className="tile-note">
              Owner <OwnerLink coldkey={kingOwner.coldkey} name={kingOwner.owner_name} onClick={showOwner} />
            </div>
          )}
        </div>
        <div className="tile">
          <div className="tile-label">Lead over runner-up</div>
          <div className="tile-value">{data?.king?.margin != null ? `${data.king.margin >= 0 ? '+' : '−'}${Math.abs(data.king.margin).toFixed(3)}` : '—'}</div>
          <div className="tile-note mono">{short(data?.king?.runner_up, 8)}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Ranked hotkeys / owners</div>
          <div className="tile-value">{entries.length ? `${entries.length} / ${owners.length || '—'}` : '—'}</div>
          <div className="tile-note">
            {multi ? `${multi} owner${multi > 1 ? 's' : ''} rank more than one hotkey` : 'One hotkey per owner'}
            {data?.subnet_owner_count ? ` · ${data.subnet_owner_count} coldkeys hold SN116's UIDs` : ''}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">My best rank</div>
          <div className="tile-value">{myBest ? `#${myBest.rank}` : '—'}</div>
          <div className="tile-note">{myBest ? `${myBest.mine} · ${myBest.score?.toFixed(3)}` : 'None of your hotkeys is ranked'}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Feed updated</div>
          <div className="tile-value">{ago(data?.age_seconds)}</div>
          <div className="tile-note">{data?.generated_at?.replace('T', ' ').replace('Z', ' UTC')}</div>
        </div>
      </div>

      <section className="card">
        <header className="card-head">
          <div className="toolbar">
            <h2>Ladder</h2>
            <div className="segmented">
              <button className={view === 'hotkey' ? 'on' : ''} onClick={() => setView('hotkey')}>By hotkey</button>
              <button className={view === 'owner' ? 'on' : ''} onClick={() => setView('owner')}>By owner</button>
            </div>
            {ownerFilter && view === 'hotkey' && (
              <button className="chip on" onClick={() => setOwnerFilter(null)} title="Clear owner filter">
                Owner: {ownerByCk[ownerFilter]?.name || short(ownerFilter, 6)} ✕
              </button>
            )}
          </div>
          <div className="toolbar">
            <input className="search" placeholder="Search hotkey, coldkey, owner, UID…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <label className="toggle">
              <input type="checkbox" checked={mineOnly} onChange={(e) => setMineOnly(e.target.checked)} /> Mine only
            </label>
            <button className="btn" onClick={load} disabled={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
          </div>
        </header>
        {view === 'hotkey' ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th className="num">Rank</th>
                <th>Hotkey</th>
                <th className="num">UID</th>
                <th>Owner (coldkey)</th>
                <th className="score-col">Total score (higher is better)</th>
                <th>Last result</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((e) => {
                const st = STATE_LABEL[e.state] || { kind: 'neutral', icon: '○', text: e.state || '—' }
                return (
                  <tr key={e.hotkey} className={e.mine ? 'row-mine' : ''}>
                    <td className="num rank">{e.is_king ? '👑' : e.rank}</td>
                    <td>
                      <span className="mono" title={e.hotkey}>{short(e.hotkey, 10)}</span>
                      <Copy text={e.hotkey} />
                      {e.is_king && <span className="badge badge-king">King</span>}
                      {e.mine && <span className="badge badge-mine">mine · {e.mine}</span>}
                    </td>
                    <td className="num">{e.uid ?? '—'}</td>
                    <td>
                      <OwnerLink coldkey={e.coldkey} name={e.owner_name} onClick={showOwner} />
                      {ownerByCk[e.coldkey]?.ranked_hotkeys > 1 && (
                        <span className="badge" title="Hotkeys this coldkey has on the ladder">×{ownerByCk[e.coldkey].ranked_hotkeys}</span>
                      )}
                      {ownerByCk[e.coldkey]?.mine && <span className="badge badge-mine">you</span>}
                    </td>
                    <td className="score-col">
                      <div className="bar-cell" title={`Rank ${e.rank} · score ${e.score?.toFixed(3)}`}>
                        <div className="bar-track">
                          <div className="bar" style={{ width: `${((e.score || 0) / maxScore) * 100}%` }} />
                        </div>
                        <span className="num bar-value">{e.score?.toFixed(3) ?? '—'}</span>
                      </div>
                    </td>
                    <td><span className={`status status-${st.kind}`}><span aria-hidden>{st.icon}</span> {st.text}</span></td>
                  </tr>
                )
              })}
              {!shown.length && (
                <tr><td colSpan={6} className="muted empty-row">{data ? 'No matching hotkeys.' : 'Loading…'}</td></tr>
              )}
            </tbody>
          </table>
        </div>
        ) : (
          <OwnerTable owners={shownOwners} maxScore={maxScore} onPick={showOwner} loaded={!!data} />
        )}
        {data?.owner_error && <div className="banner banner-warning">▲ {data.owner_error}</div>}
      </section>
    </>
  )
}

const TABS = [
  { id: 'ribbed', label: 'Ladder', hash: '#/leaderboard' },
  { id: 'dominance', label: 'Dominance', hash: '#/leaderboard/dominance' },
  { id: 'shares', label: 'Challenge shares', hash: '#/leaderboard/shares' },
]
const tabFromHash = () => {
  const h = window.location.hash
  return h.startsWith('#/leaderboard/dominance') ? 'dominance' : h.startsWith('#/leaderboard/shares') ? 'shares' : 'ribbed'
}

export default function Leaderboard() {
  const { id, current } = useChallenge()
  const [tab, setTab] = useState(tabFromHash)
  useEffect(() => {
    const onHash = () => setTab(tabFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  return (
    <div className="page">
      <div className="page-head page-head-row">
        <div>
          <h1>Leaderboard</h1>
          {tab === 'dominance' && (
            <p className="muted">Who holds the crowns and the incentive across all SN116 challenges · Carbon public feed + chain</p>
          )}
          {tab === 'shares' && (
            <p className="muted">How much each challenge pays, measured every epoch from on-chain incentive · watches for the new weights</p>
          )}
        </div>
        <div className="segmented">
          {TABS.map((t) => (
            <a key={t.id} href={t.hash} className={tab === t.id ? 'on' : ''}>{t.id === 'ribbed' ? current?.name || t.label : t.label}</a>
          ))}
        </div>
      </div>
      {tab === 'dominance' ? <Dominance focus={id} /> : tab === 'shares' ? <Shares focus={id} /> : <ChallengeBoard id={id} />}
    </div>
  )
}
