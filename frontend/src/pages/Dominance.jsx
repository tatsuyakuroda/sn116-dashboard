import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { api, short } from '../api.js'

const SHORT = {
  'f08-ribbed-bracket': 'Ribbed',
  'ai-coldplate-nextstate-twin': 'AI Cold-Plate',
  'sic-power-inverter-electrothermal-busbar': 'SiC Inverter',
  'electric-motor-magnetics': 'Motor',
  'cowos-pinfin-jet-coldplate': 'CoWoS',
  'package-warpage-tim-mechanics': 'Warpage',
  'strainwave-flexspline-mechanics': 'Strain-Wave',
  'qdd-3d-endwinding-and-ac-slot-eddy': 'QDD End-Wind',
  'qdd-active-notch-thermal-simplex-policy': 'QDD Notch',
  'two-phase-microchannel-boiling-coldplate': 'Two-Phase',
  'rack-cdu-manifold-uqd-maldistribution': 'Rack CDU',
  'cross-roller-bearing-tilt-contact': 'Cross-Roller',
}
SHORT['cycloidal-gear-tooth-elastohydrodynamic-contact'] = 'Cycloidal'
const shortName = (b) => SHORT[b.challenge] || b.name.split(' ')[0]

const KIND = {
  takeover: { cls: 'status-warning', icon: '▲', text: 'Takeover' },
  self: { cls: 'status-neutral', icon: '↻', text: 'Self re-crown' },
  same_owner: { cls: 'status-neutral', icon: '↻', text: 'Same owner, other hotkey' },
}

function since(utc) {
  if (!utc) return '—'
  const h = (Date.now() - new Date(utc).getTime()) / 3.6e6
  return h < 48 ? `${h.toFixed(1)} h` : `${(h / 24).toFixed(1)} d`
}

const fmtUtc = (s) => (s ? `${s.replace('T', ' ').slice(0, 16)} UTC` : '—')

function Who({ ck, owners, onPick }) {
  if (!ck) return <span className="muted">—</span>
  const o = owners[ck]
  return (
    <button className="link" title={`${ck}\nShow this owner's ranks`} onClick={() => onPick?.(ck)}>
      {o?.name ? <b>{o.name}</b> : <span className="mono">{short(ck, 8)}</span>}
      {o?.mine && <span className="badge badge-mine">you</span>}
    </button>
  )
}

function rankClass(r) {
  if (r == null) return 'rk-none'
  if (r === 1) return 'rk-1'
  if (r <= 3) return 'rk-3'
  if (r <= 10) return 'rk-10'
  return ''
}

function kingStreak(board) {
  const h = board?.history || []
  if (!h.length || !board.king_coldkey) return null
  let i = h.length - 1
  while (i >= 0 && h[i].coldkey === board.king_coldkey) i--
  const run = h.slice(i + 1)
  const start = run[0]
  return {
    start,
    atLeast: i < 0 && start.kind !== 'takeover', // whole visible history is theirs
    recrowns: run.filter((r) => r.kind !== 'takeover').length,
    gains: run.map((r) => r.gain).filter((g) => g != null),
  }
}

