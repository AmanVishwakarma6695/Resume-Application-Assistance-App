import { describe, expect, it, vi, beforeEach } from 'vitest'
import React from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../api', () => ({
  default: {
    get: vi.fn((url) => {
      if (url === '/settings') return Promise.resolve({ data: { llm_provider: 'gemini', scrape_interval_minutes: '60' } })
      if (url === '/settings/defaults') return Promise.resolve({ data: { scoring_rubric: 'Default rubric' } })
      if (url.startsWith('/resumes')) return Promise.resolve({ data: [{ id: 'r1', name: 'Sample PM' }] })
      return Promise.resolve({ data: {} })
    }),
    patch: vi.fn(() => Promise.resolve({ data: { updated: [], warnings: [] } })),
    post: vi.fn(() => Promise.resolve({ data: { ok: true } })),
  },
}))

import Settings from '../screens/Settings'

describe('Settings screen', () => {
  beforeEach(() => vi.clearAllMocks())

  it('renders Settings sections after loading', async () => {
    render(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    )
    await waitFor(() => {
      expect(screen.getByText('Settings')).toBeTruthy()
    })
    expect(screen.getAllByText('AI & scoring').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Scheduler & scraper').length).toBeGreaterThanOrEqual(1)
  })
})
