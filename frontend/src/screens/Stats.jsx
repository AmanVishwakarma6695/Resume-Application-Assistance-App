import React, { useState, useEffect, useCallback } from 'react'
import api from '../api'
import { useSettled } from '../hooks'
import { Card, HeaderRow, Helper, Label, Link, Mono, PageTitle, Pill } from '../ui'
import '../theme.css'

const STAGES = [
  ['applied', 'Applied', 'var(--stage-applied)'],
  ['interview', 'Interview', 'var(--stage-interview)'],
  ['offer', 'Offer', 'var(--stage-offer)'],
  ['rejected', 'Rejected', 'var(--stage-rejected)'],
]

const fmtWhen = (iso) => {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  } catch {
    return iso
  }
}

export default function Stats() {
  const [stats, setStats] = useState(null)
  const [runs, setRuns] = useState([])
  const [loadErr, setLoadErr] = useState(null)
  const [reload, setReload] = useState(0)

  const load = useCallback(() => Promise.all([
    api.get('/stats').then(({ data }) => setStats(data)),
    api.get('/monitor/history', { params: { limit: 10, job_type: 'scrape_all' } })
      .then(({ data }) => setRuns(Array.isArray(data) ? data : []))
      .catch(() => setRuns([])),
  ]).then(() => setLoadErr(null)).catch((e) => {
    setLoadErr(e?.response?.data?.detail || e.message || 'Failed to load stats')
  }), [])

  const { ready } = useSettled([load], reload)
  useEffect(() => {
    const onFocus = () => setReload((n) => n + 1)
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [])

  const statuses = stats?.application_statuses || {}

  return (
    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      <HeaderRow as="header" pad="22px 30px 16px 24px" line="none" align="flex-end" style={{ gap: 18 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          <PageTitle>Stats</PageTitle>
          <Helper>Pipeline totals for discovered jobs and tracked applications.</Helper>
        </div>
        <div style={{ marginLeft: 'auto' }}>
          <Pill size="sm" onClick={() => setReload((n) => n + 1)}>Refresh</Pill>
        </div>
      </HeaderRow>

      <div className="v2-scroll" style={{ flex: 1, overflow: 'auto', padding: '4px 30px 36px 24px' }}>
        {!ready && !stats ? (
          <Helper>Loading…</Helper>
        ) : loadErr ? (
          <Card style={{ padding: 18, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <span style={{ color: 'var(--bad)', fontSize: 13 }}>Couldn’t load stats</span>
            <Helper>{loadErr}</Helper>
            <Link onClick={() => setReload((n) => n + 1)}>Try again</Link>
          </Card>
        ) : (
          <div style={{ maxWidth: 820, display: 'flex', flexDirection: 'column', gap: 18 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12 }}>
              {[
                ['Total jobs', stats?.total_jobs ?? 0],
                ['New jobs', stats?.new_jobs ?? 0],
                ['Saved jobs', stats?.saved_jobs ?? 0],
                ['Applications', stats?.total_applications ?? 0],
              ].map(([label, val]) => (
                <Card key={label} style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <Label>{label}</Label>
                  <Mono style={{ fontSize: 24, fontWeight: 500, color: 'var(--text)' }}>{Number(val).toLocaleString()}</Mono>
                </Card>
              ))}
            </div>

            <Card style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
              <Label>Application stages</Label>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 10 }}>
                {STAGES.map(([key, label, dot]) => (
                  <div key={key} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 10px', borderRadius: 'var(--radius-cell)', background: 'var(--bg)' }}>
                    <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                      <span style={{ width: 7, height: 7, borderRadius: 'var(--radius-control)', background: dot }} />
                      {label}
                    </span>
                    <Mono style={{ fontSize: 13, color: 'var(--text-2)' }}>{statuses[key] || 0}</Mono>
                  </div>
                ))}
              </div>
            </Card>

            <Card id="runs" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Label>Recent scrape runs</Label>
              {runs.length === 0 ? (
                <Helper>No scrape runs recorded yet.</Helper>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {runs.map((r) => (
                    <div key={r.id || r.run_id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: '7px 0', borderBottom: '1px solid var(--line)', fontSize: 12.5 }}>
                      <span style={{ color: 'var(--text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {r.result_summary || r.status || 'Scrape run'}
                      </span>
                      <Mono style={{ fontSize: 11.5, color: r.status === 'failed' ? 'var(--bad)' : 'var(--muted)', flex: '0 0 auto' }}>
                        {r.status} · {fmtWhen(r.finished_at || r.started_at)}
                      </Mono>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        )}
      </div>
    </div>
  )
}