export default function Dominance({ focus: focusId }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [mode, setMode] = useState('summary')
  const [scope, setScope] = useState('top')
  const [query, setQuery] = useState('')
  const [picked, setPicked] = useState(null)
  const [historyBoard, setHistoryBoard] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setData(await api.dominance(focusId))
      setError(null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [focusId])

  useEffect(() => {
    load()
    const t = setInterval(load, 120000)
    return () => clearInterval(t)
  }, [load])

  const boards = data?.boards || []
  const owners = useMemo(
    () => [...(data?.owners || [])].sort((a, b) => (a.vault ? 1 : 0) - (b.vault ? 1 : 0)),
    [data],
  )
  const byCk = useMemo(() => Object.fromEntries(owners.map((o) => [o.coldkey, o])), [owners])
  const focus = boards.find((b) => b.challenge === data?.focus)
  const hb = boards.find((b) => b.challenge === (historyBoard || data?.focus)) || boards[0]
  const s = data?.summary
  const streak = kingStreak(focus)
  const maxInc = Math.max(...owners.map((o) => o.incentive_pct), 0.001)

  const q = query.trim().toLowerCase()
  const shown = owners.filter((o) => {
    if (picked) return o.coldkey === picked
    if (q && !(o.coldkey.toLowerCase().includes(q) || (o.name || '').toLowerCase().includes(q))) return false
    if (scope === 'top') {
      const best = Math.min(...Object.values(o.ranks), 999)
      return o.crowns.length || best <= 3 || o.incentive_pct > 0 || o.mine || (o.ranks[data.focus] ?? 999) <= 10
    }
    return true
  })
  const pick = (ck) => setPicked((p) => (p === ck ? null : ck))

  return (
    <>
      {error && <div className="banner banner-critical">■ {error}</div>}

      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">Top 3 owners hold</div>
          <div className="tile-value hero">{s ? `${s.top3_crowns} of ${s.boards}` : '—'}</div>
          <div className="tile-note">crowns · {s?.top3_share_of_miners_pct ?? '—'}% of miner incentive (vault excluded)</div>
        </div>
        <div className="tile">
          <div className="tile-label">Coldkeys earning incentive</div>
          <div className="tile-value">{s ? `${s.earning_coldkeys} of ${s.coldkeys_on_subnet}` : '—'}</div>
          <div className="tile-note">Carbon vaults take another {s?.vault_share_pct ?? '—'}%</div>
        </div>
        <div className="tile">
          <div className="tile-label">👑 {data?.focus_name || ''} king</div>
          <div className="tile-value">{focus ? <Who ck={focus.king_coldkey} owners={byCk} onPick={pick} /> : '—'}</div>
          <div className="tile-note">
            {streak
              ? `Held ${streak.atLeast ? 'at least ' : ''}since ${fmtUtc(streak.start.utc)} · ${streak.recrowns} self re-crown${streak.recrowns === 1 ? '' : 's'}`
              : '—'}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Most UIDs, one coldkey</div>
          <div className="tile-value">{s?.biggest_uid_holder ? `${s.biggest_uid_holder[1]} UIDs` : '—'}</div>
          <div className="tile-note">
            <span className="mono">{short(s?.biggest_uid_holder?.[0], 6)}</span> earns{' '}
            {s?.biggest_uid_holder ? `${(s.biggest_uid_holder[2] * 100).toFixed(2)}%` : '—'} · only crowns pay
          </div>
        </div>
      </div>

      <section className="card">
        <header className="card-head">
          <div className="toolbar">
            <h2>Owners across all challenges</h2>
            <div className="segmented">
              <button className={mode === 'summary' ? 'on' : ''} onClick={() => setMode('summary')}>Summary</button>
              <button className={mode === 'matrix' ? 'on' : ''} onClick={() => setMode('matrix')}>Rank on each board</button>
            </div>
            {picked && (
              <button className="chip on" onClick={() => setPicked(null)} title="Show all owners">
                Owner: {byCk[picked]?.name || short(picked, 6)} ✕
              </button>
            )}
          </div>
          <div className="toolbar">
            <input className="search" placeholder="Search coldkey or name…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <div className="segmented">
              <button className={scope === 'top' ? 'on' : ''} onClick={() => setScope('top')} title={`Crown holders, any top-3, anyone earning, and ${data?.focus_name || 'the selected challenge'} top 10`}>Contenders</button>
              <button className={scope === 'all' ? 'on' : ''} onClick={() => setScope('all')}>All ranked</button>
            </div>
            <button className="btn" onClick={load} disabled={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
          </div>
        </header>

        {mode === 'summary' ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Owner (coldkey)</th>
                  <th>Crowns</th>
                  <th className="num" title="Boards where this owner is #1–#3">Top-3</th>
                  <th className="num" title="Boards this owner is ranked on">Boards</th>
                  <th className="num" title={`Best ${data?.focus_name || ''} rank`}>{focus ? shortName(focus) : 'Rank'}</th>
                  <th className="score-col">Share of miner incentive (now)</th>
                  <th className="num" title="Last epoch's emission × epochs per day, at the current alpha price">≈ per day</th>
                  <th className="num">UIDs</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((o) => (
                  <tr key={o.coldkey} className={o.mine ? 'row-mine' : ''}>
                    <td>
                      <Who ck={o.coldkey} owners={byCk} onPick={pick} />
                      {o.vault && <span className="badge">vault</span>}
                    </td>
                    <td className="crowns">
                      {o.crowns.length
                        ? o.crowns.map((c) => <span key={c} className="badge badge-king">{SHORT[c] || c}</span>)
                        : <span className="muted">—</span>}
                    </td>
                    <td className="num">{o.top3 || '—'}</td>
                    <td className="num">{Object.keys(o.ranks).length || '—'}</td>
                    <td className="num">{o.ranks[data.focus] ? (o.ranks[data.focus] === 1 ? '👑' : `#${o.ranks[data.focus]}`) : '—'}</td>
                    <td className="score-col">
                      <div className="bar-cell">
                        <div className="bar-track">
                          {o.incentive_pct > 0 && <div className="bar" style={{ width: `${(o.incentive_pct / maxInc) * 100}%` }} />}
                        </div>
                        <span className="num bar-value">{o.incentive_pct ? `${o.incentive_pct.toFixed(2)}%` : '0'}</span>
                      </div>
                    </td>
                    <td className="num" title={o.alpha_per_day ? `${o.alpha_per_day.toFixed(1)} α/day` : ''}>
                      {o.tao_per_day ? `${o.tao_per_day.toFixed(2)} τ` : '—'}
                    </td>
                    <td className="num" title={o.uids.join(', ')}>{o.uids.length || '—'}</td>
                  </tr>
                ))}
                {!shown.length && <tr><td colSpan={8} className="muted empty-row">{data ? 'No matching owners.' : 'Loading…'}</td></tr>}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="matrix">
              <thead>
                <tr>
                  <th>Owner</th>
                  {boards.map((b) => (
                    <th key={b.challenge} className={`num ${b.challenge === data.focus ? 'focus-col' : ''}`} title={`${b.name} ${b.version}`}>
                      {shortName(b)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.map((o) => (
                  <tr key={o.coldkey} className={o.mine ? 'row-mine' : ''}>
                    <td><Who ck={o.coldkey} owners={byCk} onPick={pick} /></td>
                    {boards.map((b) => {
                      const r = o.ranks[b.challenge]
                      return (
                        <td key={b.challenge} className={`num rk ${rankClass(r)} ${b.challenge === data.focus ? 'focus-col' : ''}`} title={r ? `${b.name}: #${r}` : `${b.name}: not ranked`}>
                          {r == null ? '·' : r === 1 ? '👑' : r}
                        </td>
                      )
                    })}
                  </tr>
                ))}
                {!shown.length && <tr><td colSpan={boards.length + 1} className="muted empty-row">{data ? 'No matching owners.' : 'Loading…'}</td></tr>}
              </tbody>
            </table>
            <div className="legend muted small">
              <span><i className="sw rk-1" /> King</span>
              <span><i className="sw rk-3" /> #2–3</span>
              <span><i className="sw rk-10" /> #4–10</span>
              <span>· not ranked</span>
            </div>
          </div>
        )}
      </section>

      <div className="stack">
        <section className="card">
          <header className="card-head"><h2>Boards</h2><span className="muted small">click a row for its crown history</span></header>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Challenge</th>
                  <th>King owner</th>
                  <th className="num">King</th>
                  <th className="num" title="Lead of #1 over #2">#1–#2</th>
                  <th className="num" title="Ranked hotkeys / owners">Ranked</th>
                  <th className="num" title="Time since the current crown (or re-crown)">Crown age</th>
                </tr>
              </thead>
              <tbody>
                {boards.map((b) => (
                  <tr key={b.challenge} className={`clickable ${hb?.challenge === b.challenge ? 'row-on' : ''}`} onClick={() => setHistoryBoard(b.challenge)}>
                    <td>{b.name} <span className="muted">{b.version}</span></td>
                    <td><Who ck={b.king_coldkey} owners={byCk} onPick={pick} /></td>
                    <td className="num">{b.king_total?.toFixed(3) ?? '—'}</td>
                    <td className="num">{b.gap_1_2 != null ? b.gap_1_2.toFixed(3) : '—'}</td>
                    <td className="num">{b.entries} / {b.owner_count}</td>
                    <td className="num">{since(b.crowned_utc)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card">
          <header className="card-head">
            <h2>Crown history · {hb ? `${hb.name} ${hb.version}` : '—'}</h2>
            {hb?.to_beat != null && <span className="muted small">to beat: <b className="num">{hb.to_beat}</b> (margin {hb.margin})</span>}
          </header>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When (≈ UTC)</th>
                  <th>Event</th>
                  <th>Owner</th>
                  <th className="num">Total</th>
                  <th className="num">Gain</th>
                </tr>
              </thead>
              <tbody>
                {(hb?.history || []).slice().reverse().map((h) => {
                  const k = KIND[h.kind] || KIND.takeover
                  return (
                    <tr key={`${h.epoch}-${h.hotkey}`}>
                      <td className="mono">{fmtUtc(h.utc)}</td>
                      <td><span className={`status ${k.cls}`}><span aria-hidden>{k.icon}</span> {k.text}</span></td>
                      <td>
                        {h.kind === 'takeover' && <><Who ck={h.from_coldkey} owners={byCk} onPick={pick} /> <span className="muted">→</span> </>}
                        <Who ck={h.coldkey} owners={byCk} onPick={pick} />
                      </td>
                      <td className="num">{h.total?.toFixed(3)}</td>
                      <td className="num">{h.gain != null ? `+${h.gain.toFixed(3)}` : '—'}</td>
                    </tr>
                  )
                })}
                {!hb?.history?.length && <tr><td colSpan={5} className="muted empty-row">{data ? 'No crown changes in the feed.' : 'Loading…'}</td></tr>}
              </tbody>
            </table>
          </div>
          <p className="muted small">{data?.history_note} Times are estimated from epochs (72 min each).</p>
        </section>
      </div>
    </>
  )
}
