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
const pct = (v, d = 2) => (v == null ? '—' : `${v.toFixed(d)}%`)
const hhmm = (s) => (s ? `${s.slice(5, 10).replace('-', '/')} ${s.slice(11, 16)}` : '—')
const fmtUtc = (s) => (s ? `${s.replace('T', ' ').slice(0, 16)} UTC` : '—')

const STATUS = {
  on_schedule: { cls: 'status-good', icon: '✓', text: 'On the 19 Dec schedule' },
  changed: { cls: 'status-warning', icon: '⚠', text: 'Changed: new weights look live' },
  unknown: { cls: 'status-neutral', icon: '○', text: 'Not enough clean epochs to check' },
}

function payLabel(c) {
  if (c.factor == null) return <span className="muted">—</span>
  const p = Math.round(c.factor * 100)
  const h = c.hours != null ? (c.hours < 48 ? `${c.hours.toFixed(1)} h` : `${(c.hours / 24).toFixed(1)} d`) : ''
  return <span title={`Crown held about ${h}; pay halves every 24 h held`}>{p}% <span className="muted small">· {h}</span></span>
}

/* One sparkline per challenge, all on the same x (epochs) and y (0 → max slot) scale so rows compare. */
function Spark({ points, n, yMax, onHover }) {
  const W = 132, H = 30, P = 3
  const x = (i) => P + (i / Math.max(1, n - 1)) * (W - 2 * P)
  const y = (v) => H - P - (v / yMax) * (H - 2 * P)
  const segs = []
  let cur = []
  points.forEach((v, i) => {
    if (v == null) { if (cur.length) segs.push(cur); cur = [] } else cur.push([x(i), y(v)])
  })
  if (cur.length) segs.push(cur)
  const lastI = points.map((v, i) => (v == null ? -1 : i)).reduce((a, b) => Math.max(a, b), -1)
  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    const i = Math.round(((e.clientX - r.left) / r.width * W - P) / (W - 2 * P) * (n - 1))
    onHover(Math.max(0, Math.min(n - 1, i)), e.clientX, r.top)
  }
  return (
    <svg className="spark" width={W} height={H} viewBox={`0 0 ${W} ${H}`} onMouseMove={move} onMouseLeave={() => onHover(null)}>
      <line x1={P} x2={W - P} y1={H - P} y2={H - P} className="spark-base" />
      {segs.map((s, k) =>
        s.length === 1
          ? <circle key={k} cx={s[0][0]} cy={s[0][1]} r="1.6" className="spark-dot" />
          : <polyline key={k} points={s.map((p) => p.join(',')).join(' ')} className="spark-line" />
      )}
      {lastI >= 0 && <circle cx={x(lastI)} cy={y(points[lastI])} r="2.6" className="spark-end" />}
    </svg>
  )
}

