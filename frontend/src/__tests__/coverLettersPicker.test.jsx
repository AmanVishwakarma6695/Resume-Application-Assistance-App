import React from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import api from '../api'
import CoverLetters from '../screens/CoverLetters'

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}))

describe('CoverLetters target job picker', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockImplementation((url, cfg) => {
      if (url === '/cover-letters') return Promise.resolve({ data: [] })
      if (url === '/resumes') return Promise.resolve({ data: [{ id: 'r1', name: 'Sample PM' }] })
      if (url === '/persona') return Promise.resolve({ data: { resume_content: { summary: 'PM' } } })
      if (url === '/settings') return Promise.resolve({ data: { cover_letter_voice_presets: [{ id: 'direct', label: 'Direct' }] } })
      if (url === '/monitor/active') return Promise.resolve({ data: [] })
      if (url === '/jobs') {
        const status = cfg?.params?.status
        if (status === 'saved,applied') return Promise.resolve({ data: { jobs: [] } })
        return Promise.resolve({
          data: {
            jobs: [
              { id: 'j1', title: 'Technical Product Manager', company: 'Google India', status: 'new', location: 'Bengaluru' },
            ],
          },
        })
      }
      return Promise.resolve({ data: {} })
    })
  })

  it('shows open resume-matched jobs when no jobs are saved or applied yet', async () => {
    render(
      <MemoryRouter>
        <CoverLetters />
      </MemoryRouter>,
    )

    const trigger = await screen.findByText('Select a target job…')
    fireEvent.click(trigger)

    await waitFor(() => {
      expect(screen.getByText('Google India — Technical Product Manager')).toBeTruthy()
      expect(screen.queryByText('Nothing to pick yet.')).toBeNull()
    })
  })
})
