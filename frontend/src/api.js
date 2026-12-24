async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(body.detail ? (typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)) : res.statusText)
  return body
}

const q = (challenge) => (challenge ? `?challenge=${encodeURIComponent(challenge)}` : '')

export const api = {
  challenges: () => request('/api/challenges'),
  setManaged: (ids) => request('/api/challenges/managed', { method: 'POST', body: JSON.stringify({ ids }) }),
  subnet: () => request('/api/subnet'),
  wallets: () => request('/api/wallets'),
  manualStatus: () => request('/api/register/manual'),
  registerManual: (data) => request('/api/register/manual', { method: 'POST', body: JSON.stringify(data) }),
  autoStatus: () => request('/api/register/auto'),
  autoStart: (data) => request('/api/register/auto/start', { method: 'POST', body: JSON.stringify(data) }),
  autoStop: () => request('/api/register/auto/stop', { method: 'POST' }),
  leaderboard: (c) => request(`/api/leaderboard${q(c)}`),
  dominance: (c) => request(`/api/dominance${q(c)}`),
  shares: () => request('/api/shares'),
  burns: () => request('/api/burns'),
  burnsRefresh: () => request('/api/burns/refresh', { method: 'POST' }),
  alerts: () => request('/api/alerts'),
  alertSettings: (data) => request('/api/alerts/settings', { method: 'POST', body: JSON.stringify(data) }),
  alertTest: () => request('/api/alerts/test', { method: 'POST' }),
  alertCheck: () => request('/api/alerts/check', { method: 'POST' }),
  door: (c) => request(`/api/submission/door${q(c)}`),
  epoch: (c) => request(`/api/submission/epoch${q(c)}`),
  prepared: (c) => request(`/api/submission/prepared${q(c)}`),
  submitHotkeys: () => request('/api/submission/hotkeys'),
  submitJob: () => request('/api/submission/job'),
  submitRun: (data) => request('/api/submission/run', { method: 'POST', body: JSON.stringify(data) }),
  submitCancel: () => request('/api/submission/cancel', { method: 'POST' }),
  submitHistory: () => request('/api/submission/history'),
}

export const short = (addr, n = 6) => (addr ? `${addr.slice(0, n)}…${addr.slice(-4)}` : '—')
export const tao = (v, digits = 6) => (v == null ? '—' : `${Number(v).toFixed(digits)} τ`)
