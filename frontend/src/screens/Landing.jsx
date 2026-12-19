import React, { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ChevronDown,
  ArrowRight,
  Radar,
  CheckCircle2,
  WandSparkles,
  Check,
  Search,
  Plus,
  Sparkles,
} from 'lucide-react'
import { useTheme, themeAttrs } from '../theme'
import '../theme.css'
import '../landing.css'

const HERO_JOBS = [
  {
    id: 'google',
    score: 88,
    title: 'Technical Product Manager',
    company: 'Google India',
    location: 'Bengaluru · Hybrid',
    salary: '₹28–42 LPA',
    age: '2h ago',
    skills: ['Product Strategy', 'Agile', 'SQL', 'User Research', 'A/B Testing'],
    summary:
      'Lead core platform roadmap and cross-functional engineering delivery for cloud developer workflows across APAC.',
  },
  {
    id: 'microsoft',
    score: 85,
    title: 'Senior Product Manager',
    company: 'Microsoft India',
    location: 'Hyderabad · Hybrid',
    salary: '₹30–46 LPA',
    age: '5h ago',
    skills: ['Roadmapping', 'Product Analytics', 'Experimentation', 'PRD'],
    summary:
      'Own enterprise productivity features from customer discovery through telemetry-backed rollout and growth.',
  },
  {
    id: 'sarvam',
    score: 91,
    title: 'AI Product Lead',
    company: 'Sarvam AI',
    location: 'Bengaluru · On-site',
    salary: '₹26–38 LPA',
    age: '1d ago',
    skills: ['LLM Workflows', 'Product Strategy', 'API Design', 'Python'],
    summary:
      'Shape enterprise voice and multilingual model tooling with founding research and applied AI teams.',
  },
  {
    id: 'urban',
    score: 79,
    title: 'Product Specialist',
    company: 'Urban Company',
    location: 'Gurugram · Hybrid',
    salary: '₹18–26 LPA',
    age: '1d ago',
    skills: ['Funnels', 'SQL', 'Partner Ops', 'Retention'],
    summary:
      'Optimize marketplace booking conversion and service partner onboarding across tier-1 Indian metros.',
  },
]

const SKILL_PROFILES = [
  {
    name: 'Product Strategy',
    metrics: [
      { label: 'Skills match', pct: 90 },
      { label: 'Experience match', pct: 85 },
      { label: 'Education match', pct: 80 },
      { label: 'Responsibilities match', pct: 84 },
    ],
  },
  {
    name: 'Agile Methodologies',
    metrics: [
      { label: 'Skills match', pct: 92 },
      { label: 'Experience match', pct: 88 },
      { label: 'Education match', pct: 80 },
      { label: 'Responsibilities match', pct: 86 },
    ],
  },
  {
    name: 'User Research',
    metrics: [
      { label: 'Skills match', pct: 86 },
      { label: 'Experience match', pct: 84 },
      { label: 'Education match', pct: 82 },
      { label: 'Responsibilities match', pct: 88 },
    ],
  },
  {
    name: 'SQL & Analytics',
    metrics: [
      { label: 'Skills match', pct: 94 },
      { label: 'Experience match', pct: 83 },
      { label: 'Education match', pct: 80 },
      { label: 'Responsibilities match', pct: 85 },
    ],
  },
]

const TAILOR_SECTIONS = {
  Header: {
    heading: 'Header · Role Targeting',
    oldText: 'Product Manager | Bengaluru, India',
    newText: 'Technical Product Manager · SaaS Workflows, SQL & Platform Scale · Bengaluru',
  },
  Summary: {
    heading: 'Summary · Executive Alignment',
    oldText: 'Experienced product manager looking for challenging technology roles in growing companies.',
    newText:
      'Product Manager with 4+ years shipping developer & SaaS workflows across India, lifting activation 28% through SQL experimentation and structured user discovery.',
  },
  Experience: {
    heading: 'Experience · Product Manager',
    oldText: 'Managed product features and worked with engineering teams to launch updates.',
    newText:
      'Led cross-functional roadmap for B2B SaaS onboarding, cutting time-to-value by 34% across 18 enterprise accounts using SQL funnel diagnostics.',
  },
  Skills: {
    heading: 'Skills · ATS Keyword Boost',
    oldText: 'Product Management, Agile, Jira, SQL, Data Analysis',
    newText:
      'Product Strategy, Roadmapping, Agile Delivery, SQL, A/B Testing, Funnel Analytics, User Research, Cross-functional Leadership',
  },
  Education: {
    heading: 'Education · Highlight',
    oldText: 'B.Tech in Computer Science',
    newText: 'B.Tech in Computer Science · Product Analytics & Systems Architecture Track',
  },
}

