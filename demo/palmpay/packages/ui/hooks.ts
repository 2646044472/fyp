import { useEffect, useState } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../api-client'

export type ConnectionState = 'connecting' | 'connected' | 'reconnecting' | 'offline'

export function useEvents(role: 'wallet' | 'merchant', enabled: boolean): ConnectionState {
  const queryClient = useQueryClient()
  const [connection, setConnection] = useState<ConnectionState>(() => navigator.onLine ? 'connecting' : 'offline')

  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket | undefined
    let timer: number | undefined
    let stopped = false
    const refresh = () => { void queryClient.invalidateQueries({ queryKey: [role] }) }
    function connect() {
      window.clearTimeout(timer)
      if (stopped || !navigator.onLine) {
        setConnection('offline')
        return
      }
      setConnection(previous => previous === 'connecting' ? 'connecting' : 'reconnecting')
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const current = new WebSocket(protocol + '//' + location.host + '/ws/events?role=' + role)
      socket = current
      current.onopen = () => {
        if (stopped || socket !== current) return
        window.clearTimeout(timer)
        setConnection('connected'); refresh()
      }
      current.onmessage = () => { if (!stopped && socket === current) refresh() }
      current.onclose = () => {
        if (stopped || socket !== current) return
        socket = undefined
        setConnection(navigator.onLine ? 'reconnecting' : 'offline')
        if (navigator.onLine) timer = window.setTimeout(connect, 1600)
      }
    }
    const online = () => { const previous = socket; socket = undefined; previous?.close(); connect(); refresh() }
    const offline = () => { window.clearTimeout(timer); setConnection('offline'); const previous = socket; socket = undefined; previous?.close() }
    connect()
    window.addEventListener('online', online)
    window.addEventListener('offline', offline)
    return () => {
      stopped = true
      window.clearTimeout(timer)
      socket?.close()
      window.removeEventListener('online', online)
      window.removeEventListener('offline', offline)
    }
  }, [enabled, queryClient, role])
  return connection
}


const sessionKeys = { wallet: 'account', merchant: 'session' } as const

export function clearSession(client: QueryClient, role: 'wallet' | 'merchant') {
  void client.cancelQueries({ queryKey: [role] })
  client.setQueryData([role, sessionKeys[role]], null)
  client.removeQueries({ predicate: query => query.queryKey[0] === role && query.queryKey[1] !== sessionKeys[role] })
  if (role === 'merchant') {
    void client.cancelQueries({ queryKey: ['counter-enrollment'] })
    client.removeQueries({ queryKey: ['counter-enrollment'] })
    sessionStorage.removeItem('palm.counterEnrollment')
  }
}

export function useSession<T>(role: 'wallet' | 'merchant', path: string) {
  const client = useQueryClient()
  const session = useQuery<T | null>({
    queryKey: [role, sessionKeys[role]],
    queryFn: async () => {
      try { return await api<T>(path) }
      catch (error) {
        if (error instanceof ApiError && error.status === 401) return null
        throw error
      }
    },
  })
  useEffect(() => client.getQueryCache().subscribe(event => {
    if (event.type !== 'updated' || event.action.type !== 'error') return
    const key = event.query.queryKey[0]
    const owned = key === role || role === 'merchant' && key === 'counter-enrollment'
    if (owned && event.query.state.error instanceof ApiError && event.query.state.error.status === 401) clearSession(client, role)
  }), [client, role])
  useEffect(() => {
    if (session.data === null) clearSession(client, role)
  }, [client, role, session.data])
  return session
}
