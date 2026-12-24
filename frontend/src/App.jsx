import React, { useEffect, useState } from 'react'
import Challenges from './pages/Challenges.jsx'
import Registration from './pages/Registration.jsx'
import Leaderboard from './pages/Leaderboard.jsx'
import Submission from './pages/Submission.jsx'
import Burned from './pages/Burned.jsx'
import Alerts, { SEEN_KEY } from './pages/Alerts.jsx'
import { api } from './api.js'
import { ChallengeProvider, useChallenge } from './challenge.jsx'

const PAGES = [
  { id: 'challenges', label: 'Challenges', icon: '▦', component: Challenges },
  { id: 'registration', label: 'Registration', icon: '⊕', component: Registration },
  { id: 'submission', label: 'Submission', icon: '↑', component: Submission },
  { id: 'leaderboard', label: 'Leaderboard', icon: '≡', component: Leaderboard },
  { id: 'burned', label: 'Burned TAO', icon: '⊖', component: Burned },
  { id: 'alerts', label: 'Alerts', icon: '◉', component: Alerts },
]

const pageFromHash = () => {
  const id = window.location.hash.replace('#/', '').split('?')[0].split('/')[0]
  return PAGES.find((p) => p.id === id) ? id : PAGES[0].id
}

const fmt = (v) => (typeof v === 'number' ? v.toFixed(3) : '—')

// The managed challenges; the one picked here is what Submission and Leaderboard show.
function ChallengeSwitcher() {
  const { managed, id, setCurrent, loaded, error } = useChallenge()
  return (
    <div className="switcher">
      <div className="switcher-head">
        <span>Challenge</span>
        <a href="#/challenges" title="Choose which challenges to manage">Manage</a>
      </div>
      {managed.map((c) => {
        const mine = c.my?.[0]
        return (
          <button key={c.id} className={`switch-item ${c.id === id ? 'on' : ''}`} onClick={() => setCurrent(c.id)} title={`${c.full_name} ${c.version || ''}`}>
            <span className="switch-name">
              {c.name} <span className="muted">{c.version ? `v${c.version}` : ''}</span>
              {c.king_mine && <span aria-label="you hold the crown"> 👑</span>}
            </span>
            <span className="switch-meta">
              to beat <span className="num-inline">{fmt(c.to_beat)}</span>
              {mine ? <> · me #{mine.rank} <span className="num-inline">{fmt(mine.score)}</span></> : ' · not ranked'}
            </span>
          </button>
        )
      })}
      {loaded && !managed.length && <div className="switcher-empty">No managed challenge yet.</div>}
      {!loaded && <div className="switcher-empty">{error ? `▲ ${error}` : 'Loading…'}</div>}
    </div>
  )
}

export default function App() {
  return (
    <ChallengeProvider>
      <Shell />
    </ChallengeProvider>
  )
}

function Shell() {
  const [page, setPage] = useState(pageFromHash)

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  // Unread alerts badge: alerts newer than the last one seen on the Alerts page.
  const [unread, setUnread] = useState(0)
  useEffect(() => {
    const count = async () => {
      try {
        const { events } = await api.alerts()
        const seen = localStorage.getItem(SEEN_KEY) || ''
        setUnread(events.filter((e) => e.rule !== 'watcher' && e.ts > seen).length)
      } catch {
        /* the badge is optional */
      }
    }
    count()
    const t = setInterval(count, 60000)
    const onSeen = () => setUnread(0)
    window.addEventListener('alerts-seen', onSeen)
    return () => {
      clearInterval(t)
      window.removeEventListener('alerts-seen', onSeen)
    }
  }, [])

  const Current = PAGES.find((p) => p.id === page).component

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">116</div>
          <div>
            <div className="brand-title">Carbon miner</div>
            <div className="brand-sub">SN116 · Carbon</div>
          </div>
        </div>
        <ChallengeSwitcher />
        <nav>
          {PAGES.map((p) => (
            <a key={p.id} href={`#/${p.id}`} className={`nav-item ${page === p.id ? 'active' : ''}`}>
              <span className="nav-icon">{p.icon}</span>
              {p.label}
              {p.id === 'alerts' && unread > 0 && page !== 'alerts' && <span className="nav-badge">{unread}</span>}
            </a>
          ))}
        </nav>
        <div className="sidebar-foot">finney · netuid 116</div>
      </aside>
      <main className="content">
        <Current />
      </main>
    </div>
  )
}