const KANBAN_COLUMNS = [
  {
    stage: 'Interested',
    dotVar: '--accent',
    cards: [
      { title: 'Technical Product Manager', company: 'Google India · Bengaluru', badge: '88% match' },
      { title: 'Product Lead, Payments', company: 'Razorpay · Bengaluru', badge: '84% match' },
    ],
  },
  {
    stage: 'Applied',
    dotVar: '--stage-applied',
    cards: [
      { title: 'Senior Product Manager', company: 'Microsoft · Hyderabad', badge: '85% match' },
      { title: 'Growth Product Manager', company: 'Swiggy · Bengaluru', badge: '81% match' },
    ],
  },
  {
    stage: 'Screening',
    dotVar: '--gold',
    cards: [
      { title: 'Product Specialist', company: 'Urban Company · Gurugram', badge: '79% match' },
      { title: 'Associate Product Manager', company: 'CRED · Bengaluru', badge: '82% match' },
    ],
  },
  {
    stage: 'Interview',
    dotVar: '--stage-interview',
    cards: [
      { title: 'AI Product Lead', company: 'Sarvam AI · Bengaluru', badge: 'Round 2' },
      { title: 'Platform PM', company: 'Flipkart · Bengaluru', badge: 'Case prep' },
    ],
  },
  {
    stage: 'Offer',
    dotVar: '--stage-offer',
    cards: [
      { title: 'Lead Product Manager', company: 'Zomato · Gurugram', badge: 'Reviewing' },
    ],
  },
  {
    stage: 'Rejected',
    dotVar: '--stage-rejected',
    cards: [
      { title: 'Staff Product Manager', company: 'PayU · Mumbai', badge: 'Closed' },
    ],
  },
]

const MATCH_BARS = [
  { label: 'Jan', primary: 56, secondary: 42 },
  { label: 'Feb', primary: 68, secondary: 54 },
  { label: 'Mar', primary: 62, secondary: 48 },
  { label: 'Apr', primary: 79, secondary: 66 },
  { label: 'May', primary: 88, secondary: 72 },
  { label: 'Jun', primary: 84, secondary: 76 },
]

const RESPONSE_BARS = [
  { label: 'Jan', value: 44, accent: false },
  { label: 'Feb', value: 62, accent: true },
  { label: 'Mar', value: 53, accent: false },
  { label: 'Apr', value: 78, accent: true },
  { label: 'May', value: 86, accent: false },
  { label: 'Jun', value: 92, accent: true },
]

