import { useEffect, useState } from 'react'

interface Props {
  dueAt?: string | null
  fallbackText?: string
}

function formatCountdown(targetMs: number, nowMs: number): { label: string; level: 'overdue' | 'soon' | 'upcoming' | 'later' } {
  const diff = targetMs - nowMs
  const abs = Math.abs(diff)
  const mins = Math.floor(abs / 60000)
  const hrs = Math.floor(mins / 60)
  const days = Math.floor(hrs / 24)

  if (diff < 0) {
    if (days >= 1) return { label: `Overdue ${days}d ${hrs % 24}h`, level: 'overdue' }
    if (hrs >= 1) return { label: `Overdue ${hrs}h ${mins % 60}m`, level: 'overdue' }
    return { label: `Overdue ${Math.max(1, mins)}m`, level: 'overdue' }
  }

  if (hrs < 6) {
    const secs = Math.floor((abs % 60000) / 1000)
    if (hrs >= 1) return { label: `${hrs}h ${mins % 60}m left`, level: 'soon' }
    return { label: `${mins}m ${secs}s left`, level: 'soon' }
  }
  if (hrs < 24) {
    return { label: `${hrs}h ${mins % 60}m left`, level: 'soon' }
  }
  if (days < 3) {
    return { label: `${days}d ${hrs % 24}h left`, level: 'upcoming' }
  }
  return { label: `${days} days left`, level: 'later' }
}

export function CountdownBadge({ dueAt, fallbackText }: Props) {
  const [now, setNow] = useState(() => Date.now())
  const targetMs = dueAt ? Date.parse(dueAt) : NaN
  const valid = !Number.isNaN(targetMs)

  useEffect(() => {
    if (!valid) return
    const msLeft = targetMs - Date.now()
    const step = Math.abs(msLeft) < 6 * 3600 * 1000 ? 1000 : 30000
    const timer = window.setInterval(() => setNow(Date.now()), step)
    return () => window.clearInterval(timer)
  }, [valid, targetMs])

  if (!valid) {
    return fallbackText ? <span className="countdown-pill upcoming">{fallbackText}</span> : null
  }

  const { label, level } = formatCountdown(targetMs, now)
  return (
    <span className={`countdown-pill ${level}`} title={new Date(targetMs).toLocaleString()}>
      <i className="cd-dot" />
      <span>{label}</span>
    </span>
  )
}
