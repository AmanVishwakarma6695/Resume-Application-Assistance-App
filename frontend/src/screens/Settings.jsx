import React, { useCallback, useEffect, useMemo, useState } from 'react'
import api from '../api'
import { useTheme } from '../theme'
import { useToasts, ToastStack } from '../Toast'
import { useSettled } from '../hooks'
import {
  Button, Card, HeaderRow, Heading, Helper, Input, Label,
  PageTitle, Pill, Rule, Segmented, Select, Switch, Textarea,
} from '../ui'
import '../theme.css'

const REDACTED = '••••••'

const NAV_GROUPS = [
  { id: 'appearance', label: 'Appearance & feed' },
  { id: 'models', label: 'AI & scoring' },
  { id: 'tailoring', label: 'Resumes & letters' },
  { id: 'scheduler', label: 'Scheduler & scraper' },
  { id: 'exclude', label: 'Filters & dedup' },
  { id: 'integrations', label: 'Integrations & updates' },
]

const PROVIDERS = [
  ['gemini', 'Google Gemini'],
  ['openai', 'OpenAI'],
  ['claude_api', 'Anthropic Claude'],
  ['openrouter', 'OpenRouter'],
  ['opencode_go', 'OpenCode Go'],
]

const DEPTHS = [
  { value: 'light', label: 'Light' },
  { value: 'full', label: 'Full' },
]

const SAVE_ACTIONS = [
  ['off', 'Do nothing'],
  ['light', 'Auto-score (light)'],
  ['full', 'Auto-score (full)'],
]

const TAILOR_SCORE = [
  ['off', 'Off'],
  ['light', 'Quick light score'],
  ['full', 'Full report score'],
]

const VOICES = [
  ['professional', 'Professional & direct'],
  ['warm', 'Warm & personable'],
  ['formal', 'Formal & traditional'],
  ['confident', 'Confident & bold'],
  ['storytelling', 'Storytelling'],
]

const DEDUP_ACTIONS = [
  ['ignored', 'Store as ignored'],
  ['new', 'Keep as new'],
]

const UPDATE_MODES = [
  ['off', 'Off'],
  ['release', 'GitHub releases'],
  ['commit', 'Main commits'],
]

const toCsv = (val) => (Array.isArray(val) ? val.join(', ') : (val || ''))
const fromCsv = (str) => String(str || '').split(/[,\n]+/).map((s) => s.trim()).filter(Boolean)

function FieldRow({ label, hint, children, actions }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <Label>{label}</Label>
        {actions && <span style={{ marginLeft: 'auto' }}>{actions}</span>}
      </div>
      {children}
      {hint && <Helper size="xs">{hint}</Helper>}
    </div>
  )
}

function SectionCard({ id, title, subtitle, children }) {
  return (
    <Card id={id} style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
        <Heading size={17} strong>{title}</Heading>
        {subtitle && <Helper>{subtitle}</Helper>}
      </div>
      <Rule tone="soft" />
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {children}
      </div>
    </Card>
  )
}

