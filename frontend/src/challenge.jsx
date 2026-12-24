import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'

// The challenge the Submission and Leaderboard pages work on. It is picked in the sidebar, remembered in this
// browser, and can be set by a link: #/submission?c=<challenge id> (alerts use that).
const KEY = 'sn116.challenge'
const Ctx = createContext({ list: [], managed: [], id: null, current: null, setCurrent: () => {}, reload: () => {} })

const fromHash = () => new URLSearchParams(window.location.hash.split('?')[1] || '').get('c')

export function ChallengeProvider({ children }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [picked, setPicked] = useState(() => fromHash() || localStorage.getItem(KEY))

  const reload = useCallback(async () => {
    try {
      setData(await api.challenges())
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => {
    reload()
    const t = setInterval(reload, 60000)
    const onHash = () => {
      const c = fromHash()
      if (c) setPicked(c)
    }
    window.addEventListener('hashchange', onHash)
    return () => {
      clearInterval(t)
      window.removeEventListener('hashchange', onHash)
    }
  }, [reload])

  const setCurrent = useCallback((id) => {
    localStorage.setItem(KEY, id)
    setPicked(id)
    // Drop a ?c= left in the address by a link, so it doesn't override the pick on the next navigation.
    const [path, query] = window.location.hash.split('?')
    if (query) window.history.replaceState(null, '', path || '#/')
  }, [])

  const value = useMemo(() => {
    const list = data?.challenges || []
    const managed = list.filter((c) => c.managed)
    // Until the list has loaded, `id` is null and pages wait: they never show another challenge's data.
    const current = list.find((c) => c.id === picked && (c.managed || c.door)) || managed[0] || null
    return { list, managed, current, id: current?.id || null, setCurrent, reload, setData, error, loaded: !!data, roots: data?.prepared_roots }
  }, [data, picked, setCurrent, reload, error])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useChallenge = () => useContext(Ctx)
