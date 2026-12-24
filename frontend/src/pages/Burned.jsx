import React, { useCallback, useEffect, useState } from 'react'
import { api, short } from '../api.js'

const tao = (v, d = 4) => (typeof v === 'number' ? `${v.toFixed(d)} τ` : '—')
const num = (v, d = 3) => (typeof v === 'number' ? v.toFixed(d) : '—')
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function when(utc, withTime = true) {
  if (!utc) return '—'
  const d = new Date(utc)
  const day = `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`
  return withTime ? `${day} ${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}` : day
}

const KIND = {
  exam_fee: { label: 'Exam fee', cls: 'status-good', mark: '●' },
  registration: { label: 'Registration', cls: 'status-neutral', mark: '◆' },
  no_burn: { label: 'Failed burn', cls: 'status-warning', mark: '▲' },
}

export default function Burned() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async (refresh = false) => {
    try {
      setData(await (refresh ? api.burnsRefresh() : api.burns()))
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, data?.scan?.running ? 5000 : 30000)
    return () => clearInterval(t)
  }, [load, data?.scan?.running])

  const refresh = async () => {
    setBusy(true)
    await load(true)
    setTimeout(() => load().finally(() => setBusy(false)), 4000)
  }

  const d = data
  const scan = d?.scan
  const usd = d && d.tao_usd ? d.total_tao * d.tao_usd : null
  const fees = d?.rows.filter((r) => r.kind === 'exam_fee') || []
  const each = fees.length && fees.every((r) => r.tao === fees[0].tao) ? fees[0].tao : null
  const low = (d?.by_hotkey || []).filter((h) => h.uid != null && h.burns_affordable != null && h.burns_affordable <= 2)

  return (
    <div className="page">
      <div className="page-head page-head-row">
        <div>
          <h1>Burned TAO</h1>
          <p className="muted">
            What this SN116 mining has burned: the exam fee of every paid submit and the registration of each hotkey.
            Read from the chain, transaction by transaction.
          </p>
        </div>
        <button className="btn" onClick={refresh} disabled={busy || scan?.running}>
          {scan?.running ? 'Reading the chain…' : 'Check the chain now'}
        </button>
      </div>

      {error && <div className="banner banner-critical">■ {error}</div>}
      {scan?.running && scan.progress && <div className="banner banner-good">● {scan.progress}…</div>}
      {scan?.pending > 0 && !scan.running && (
        <div className="banner banner-warning">
          ▲ {scan.pending} transaction(s) of my hotkeys are not read from the chain yet, so the total may be too low.
        </div>
      )}
      {(scan?.errors || []).map((e) => <div key={e} className="banner banner-warning">▲ {e}</div>)}
      {low.map((h) => (
        <div key={h.hotkey} className="banner banner-warning">
          ▲ {h.name || short(h.hotkey)} has {tao(h.free_tao)} free: enough for {h.burns_affordable} more fee burn{h.burns_affordable === 1 ? '' : 's'}
          {' '}({tao(h.next_cost_tao)} each with the network fee). The hotkey itself pays the burn.
        </div>
      ))}

      <div className="tiles">
        <div className="tile tile-hero">
          <div className="tile-label">Total burned</div>
          <div className="tile-value hero">{d ? tao(d.total_tao) : '—'}</div>
          <div className="tile-note">
            {usd != null ? `≈ $${usd.toFixed(2)} at $${d.tao_usd.toFixed(0)} per τ` : 'Exam fees + registrations'}
            {d?.first_utc ? ` · since ${when(d.first_utc, false)}` : ''}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Exam fees</div>
          <div className="tile-value">{d ? tao(d.exam_tao) : '—'}</div>
          <div className="tile-note">
            {d ? `${d.exam_burns} paid submit${d.exam_burns === 1 ? '' : 's'}` : ''}
            {each != null ? ` · ${tao(each)} each` : ''}
            {d?.unspent ? ` · ${d.unspent} paid, not used yet` : ''}
          </div>
        </div>
        <div className="tile">
          <div className="tile-label">Registration</div>
          <div className="tile-value">{d ? tao(d.registration_tao, 6) : '—'}</div>
          <div className="tile-note">{d ? `${d.registrations} hotkey${d.registrations === 1 ? '' : 's'} registered` : ''}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Network fees (paid, not burned)</div>
          <div className="tile-value">{d ? tao(d.network_fee_tao) : '—'}</div>
          <div className="tile-note">
            {d ? `Transaction fees of these ${d.rows.length} transactions` : ''}
            {d?.failed ? ` · ${d.failed} failed burn${d.failed === 1 ? '' : 's'}` : ''}
          </div>
        </div>
      </div>

      <div className="grid2">
        <section className="card">
          <header className="card-head"><h2>By challenge</h2></header>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Challenge</th>
                  <th className="num">Paid submits</th>
                  <th className="num">TAO burned</th>
                  <th className="num" title="The fee buys the subnet's Alpha and burns it">Alpha burned</th>
                  <th className="num">Last</th>
                </tr>
              </thead>
              <tbody>
                {(d?.by_challenge || []).map((c) => (
                  <tr key={c.id || 'none'}>
                    <td>
                      <b>{c.name}</b>
                      {c.unspent > 0 && <span className="badge badge-mine" title="A fee already burned that the next submit will use">{c.unspent} not used yet</span>}
                      {c.last_attempt_failed && (
                        <div className="owner-meta muted" title={c.last_attempt_failed.error}>▲ Last attempt failed: {c.last_attempt_failed.error}</div>
                      )}
                    </td>
                    <td className="num">{c.burns}</td>
                    <td className="num">{tao(c.tao)}</td>
                    <td className="num">{num(c.alpha)}</td>
                    <td className="num nowrap">{when(c.last_utc)}</td>
                  </tr>
                ))}
                {d && !d.by_challenge.length && <tr><td colSpan={5} className="muted empty-row">No exam fee burned yet.</td></tr>}
                {!d && <tr><td colSpan={5} className="muted empty-row">Loading…</td></tr>}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card">
          <header className="card-head"><h2>By hotkey</h2></header>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Hotkey</th>
                  <th className="num">Exam fees</th>
                  <th className="num">Registration</th>
                  <th className="num">Burned</th>
                  <th className="num" title="Free balance of the hotkey, which pays the fee burns">Free now</th>
                </tr>
              </thead>
              <tbody>
                {(d?.by_hotkey || []).map((h) => (
                  <tr key={h.hotkey}>
                    <td title={h.hotkey}>
                      <b>{h.name || short(h.hotkey)}</b>
                      <span className="badge">{h.uid != null ? `UID ${h.uid}` : 'not registered'}</span>
                      {h.pending > 0 && <div className="owner-meta muted">▲ {h.pending} transaction(s) not read yet</div>}
                    </td>
                    <td className="num">{tao(h.fee_tao)}</td>
                    <td className="num">{tao(h.registration_tao, 6)}</td>
                    <td className="num"><b>{tao(h.tao)}</b></td>
                    <td className="num" title={h.burns_affordable != null ? `Enough for ${h.burns_affordable} more fee burn(s)` : ''}>{tao(h.free_tao)}</td>
                  </tr>
                ))}
                {d && !d.by_hotkey.length && <tr><td colSpan={5} className="muted empty-row">No burn found for my hotkeys.</td></tr>}
                {!d && <tr><td colSpan={5} className="muted empty-row">Loading…</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <section className="card">
        <header className="card-head">
          <h2>Every burn</h2>
          <span className="muted">{scan?.checked_utc ? `Chain checked ${when(scan.checked_utc)} UTC` : 'Chain not checked yet'}</span>
        </header>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>When (UTC)</th>
                <th>What</th>
                <th>Challenge</th>
                <th>Hotkey</th>
                <th className="num">TAO burned</th>
                <th className="num" title="The fee buys the subnet's Alpha and burns it">Alpha burned</th>
                <th className="num" title="The transaction fee: paid, not burned">Network fee</th>
                <th title="Block and position in the block">Transaction</th>
              </tr>
            </thead>
            <tbody>
              {(d?.rows || []).map((r) => {
                const k = KIND[r.kind] || KIND.no_burn
                return (
                  <tr key={r.id}>
                    <td className="nowrap">{when(r.time_utc)}</td>
                    <td className="nowrap">
                      <span className={`status ${k.cls}`}><span aria-hidden>{k.mark}</span> {k.label}</span>
                      {r.unspent && <span className="badge badge-mine" title="Burned, and the next submit will use it">not used yet</span>}
                      {r.estimate && <span className="badge" title="The transfer was not found in the block; this is the registration price one block earlier">estimate</span>}
                    </td>
                    <td>{r.challenge_name || <span className="muted">—</span>}</td>
                    <td title={r.hotkey}>{r.name || short(r.hotkey)}</td>
                    <td className="num">{r.kind === 'no_burn' ? <span className="muted">nothing</span> : tao(r.tao, r.kind === 'registration' ? 6 : 4)}</td>
                    <td className="num">{num(r.alpha)}</td>
                    <td className="num">{tao(r.network_fee_tao, 6)}</td>
                    <td className="mono">{r.id.replace('reg-', '')}</td>
                  </tr>
                )
              })}
              {d && !d.rows.length && <tr><td colSpan={8} className="muted empty-row">{scan?.checked_utc ? 'Nothing burned yet.' : 'Reading the chain…'}</td></tr>}
              {!d && <tr><td colSpan={8} className="muted empty-row">Loading…</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="muted small">
          Found by following each of my hotkeys' transaction count on chain, so burns made from any machine are included.
          A registration is found for hotkeys registered on SN116 now; one that left the subnet before this page first saw it is not counted.
          {d?.other_transactions ? ` ${d.other_transactions} other transactions of my hotkeys (other subnets, no SN116 burn) are left out.` : ''}
        </p>
      </section>
    </div>
  )
}