export default function Landing() {
  const look = useTheme()
  const [featuresOpen, setFeaturesOpen] = useState(false)
  const [selectedJobId, setSelectedJobId] = useState(HERO_JOBS[0].id)
  const [activeSkill, setActiveSkill] = useState(SKILL_PROFILES[0].name)
  const [editorSection, setEditorSection] = useState('Experience')
  const [diffAccepted, setDiffAccepted] = useState(true)

  const selectedJob = HERO_JOBS.find((j) => j.id === selectedJobId) || HERO_JOBS[0]
  const currentSkillProfile = SKILL_PROFILES.find((s) => s.name === activeSkill) || SKILL_PROFILES[0]
  const currentDiff = TAILOR_SECTIONS[editorSection]

  const scrollToSection = (id) => {
    setFeaturesOpen(false)
    const el = document.getElementById(id)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const r = 48
  const c = 2 * Math.PI * r
  const scoreOffset = c * (1 - 0.85)

  return (
    <div className="jn-v2 jn-landing" {...themeAttrs(look)}>
      {/* ── Top Navigation Bar ─────────────────────────────────────────── */}
      <header className="jn-land-nav">
        <div className="jn-land-container jn-land-nav-inner">
          <Link to="/" className="jn-land-brand">
            JobNavigator
          </Link>

          <nav className="jn-land-navlinks" aria-label="Landing navigation">
            <div className="jn-land-navlink-wrap">
              <button
                type="button"
                className="jn-land-navlink"
                aria-expanded={featuresOpen}
                onClick={() => setFeaturesOpen((v) => !v)}
              >
                Features <ChevronDown size={14} strokeWidth={2} />
              </button>
              {featuresOpen && (
                <div className="jn-land-dropdown" role="menu">
                  <a
                    href="#compatibility"
                    className="jn-land-dropitem"
                    onClick={(e) => { e.preventDefault(); scrollToSection('compatibility') }}
                  >
                    AI Compatibility Scoring
                    <span>Instant skill &amp; role fit breakdown</span>
                  </a>
                  <a
                    href="#tailoring"
                    className="jn-land-dropitem"
                    onClick={(e) => { e.preventDefault(); scrollToSection('tailoring') }}
                  >
                    Resume &amp; Cover Letter Editor
                    <span>Side-by-side tailored diff editing</span>
                  </a>
                  <a
                    href="#pipeline"
                    className="jn-land-dropitem"
                    onClick={(e) => { e.preventDefault(); scrollToSection('pipeline') }}
                  >
                    Application Pipeline
                    <span>Six-stage Kanban offer tracker</span>
                  </a>
                  <a
                    href="#analytics"
                    className="jn-land-dropitem"
                    onClick={(e) => { e.preventDefault(); scrollToSection('analytics') }}
                  >
                    Analytics Dashboard
                    <span>Discovery, fit &amp; response trends</span>
                  </a>
                </div>
              )}
            </div>

            <a
              href="#how-it-works"
              className="jn-land-navlink"
              onClick={(e) => { e.preventDefault(); scrollToSection('how-it-works') }}
            >
              How it works
            </a>

            <a
              href="#get-started"
              className="jn-land-navlink"
              onClick={(e) => { e.preventDefault(); scrollToSection('get-started') }}
            >
              Pricing
            </a>
          </nav>

          <div className="jn-land-navactions">
            <Link to="/feed" className="jn-land-btn-ghost">
              Sign in
            </Link>
            <Link to="/feed" className="jn-land-btn-primary">
              Get started
            </Link>
          </div>
        </div>
      </header>

      {/* ── Hero Section + Live App Preview ────────────────────────────── */}
      <section className="jn-land-hero">
        <div className="jn-land-container">
          <h1 className="jn-land-h1">
            Your intelligent command center for finding, evaluating, and landing your next job.
          </h1>
          <p className="jn-land-sub">
            An AI-powered job search and career management platform that scores resume fit,
            tailors applications, and tracks every stage from discovery to offer.
          </p>

          <div className="jn-land-hero-ctas">
            <Link to="/feed" className="jn-land-btn-primary jn-land-btn-pill">
              Start for free <ArrowRight size={15} strokeWidth={2.2} />
            </Link>
            <a
              href="#how-it-works"
              className="jn-land-btn-outline"
              onClick={(e) => { e.preventDefault(); scrollToSection('how-it-works') }}
            >
              See how it works
            </a>
          </div>

          <div className="jn-land-hero-frame" aria-label="JobNavigator application preview">
            <div className="jn-land-frame-top">
              <div className="jn-land-dots" aria-hidden="true">
                <span />
                <span />
                <span />
              </div>
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--muted)' }}>
                JobNavigator · Live Workspace
              </span>
              <span style={{ width: 39 }} />
            </div>

            <div className="jn-land-app-shell">
              <aside className="jn-land-mini-rail" aria-hidden="true">
                <div className="jn-land-mini-brand">JobNavigator</div>

                <div className="jn-land-mini-group">
                  <div className="jn-land-mini-glabel">Find</div>
                  <div className="jn-land-mini-item is-active">
                    <span>Jobs</span>
                    <span className="jn-land-mini-count">153</span>
                  </div>
                  <div className="jn-land-mini-item">
                    <span>Searches</span>
                    <span className="jn-land-mini-count">2</span>
                  </div>
                  <div className="jn-land-mini-item">
                    <span>Companies</span>
                    <span className="jn-land-mini-count">48</span>
                  </div>
                </div>

                <div className="jn-land-mini-group">
                  <div className="jn-land-mini-glabel">Apply</div>
                  <div className="jn-land-mini-item">
                    <span>Applications</span>
                    <span className="jn-land-mini-count">12</span>
                  </div>
                  <div className="jn-land-mini-item">
                    <span>Resumes</span>
                    <span className="jn-land-mini-count">3</span>
                  </div>
                  <div className="jn-land-mini-item">
                    <span>Cover Letters</span>
                    <span className="jn-land-mini-count">4</span>
                  </div>
                </div>

                <div className="jn-land-mini-group">
                  <div className="jn-land-mini-glabel">You</div>
                  <div className="jn-land-mini-item"><span>My Profile</span></div>
                  <div className="jn-land-mini-item"><span>Persona</span></div>
                  <div className="jn-land-mini-item"><span>Settings</span></div>
                </div>
              </aside>

              <div className="jn-land-mini-main">
                <div className="jn-land-mini-head">
                  <div>
                    <span className="jn-land-mini-title">Jobs</span>
                    <span style={{ marginLeft: 10, fontSize: 11.5, color: 'var(--muted)' }}>
                      40 shown · 153 resume-matched
                    </span>
                  </div>
                  <span className="jn-land-mini-pill">Resume match ✓</span>
                </div>

                <div className="jn-land-mini-split">
                  <div className="jn-land-mini-list">
                    {HERO_JOBS.map((job) => (
                      <button
                        key={job.id}
                        type="button"
                        onClick={() => setSelectedJobId(job.id)}
                        className={`jn-land-mini-row${selectedJob.id === job.id ? ' is-selected' : ''}`}
                      >
                        <span className="jn-land-mini-score">{job.score}</span>
                        <span>
                          <span className="jn-land-mini-rowtitle" style={{ display: 'block' }}>
                            {job.title}
                          </span>
                          <span className="jn-land-mini-rowmeta">
                            {job.company} · {job.salary}
                          </span>
                        </span>
                      </button>
                    ))}
                  </div>

                  <div className="jn-land-mini-detail">
                    <div>
                      <div className="jn-land-mini-detail-title">{selectedJob.title}</div>
                      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 3 }}>
                        {selectedJob.company} · {selectedJob.location} · {selectedJob.age}
                      </div>
                    </div>

                    <div className="jn-land-mini-chips">
                      {selectedJob.skills.map((skill) => (
                        <span key={skill} className="jn-land-mini-chip">
                          {skill}
                        </span>
                      ))}
                    </div>

                    <p style={{ fontSize: 12.25, lineHeight: 1.55, color: 'var(--text-2)', margin: 0 }}>
                      {selectedJob.summary}
                    </p>

                    <div style={{ display: 'flex', gap: 8, marginTop: 'auto', paddingTop: 6 }}>
                      <Link to="/feed" className="jn-land-mini-cta">
                        <Sparkles size={12} /> Tailor Resume
                      </Link>
                      <Link to="/feed" className="jn-land-mini-cta-sec">
                        Open Feed
                      </Link>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── How It Works ───────────────────────────────────────────────── */}
      <section id="how-it-works" className="jn-land-how">
        <div className="jn-land-container">
          <h2 className="jn-land-how-heading">How it works</h2>

          <div className="jn-land-how-grid">
            <article>
              <div className="jn-land-how-icon" aria-hidden="true">
                <Radar size={20} strokeWidth={1.8} />
              </div>
              <h3 className="jn-land-how-title">1. Collect roles automatically</h3>
              <p className="jn-land-how-desc">
                Continuously gathers openings from Indian job boards and company career portals
                matching your target titles, cities, and experience level.
              </p>
            </article>

            <article>
              <div className="jn-land-how-icon" aria-hidden="true">
                <CheckCircle2 size={20} strokeWidth={1.8} />
              </div>
              <h3 className="jn-land-how-title">2. Score resume fit</h3>
              <p className="jn-land-how-desc">
                Evaluates every listing against your resume skills, projects, and background so
                high-compatibility roles rise straight to the top.
              </p>
            </article>

            <article>
              <div className="jn-land-how-icon" aria-hidden="true">
                <WandSparkles size={20} strokeWidth={1.8} />
              </div>
              <h3 className="jn-land-how-title">3. Tailor and track</h3>
              <p className="jn-land-how-desc">
                Refines resume bullets and cover letters for each role, exports clean PDFs, and
                tracks every stage through final offer.
              </p>
            </article>
          </div>
        </div>
      </section>

      {/* ── Feature 1: AI Compatibility Scoring ────────────────────────── */}
      <section id="compatibility" className="jn-land-section">
        <div className="jn-land-container jn-land-split">
          <div>
            <div className="jn-land-eyebrow">Compatibility</div>
            <h2 className="jn-land-h2">AI Compatibility Scoring</h2>
            <p className="jn-land-copy">
              Every job is evaluated directly against your resume profile before you apply. Spot
              exact skill overlap, missing keywords, and experience alignment across roles in
              seconds instead of skimming lengthy job descriptions.
            </p>
            <Link to="/feed" className="jn-land-textlink">
              Learn more <ArrowRight size={15} />
            </Link>
          </div>

          <div className="jn-land-score-stage">
            <div className="jn-land-score-card">
              <div className="jn-land-ring-wrap">
                <svg width="118" height="118" viewBox="0 0 118 118" aria-label="Compatibility score 85 out of 100">
                  <circle
                    cx="59"
                    cy="59"
                    r={r}
                    fill="none"
                    stroke="var(--line-soft)"
                    strokeWidth="8"
                  />
                  <circle
                    cx="59"
                    cy="59"
                    r={r}
                    fill="none"
                    stroke="var(--accent)"
                    strokeWidth="8"
                    strokeLinecap="round"
                    strokeDasharray={c}
                    strokeDashoffset={scoreOffset}
                    transform="rotate(-90 59 59)"
                  />
                  <text
                    x="59"
                    y="55"
                    textAnchor="middle"
                    fill="var(--text)"
                    fontSize="26"
                    fontWeight="600"
                    style={{ fontFamily: 'var(--font-mono)' }}
                  >
                    85
                  </text>
                  <text
                    x="59"
                    y="75"
                    textAnchor="middle"
                    fill="var(--muted)"
                    fontSize="11"
                    style={{ fontFamily: 'var(--font-mono)' }}
                  >
                    100 / 100
                  </text>
                </svg>
                <div className="jn-land-ring-caption">Strong Match</div>
              </div>

              <div className="jn-land-bars">
                {currentSkillProfile.metrics.map((m) => (
                  <div key={m.label} className="jn-land-bar-row">
                    <span>{m.label}</span>
                    <div className="jn-land-bar-track">
                      <div className="jn-land-bar-fill" style={{ width: `${m.pct}%` }} />
                    </div>
                    <span className="jn-land-bar-val">{m.pct}%</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="jn-land-float-skills">
              {SKILL_PROFILES.map((sp) => {
                const on = sp.name === activeSkill
                return (
                  <button
                    key={sp.name}
                    type="button"
                    onClick={() => setActiveSkill(sp.name)}
                    className={`jn-land-skill-btn${on ? ' is-active' : ''}`}
                  >
                    {on && <Check size={14} strokeWidth={2.5} />}
                    <span>{sp.name}</span>
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      </section>

      {/* ── Feature 2: Resume Tailoring & Cover Letter Editor ──────────── */}
      <section id="tailoring" className="jn-land-section is-tinted">
        <div className="jn-land-container jn-land-split is-flipped">
          <div className="jn-land-editor-card">
            <div className="jn-land-editor-bar">
              <span>✦ AI Compatibility &amp; Tailoring</span>
              <span
                style={{
                  fontFamily: 'var(--font-mono)',
                  fontSize: 11,
                  color: 'var(--accent)',
                  background: 'var(--accent-soft)',
                  padding: '2px 8px',
                  borderRadius: 'var(--radius-mark)',
                }}
              >
                Fit 85% → 94%
              </span>
            </div>

            <div className="jn-land-editor-body">
              <div className="jn-land-editor-outline">
                {Object.keys(TAILOR_SECTIONS).map((sec) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => setEditorSection(sec)}
                    className={`jn-land-outline-btn${editorSection === sec ? ' is-active' : ''}`}
                  >
                    {sec}
                  </button>
                ))}
              </div>

              <div className="jn-land-editor-diff">
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text)' }}>
                  {currentDiff.heading}
                </div>

                <div className="jn-land-diff-old">{currentDiff.oldText}</div>

                <div className="jn-land-diff-new">
                  {diffAccepted ? currentDiff.newText : currentDiff.oldText}
                </div>

                <div className="jn-land-diff-actions">
                  <button
                    type="button"
                    className="jn-land-diff-btn"
                    onClick={() => setDiffAccepted((v) => !v)}
                  >
                    {diffAccepted ? 'Preview original' : 'Apply tailored rewrite'}
                  </button>
                  <Link to="/resumes" className="jn-land-diff-btn is-accent">
                    Open Resume Editor
                  </Link>
                </div>
              </div>
            </div>
          </div>

          <div>
            <h2 className="jn-land-h2">Resume Tailoring &amp; Cover Letter Editor</h2>
            <p className="jn-land-copy">
              Review every proposed rewrite in plain sight before saving. Compare base bullets
              against role-specific improvements, draft matching cover letters in seconds, and
              export ATS-ready PDFs directly from one clean editor.
            </p>
            <Link to="/cover-letters" className="jn-land-textlink">
              Explore Cover Letters <ArrowRight size={15} />
            </Link>
          </div>
        </div>
      </section>

      {/* ── Full-Width Showcase 1: Application Pipeline Kanban ─────────── */}
      <section id="pipeline" className="jn-land-kanban-sec">
        <div className="jn-land-container">
          <div className="jn-land-board-card">
            <div className="jn-land-board-top">
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 12,
                    color: 'var(--muted)',
                    background: 'var(--surface)',
                    border: '1px solid var(--line)',
                    borderRadius: 'var(--radius-field)',
                    padding: '5px 11px',
                  }}
                >
                  <Search size={13} /> Search applications...
                </span>
                <div className="jn-land-seg">
                  <span className="is-active">Board</span>
                  <span>Table</span>
                </div>
                <span style={{ fontSize: 12, color: 'var(--muted)', fontFamily: 'var(--font-mono)' }}>
                  10 active
                </span>
              </div>

              <Link
                to="/applications"
                className="jn-land-btn-primary"
                style={{ padding: '7px 13px', fontSize: 12 }}
              >
                <Plus size={13} /> Add application
              </Link>
            </div>

            <div className="jn-land-board-cols">
              {KANBAN_COLUMNS.map((col) => (
                <div key={col.stage} className="jn-land-col">
                  <div className="jn-land-col-head">
                    <span className="jn-land-col-title">
                      <span
                        style={{
                          width: 8,
                          height: 8,
                          borderRadius: '50%',
                          background: `var(${col.dotVar})`,
                          flexShrink: 0,
                        }}
                      />
                      <span>{col.stage}</span>
                    </span>
                    <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--muted)' }}>
                      {col.cards.length}
                    </span>
                  </div>

                  {col.cards.map((card) => (
                    <div key={card.title} className="jn-land-kcard">
                      <span className="jn-land-kcard-title">{card.title}</span>
                      <span className="jn-land-kcard-co">{card.company}</span>
                      <span className="jn-land-kcard-badge">{card.badge}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ── Full-Width Showcase 2: Analytics Dashboard ─────────────────── */}
      <section id="analytics" className="jn-land-analytics-sec">
        <div className="jn-land-container">
          <div className="jn-land-analytics-head">
            <div className="jn-land-analytics-titlewrap">
              <h2 className="jn-land-analytics-title">Analytics</h2>
              <span className="jn-land-analytics-sub">Dashboard</span>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 16, fontSize: 12.5, color: 'var(--text-2)' }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--accent)' }} />
                Jobs discovered
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--funnel-low)' }} />
                Resume matched
              </span>
            </div>
          </div>

          <div className="jn-land-charts-grid">
            {/* Card 1: Area & Line Chart */}
            <div className="jn-land-chart-card">
              <div className="jn-land-chart-head">
                <span>Jobs Discovered</span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--accent)' }}>
                  +700 new roles
                </span>
              </div>
              <svg viewBox="0 0 380 140" className="jn-land-svg" aria-label="Jobs discovered trend chart">
                <defs>
                  <linearGradient id="jnAreaGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.24" />
                    <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.02" />
                  </linearGradient>
                </defs>
                <line x1="28" y1="22" x2="368" y2="22" stroke="var(--line-soft)" strokeDasharray="3 3" />
                <line x1="28" y1="54" x2="368" y2="54" stroke="var(--line-soft)" strokeDasharray="3 3" />
                <line x1="28" y1="86" x2="368" y2="86" stroke="var(--line-soft)" strokeDasharray="3 3" />
                <line x1="28" y1="118" x2="368" y2="118" stroke="var(--line)" />

                <path
                  d="M28 106 C85 96, 120 76, 165 62 C210 48, 240 60, 288 32 C320 22, 348 30, 368 20 L368 118 L28 118 Z"
                  fill="url(#jnAreaGrad)"
                />
                <path
                  d="M28 106 C85 96, 120 76, 165 62 C210 48, 240 60, 288 32 C320 22, 348 30, 368 20"
                  fill="none"
                  stroke="var(--accent)"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                />
                <circle cx="288" cy="32" r="3.5" fill="var(--surface)" stroke="var(--accent)" strokeWidth="2" />
                <circle cx="368" cy="20" r="3.5" fill="var(--surface)" stroke="var(--accent)" strokeWidth="2" />

                {['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun'].map((m, idx) => (
                  <text
                    key={m}
                    x={36 + idx * 64}
                    y="134"
                    fill="var(--muted)"
                    fontSize="10"
                    style={{ fontFamily: 'var(--font-mono)' }}
                  >
                    {m}
                  </text>
                ))}
              </svg>
            </div>

            {/* Card 2: Match Accuracy Grouped Bars */}
            <div className="jn-land-chart-card">
              <div className="jn-land-chart-head">
                <span>Match Accuracy</span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--accent)' }}>
                  +18% avg
                </span>
              </div>
              <svg viewBox="0 0 220 140" className="jn-land-svg" aria-label="Match accuracy bar chart">
                <line x1="10" y1="118" x2="210" y2="118" stroke="var(--line)" />
                {MATCH_BARS.map((b, i) => {
                  const x = 16 + i * 33
                  return (
                    <g key={b.label}>
                      <rect
                        x={x}
                        y={118 - b.primary}
                        width="10"
                        height={b.primary}
                        rx="3"
                        fill="var(--accent)"
                      />
                      <rect
                        x={x + 12}
                        y={118 - b.secondary}
                        width="10"
                        height={b.secondary}
                        rx="3"
                        fill="var(--funnel-low)"
                      />
                      <text
                        x={x + 3}
                        y="134"
                        fill="var(--muted)"
                        fontSize="9.5"
                        style={{ fontFamily: 'var(--font-mono)' }}
                      >
                        {b.label}
                      </text>
                    </g>
                  )
                })}
              </svg>
            </div>

            {/* Card 3: Response Rate Bars */}
            <div className="jn-land-chart-card">
              <div className="jn-land-chart-head">
                <span>Response Rate</span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--accent)' }}>
                  3.1× higher
                </span>
              </div>
              <svg viewBox="0 0 220 140" className="jn-land-svg" aria-label="Response rate chart">
                <line x1="10" y1="118" x2="210" y2="118" stroke="var(--line)" />
                {RESPONSE_BARS.map((b, i) => {
                  const x = 18 + i * 32
                  return (
                    <g key={b.label}>
                      <rect
                        x={x}
                        y={118 - b.value}
                        width="18"
                        height={b.value}
                        rx="4"
                        fill={b.accent ? 'var(--accent)' : 'var(--funnel-low)'}
                      />
                      <text
                        x={x + 1}
                        y="134"
                        fill="var(--muted)"
                        fontSize="9.5"
                        style={{ fontFamily: 'var(--font-mono)' }}
                      >
                        {b.label}
                      </text>
                    </g>
                  )
                })}
              </svg>
            </div>
          </div>
        </div>
      </section>

      {/* ── Dark CTA Banner ────────────────────────────────────────────── */}
      <section id="get-started" className="jn-land-cta-band">
        <div className="jn-land-container">
          <h2 className="jn-land-cta-title">Ready for your next role?</h2>
          <p className="jn-land-cta-sub">
            Launch your local workspace for free — aggregate matched Indian tech roles, score fit
            against your resume, and track applications cleanly.
          </p>
          <Link to="/feed" className="jn-land-btn-primary jn-land-btn-pill">
            Get started free <ArrowRight size={15} strokeWidth={2.2} />
          </Link>
        </div>
      </section>

      {/* ── Paper Footer ───────────────────────────────────────────────── */}
      <footer className="jn-land-footer">
        <div className="jn-land-container jn-land-footer-inner">
          <Link to="/" className="jn-land-brand">
            JobNavigator
          </Link>

          <div className="jn-land-footer-links">
            <a href="#compatibility" onClick={(e) => { e.preventDefault(); scrollToSection('compatibility') }}>
              Compatibility Scoring
            </a>
            <a href="#tailoring" onClick={(e) => { e.preventDefault(); scrollToSection('tailoring') }}>
              Resume Tailoring
            </a>
            <Link to="/feed">Open Workspace</Link>
            <Link to="/settings">Settings</Link>
          </div>

          <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>
            Paper Edition · Built for focused job searches
          </span>
        </div>
      </footer>
    </div>
  )
}