export default function Settings() {
  const look = useTheme()
  const { toasts, push: pushToast, dismiss: dismissToast } = useToasts()
  const [values, setValues] = useState({})
  const [defaults, setDefaults] = useState({})
  const [dirty, setDirty] = useState({})
  const [resumes, setResumes] = useState([])
  const [saving, setSaving] = useState(false)
  const [testingApify, setTestingApify] = useState(false)
  const [activeGroup, setActiveGroup] = useState('appearance')

  const loadAll = useCallback(async () => {
    const [{ data: cfg }, { data: defs }, { data: res }] = await Promise.all([
      api.get('/settings'),
      api.get('/settings/defaults'),
      api.get('/resumes', { params: { is_base: true } }),
    ])
    setValues(cfg || {})
    setDefaults(defs || {})
    setResumes(res || [])
    setDirty({})
  }, [])

  const { ready, error } = useSettled([loadAll])

  useEffect(() => {
    if (error) pushToast({ kind: 'error', msg: 'Could not load settings' })
  }, [error, pushToast])

  const setKey = (key, val) => {
    setValues((prev) => ({ ...prev, [key]: val }))
    setDirty((prev) => ({ ...prev, [key]: val }))
  }

  const resetDefault = (key) => {
    if (!(key in defaults)) return
    setKey(key, defaults[key])
  }

  const save = async () => {
    const keys = Object.keys(dirty)
    if (!keys.length) return
    setSaving(true)
    try {
      const payload = {}
      keys.forEach((k) => {
        if (dirty[k] !== REDACTED) payload[k] = dirty[k]
      })
      const { data } = await api.patch('/settings', payload)
      const warnings = data?.warnings || []
      setDirty({})
      if (warnings.length) {
        pushToast({ kind: 'warn', msg: `Settings saved with warnings: ${warnings.join('; ')}` })
      } else {
        pushToast({ kind: 'success', msg: 'Settings saved' })
      }
      await loadAll()
    } catch (e) {
      pushToast({ kind: 'error', msg: e?.response?.data?.detail || 'Could not save settings' })
    } finally {
      setSaving(false)
    }
  }

  const testApify = async () => {
    setTestingApify(true)
    try {
      const { data } = await api.post('/settings/apify/check')
      pushToast({
        kind: 'success',
        msg: data?.inherited ? 'Apify token works (inherited)' : `Apify connected as ${data?.username || 'account'}`,
      })
    } catch (e) {
      pushToast({ kind: 'error', msg: e?.response?.data?.detail || 'Apify check failed' })
    } finally {
      setTestingApify(false)
    }
  }

  const resumeOptions = useMemo(() => ([
    ['', 'All base resumes'],
    ['persona', 'Persona pool'],
    ...(resumes || []).map((r) => [r.id, r.name]),
  ]), [resumes])

  const dirtyCount = Object.keys(dirty).length
  const scrollTo = (id) => {
    setActiveGroup(id)
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  if (!ready && !Object.keys(values).length) {
    return (
      <div style={{ flex: 1, padding: '26px 28px', color: 'var(--muted)' }}>
        Loading settings…
      </div>
    )
  }

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <HeaderRow as="header" variant="screen" align="flex-end">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          <PageTitle>Settings</PageTitle>
          <Helper>Configure AI providers, scoring, scheduler intervals, filters, and scraping credentials.</Helper>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8 }}>
          {dirtyCount > 0 && (
            <Button variant="secondary" size="sm" onClick={loadAll} disabled={saving}>
              Discard
            </Button>
          )}
          <Button size="sm" busy={saving} disabled={!dirtyCount || saving} onClick={save}>
            {dirtyCount ? `Save changes (${dirtyCount})` : 'Saved'}
          </Button>
        </div>
      </HeaderRow>

      <div style={{ padding: '0 28px 14px', display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {NAV_GROUPS.map((g) => (
          <Pill key={g.id} size="sm" on={activeGroup === g.id} onClick={() => scrollTo(g.id)}>
            {g.label}
          </Pill>
        ))}
      </div>

      <div className="v2-scroll" style={{ flex: 1, overflow: 'auto', padding: '0 28px 40px' }}>
        <div style={{ maxWidth: 920, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <SectionCard id="appearance" title="Appearance & feed" subtitle="Theme and posting preview preferences for this browser.">
            <FieldRow label="Appearance" hint="Switch between Light, Dark, or your OS preference.">
              <Segmented
                value={look.mode}
                onChange={(m) => look.setMode(m)}
                options={[
                  { value: 'light', label: 'Light' },
                  { value: 'dark', label: 'Dark' },
                  { value: 'system', label: 'System' },
                ]}
              />
            </FieldRow>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
              <div>
                <Label>Posting zoom floater</Label>
                <Helper size="xs">Show the + / - zoom controls inside the Jobs posting viewer.</Helper>
              </div>
              <Switch
                on={values.feed_zoom_floater !== false && values.feed_zoom_floater !== 'false'}
                onChange={(v) => setKey('feed_zoom_floater', v ? 'true' : 'false')}
                ariaLabel="Show posting zoom floater"
              />
            </div>
          </SectionCard>

          <SectionCard id="models" title="AI & scoring" subtitle="Primary model, API keys, and scoring concurrency.">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <FieldRow label="Primary LLM provider">
                <Select
                  value={values.llm_provider || 'gemini'}
                  options={PROVIDERS}
                  onPick={(v) => setKey('llm_provider', v)}
                  ariaLabel="Primary LLM provider"
                />
              </FieldRow>
              <FieldRow label="Primary model">
                <Input
                  value={values.llm_model || ''}
                  onChange={(v) => setKey('llm_model', v)}
                  placeholder="gemini-3.5-flash-lite"
                  mono
                  ariaLabel="Primary LLM model"
                />
              </FieldRow>
              <FieldRow label="Reasoning effort">
                <Input
                  value={values.llm_effort || ''}
                  onChange={(v) => setKey('llm_effort', v)}
                  placeholder="default / low / medium / high"
                  ariaLabel="Reasoning effort"
                />
              </FieldRow>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              {[
                ['gemini_api_key', 'Gemini API key'],
                ['openai_api_key', 'OpenAI API key'],
                ['anthropic_api_key', 'Anthropic API key'],
                ['openrouter_api_key', 'OpenRouter API key'],
                ['opencode_api_key', 'OpenCode Go API key'],
              ].map(([k, lbl]) => (
                <FieldRow key={k} label={lbl}>
                  <Input
                    type="password"
                    value={values[k] || ''}
                    onChange={(v) => setKey(k, v)}
                    placeholder="Empty uses environment variable"
                    mono
                    ariaLabel={lbl}
                  />
                </FieldRow>
              ))}
            </div>

            <Rule tone="soft" />

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <FieldRow label="Default base resume">
                <Select
                  value={values.default_resume_id || ''}
                  options={resumeOptions}
                  onPick={(v) => setKey('default_resume_id', v)}
                  ariaLabel="Default base resume"
                />
              </FieldRow>
              <FieldRow label="Default scoring depth">
                <Segmented
                  value={values.scoring_default_depth || 'light'}
                  onChange={(v) => setKey('scoring_default_depth', v)}
                  options={DEPTHS}
                />
              </FieldRow>
              <FieldRow label="On save job">
                <Select
                  value={values.on_save_action || 'off'}
                  options={SAVE_ACTIONS}
                  onPick={(v) => setKey('on_save_action', v)}
                  ariaLabel="On save job action"
                />
              </FieldRow>
              <FieldRow label="Max parallel scoring jobs">
                <Input
                  type="number"
                  mono
                  value={values.scoring_max_concurrent ?? '5'}
                  onChange={(v) => setKey('scoring_max_concurrent', v)}
                  ariaLabel="Max parallel scoring jobs"
                />
              </FieldRow>
            </div>

            <FieldRow
              label="Scoring rubric"
              actions={<Button variant="secondary" size="xs" onClick={() => resetDefault('scoring_rubric')}>Reset to default</Button>}
            >
              <Textarea
                rows={5}
                value={values.scoring_rubric || ''}
                onChange={(v) => setKey('scoring_rubric', v)}
                mono
                ariaLabel="Scoring rubric"
              />
            </FieldRow>
          </SectionCard>

          <SectionCard id="tailoring" title="Resumes & cover letters" subtitle="Prompt templates and defaults for resume tailoring and letters.">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <FieldRow label="Auto-score after tailoring">
                <Select
                  value={values.tailor_auto_quick_score || 'light'}
                  options={TAILOR_SCORE}
                  onPick={(v) => setKey('tailor_auto_quick_score', v)}
                  ariaLabel="Auto-score after tailoring"
                />
              </FieldRow>
              <FieldRow label="Default cover letter voice">
                <Select
                  value={values.cover_letter_default_voice || 'professional'}
                  options={VOICES}
                  onPick={(v) => setKey('cover_letter_default_voice', v)}
                  ariaLabel="Default cover letter voice"
                />
              </FieldRow>
              <FieldRow label="Max concurrent tailoring jobs">
                <Input
                  type="number"
                  mono
                  value={values.tailoring_max_concurrent ?? '2'}
                  onChange={(v) => setKey('tailoring_max_concurrent', v)}
                  ariaLabel="Max concurrent tailoring jobs"
                />
              </FieldRow>
            </div>
            <FieldRow
              label="Resume tailoring prompt"
              actions={<Button variant="secondary" size="xs" onClick={() => resetDefault('cv_tailor_prompt')}>Reset to default</Button>}
            >
              <Textarea
                rows={5}
                value={values.cv_tailor_prompt || ''}
                onChange={(v) => setKey('cv_tailor_prompt', v)}
                mono
                ariaLabel="Resume tailoring prompt"
              />
            </FieldRow>
            <FieldRow
              label="Cover letter prompt"
              actions={<Button variant="secondary" size="xs" onClick={() => resetDefault('cover_letter_prompt')}>Reset to default</Button>}
            >
              <Textarea
                rows={5}
                value={values.cover_letter_prompt || ''}
                onChange={(v) => setKey('cover_letter_prompt', v)}
                mono
                ariaLabel="Cover letter prompt"
              />
            </FieldRow>
          </SectionCard>

          <SectionCard id="scheduler" title="Scheduler & scraper" subtitle="Background scrape cadence, concurrency, and retention.">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 12 }}>
              <FieldRow label="Scrape interval (minutes)" hint="0 disables the periodic scrape.">
                <Input
                  type="number"
                  mono
                  value={values.scrape_interval_minutes ?? '60'}
                  onChange={(v) => setKey('scrape_interval_minutes', v)}
                  ariaLabel="Scrape interval minutes"
                />
              </FieldRow>
              <FieldRow label="Max concurrent scrapes" hint="1 or 2">
                <Input
                  type="number"
                  mono
                  value={values.scrape_max_concurrent ?? '1'}
                  onChange={(v) => setKey('scrape_max_concurrent', v)}
                  ariaLabel="Max concurrent scrapes"
                />
              </FieldRow>
              <FieldRow label="Archive skipped jobs (days)">
                <Input
                  type="number"
                  mono
                  value={values.job_archive_after_days ?? '90'}
                  onChange={(v) => setKey('job_archive_after_days', v)}
                  ariaLabel="Archive skipped jobs after days"
                />
              </FieldRow>
              <FieldRow label="Auto-reject applications (days)" hint="0 disables auto-reject.">
                <Input
                  type="number"
                  mono
                  value={values.auto_reject_after_days ?? '0'}
                  onChange={(v) => setKey('auto_reject_after_days', v)}
                  ariaLabel="Auto reject after days"
                />
              </FieldRow>
              <FieldRow label="Cleanup cron">
                <Input
                  mono
                  value={values.cleanup_cron ?? ''}
                  onChange={(v) => setKey('cleanup_cron', v)}
                  placeholder="0 4 * * *"
                  ariaLabel="Cleanup cron"
                />
              </FieldRow>
              <FieldRow label="Auto-reject cron">
                <Input
                  mono
                  value={values.reject_cron ?? ''}
                  onChange={(v) => setKey('reject_cron', v)}
                  placeholder="0 4 * * *"
                  ariaLabel="Auto reject cron"
                />
              </FieldRow>
            </div>
          </SectionCard>

          <SectionCard id="exclude" title="Global filters & deduplication" subtitle="Rules applied across all searches and incoming postings.">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
              <FieldRow label="Allowed countries (ISO)" hint="Comma-separated ISO codes (e.g. IN). Empty allows all countries.">
                <Input
                  mono
                  value={toCsv(values.job_countries_allowed)}
                  onChange={(v) => setKey('job_countries_allowed', fromCsv(v).map((x) => x.toUpperCase()))}
                  placeholder="IN"
                  ariaLabel="Allowed countries"
                />
              </FieldRow>
              <FieldRow label="Excluded title keywords" hint="Comma-separated title substrings.">
                <Input
                  value={toCsv(values.title_exclude_global)}
                  onChange={(v) => setKey('title_exclude_global', fromCsv(v))}
                  placeholder="intern, apprentice"
                  ariaLabel="Excluded title keywords"
                />
              </FieldRow>
              <FieldRow label="Excluded companies" hint="Comma-separated company names.">
                <Input
                  value={toCsv(values.company_exclude_global)}
                  onChange={(v) => setKey('company_exclude_global', fromCsv(v))}
                  placeholder="Company A, Company B"
                  ariaLabel="Excluded companies"
                />
              </FieldRow>
              <FieldRow label="Excluded body phrases" hint="Jobs containing these phrases are automatically skipped.">
                <Input
                  value={toCsv(values.body_exclusion_phrases)}
                  onChange={(v) => setKey('body_exclusion_phrases', fromCsv(v))}
                  placeholder="security clearance required"
                  ariaLabel="Excluded body phrases"
                />
              </FieldRow>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 12 }}>
              <FieldRow label="Duplicate link in same city">
                <Select
                  value={values.dedup_copy_link || 'ignored'}
                  options={DEDUP_ACTIONS}
                  onPick={(v) => setKey('dedup_copy_link', v)}
                  ariaLabel="Duplicate link handling"
                />
              </FieldRow>
              <FieldRow label="Copy in another city">
                <Select
                  value={values.dedup_copy_city || 'ignored'}
                  options={DEDUP_ACTIONS}
                  onPick={(v) => setKey('dedup_copy_city', v)}
                  ariaLabel="Duplicate city handling"
                />
              </FieldRow>
              <FieldRow label="Same role reposted">
                <Select
                  value={values.dedup_copy_repost || 'ignored'}
                  options={DEDUP_ACTIONS}
                  onPick={(v) => setKey('dedup_copy_repost', v)}
                  ariaLabel="Repost handling"
                />
              </FieldRow>
            </div>
          </SectionCard>

          <SectionCard id="integrations" title="Integrations & updates" subtitle="Optional board credentials, proxy, dashboard key, and update checks.">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
              <FieldRow label="LinkedIn email">
                <Input
                  value={values.linkedin_email || ''}
                  onChange={(v) => setKey('linkedin_email', v)}
                  placeholder="Optional (for LinkedIn Personal)"
                  ariaLabel="LinkedIn email"
                />
              </FieldRow>
              <FieldRow label="LinkedIn password">
                <Input
                  type="password"
                  value={values.linkedin_password || ''}
                  onChange={(v) => setKey('linkedin_password', v)}
                  placeholder="••••••"
                  ariaLabel="LinkedIn password"
                />
              </FieldRow>
              <FieldRow label="Jobright email">
                <Input
                  value={values.jobright_email || ''}
                  onChange={(v) => setKey('jobright_email', v)}
                  placeholder="Optional"
                  ariaLabel="Jobright email"
                />
              </FieldRow>
              <FieldRow label="Jobright password">
                <Input
                  type="password"
                  value={values.jobright_password || ''}
                  onChange={(v) => setKey('jobright_password', v)}
                  placeholder="••••••"
                  ariaLabel="Jobright password"
                />
              </FieldRow>
              <FieldRow
                label="Apify API key"
                actions={
                  <Button variant="secondary" size="xs" busy={testingApify} onClick={testApify}>
                    Check key
                  </Button>
                }
              >
                <Input
                  type="password"
                  mono
                  value={values.apify_api_key || ''}
                  onChange={(v) => setKey('apify_api_key', v)}
                  placeholder="Optional"
                  ariaLabel="Apify API key"
                />
              </FieldRow>
              <FieldRow label="Proxy URL">
                <Input
                  mono
                  value={values.proxy_url || ''}
                  onChange={(v) => setKey('proxy_url', v)}
                  placeholder="http://user:pass@host:port"
                  ariaLabel="Proxy URL"
                />
              </FieldRow>
              <FieldRow label="Dashboard API key" hint="Leave empty for password-less local mode.">
                <Input
                  type="password"
                  mono
                  value={values.dashboard_api_key || ''}
                  onChange={(v) => setKey('dashboard_api_key', v)}
                  placeholder="Optional dashboard password"
                  ariaLabel="Dashboard API key"
                />
              </FieldRow>
              <FieldRow label="Update check">
                <Select
                  value={values.update_check_mode || 'off'}
                  options={UPDATE_MODES}
                  onPick={(v) => setKey('update_check_mode', v)}
                  ariaLabel="Update check mode"
                />
              </FieldRow>
            </div>
          </SectionCard>
        </div>
      </div>

      <ToastStack toasts={toasts} onClose={dismissToast} />
    </div>
  )
}