export default function Shares({ focus }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [tip, setTip] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setData(await api.shares())
      setError(null)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [])
  useEffect(() => {
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [load])

  const epochs = data?.epochs || []
  const yMax = useMemo(() => {
    let m = 0
    epochs.forEach((e) => Object.values(e.slots).forEach((v) => { if (v > m) m = v }))
    return m ? m * 1.08 : 1
  }, [epochs])

  if (error && !data) return <div className="error">{error}</div>
  if (!data) return <div className="muted">Loading shares…</div>
  if (!data.ready) {
    return (
      <section className="card">
        <p>Reading the last ~3 days of epochs from the chain{data.recorder?.backfilling ? '…' : '.'} This takes about two minutes the first time.</p>
        {data.recorder?.last_error && <p className="error">{data.recorder.last_error}</p>}
        <button className="btn" onClick={load}>Check again</button>
      </section>
    )
  }

  const { check, latest, challenges, groups } = data
  const st = STATUS[check.status] || STATUS.unknown
  const rb = challenges.find((c) => c.challenge === focus)
  const price = latest.alpha_price_tao
  const perDayTao = (a) => (a != null && price ? `≈ ${(a * price).toFixed(2)} τ` : '')
  const name = (cid) => SHORT[cid] || data.names?.[cid] || cid

  return (
    <>
      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">Challenge weights</div>
          <div className="tile-value"><span className={`status ${st.cls}`}><span>{st.icon}</span>{st.text}</span></div>
          <div className="tile-note">
            {check.first_changed
              ? <>First epoch off the schedule: {fmtUtc(check.first_changed.utc)}</>
              : check.scale
                ? <>{check.ratios} single-crown kings fit the plan × {check.scale.toFixed(3)} within {check.spread_pct}%</>
                : 'Waiting for single-crown kings to compare'}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">{name(focus)} slot</div>
          <div className="tile-value">{pct(rb?.slot_pct ?? rb?.plan_onchain_pct)} <span className="muted small">of SN116 incentive</span></div>
          <div className="tile-note">
            {rb?.alpha_day_full != null ? <>Full pay ≈ {rb.alpha_day_full.toFixed(0)} α/day {perDayTao(rb.alpha_day_full)}</> : '—'}
            {rb?.slot_pct != null ? <> · measured {hhmm(rb.slot_utc)}</> : <> · from the plan</>}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">This epoch's incentive went to</div>
          <div className="tile-value">{pct(latest.kings_pct, 1)} <span className="muted small">kings</span></div>
          <div className="tile-note">{pct(latest.vault_pct, 1)} Carbon vaults (unpaid halvings, no-king slots) · {pct(latest.other_pct, 1)} other</div>
        </div>
        <div className="tile">
          <div className="tile-label">Epochs recorded</div>
          <div className="tile-value">{epochs.length}</div>
          <div className="tile-note">since {fmtUtc(epochs[0]?.utc)} · last {hhmm(latest.utc)} UTC{data.recorder?.last_error ? ' · ⚠ ' + data.recorder.last_error.slice(0, 60) : ''}</div>
        </div>
      </div>

      <section className="card">
        <header className="card-head">
          <div className="toolbar">
            <h2>Each challenge's slot</h2>
            <span className="muted small">share of all SN116 incentive at full pay · largest first</span>
          </div>
          <button className="btn" onClick={load} disabled={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
        </header>
        <div className="table-wrap table-full">
          <table>
            <thead>
              <tr>
                <th>Challenge</th>
                <th>King</th>
                <th title="Share of the slot the king is paid now: halves every 24 h held">Pay now</th>
                <th className="num" title="King UID's incentive ÷ pay now. Only when that UID holds this one crown">Measured slot</th>
                <th className="num" title={`The ${data.schedule.date} table (% of the miner pool) × the fitted on-chain scale ${check.scale_used?.toFixed(3) ?? ''}`}>19 Dec plan</th>
                <th className="num" title="Measured − plan, percentage points">Δ</th>
                <th title="Measured slot each epoch over the recorded days, same scale on every row; gaps are epochs that can't be measured cleanly">Trend</th>
                <th className="num" title="Slot × α emitted per epoch × 20 epochs a day, at the current alpha price">Full pay / day</th>
              </tr>
            </thead>
            <tbody>
              {challenges.map((c) => {
                const d = c.slot_pct != null && c.plan_onchain_pct != null ? c.slot_pct - c.plan_onchain_pct : null
                const pts = epochs.map((e) => e.slots[c.challenge] ?? null)
                return (
                  <tr key={c.challenge} className={c.challenge === focus ? 'row-mine' : ''}>
                    <td>
                      <b>{c.name}</b>
                      {!c.live && <span className="badge">retired</span>}
                      {c.plan_pct == null && c.live && <span className="badge">new since plan</span>}
                    </td>
                    <td className="nowrap">
                      {c.king
                        ? <span title={`${c.king}${c.owner?.coldkey ? `\nowner ${c.owner.coldkey}` : ''}`}>
                            UID {c.uid ?? '?'} <span className="mono muted">{c.owner?.name || short(c.owner?.coldkey || c.king, 6)}</span>
                          </span>
                        : <span className="muted">no king</span>}
                    </td>
                    <td className="nowrap">{payLabel(c)}</td>
                    <td className="num nowrap">
                      {c.slot_pct != null
                        ? <>{pct(c.slot_pct)}{!c.slot_now && <div className="muted small">at {hhmm(c.slot_utc)}</div>}</>
                        : c.shared_with.length
                          ? <span className="muted small" title={`UID ${c.uid} also holds ${c.shared_with.map(name).join(', ')}: the chain only shows their sum`}>shared UID · {pct(c.share_pct)}</span>
                          : <span className="muted">—</span>}
                    </td>
                    <td className="num nowrap">{pct(c.plan_onchain_pct)}<div className="muted small">{c.plan_pct != null ? `${c.plan_pct}% of pool` : ''}</div></td>
                    <td className="num">{d == null ? <span className="muted">—</span> : `${d >= 0 ? '+' : '−'}${Math.abs(d).toFixed(2)}`}</td>
                    <td>
                      <Spark points={pts} n={epochs.length} yMax={yMax}
                        onHover={(i, cx, top) => setTip(i == null ? null : { cx, top, text: `${hhmm(epochs[i].utc)} UTC · ${pts[i] == null ? 'not measurable' : pct(pts[i])}`, row: c.challenge })} />
                    </td>
                    <td className="num">
                      {c.alpha_day_full != null ? <>{c.alpha_day_full.toFixed(0)} α<div className="muted small">{perDayTao(c.alpha_day_full)}</div></> : '—'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="muted small footnote">
          Measured slot = the king UID's on-chain incentive ÷ its pay factor (full for 24 h after a crown, then half, a quarter…).
          It is exact only when that UID holds one crown and the epoch is clear of crown changes and halvings (validators lag those by up to ~2 h);
          otherwise the last clean value is shown with its time. Kings get about {check.scale_used ? (check.scale_used * 100).toFixed(1) : '78'}% of
          incentive at full pay across all slots, so the plan column is the 19 Dec pool % × that scale. When new weights go live, measured
          slots leave the plan column: the status tile flips and a Telegram alert goes out (rule “Challenge reward shares move”).
        </p>
      </section>

      {groups.length > 0 && (
        <section className="card">
          <header className="card-head">
            <h2>Kings holding several crowns</h2>
            <span className="muted small">the chain shows their total only; checked against what the plan predicts</span>
          </header>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>UID</th>
                  <th>Owner</th>
                  <th>Crowns</th>
                  <th className="num">Incentive now</th>
                  <th className="num" title="Measured − plan prediction (Σ plan × pay factor × scale), percentage points">vs plan</th>
                </tr>
              </thead>
              <tbody>
                {groups.map((g) => (
                  <tr key={g.uid}>
                    <td className="num">{g.uid}</td>
                    <td><span className="mono" title={g.owner?.coldkey}>{g.owner?.name || short(g.owner?.coldkey, 8)}</span></td>
                    <td>{g.challenges.map(name).join(' · ')}</td>
                    <td className="num">{pct(g.share_pct)}</td>
                    <td className="num">
                      {g.resid_pp == null
                        ? <span className="muted" title="A crown in this group changed or is near a halving, or is not in the plan">not checkable</span>
                        : Math.abs(g.resid_pp) <= 0.5
                          ? <span className="status status-good"><span>✓</span>{g.resid_pp >= 0 ? '+' : '−'}{Math.abs(g.resid_pp).toFixed(2)} pp</span>
                          : <span className="status status-warning"><span>⚠</span>{g.resid_pp >= 0 ? '+' : '−'}{Math.abs(g.resid_pp).toFixed(2)} pp</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {tip && <div className="spark-tip" style={{ left: tip.cx + 12, top: tip.top - 30 }}>{tip.text}</div>}
    </>
  )
}
