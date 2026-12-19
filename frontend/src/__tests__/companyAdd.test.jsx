import React from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import api from '../api'
import Companies from '../screens/Companies'

vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}))

describe('Companies Add company AI auto-fetch flow', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockImplementation((url) => {
      if (url === '/companies') return Promise.resolve({ data: [] })
      if (url === '/health/entities') return Promise.resolve({ data: { companies: [] } })
      if (url === '/resumes') return Promise.resolve({ data: [{ id: 'r1', name: 'PM Resume' }] })
      if (url === '/persona') return Promise.resolve({ data: { resume_content: { summary: 'PM' } } })
      if (url === '/monitor/active') return Promise.resolve({ data: [] })
      return Promise.resolve({ data: {} })
    })
  })

  it('lets the user add a company with only its name and auto-discovers details on save', async () => {
    api.post.mockImplementation((url) => {
      if (url === '/companies') {
        return Promise.resolve({
          data: {
            id: 'c1',
            name: 'Razorpay',
            scrape_urls: ['https://boards.greenhouse.io/razorpay'],
            tier: 1,
            aliases: ['Razorpay India'],
          },
        })
      }
      return Promise.resolve({ data: {} })
    })

    render(
      <MemoryRouter>
        <Companies />
      </MemoryRouter>,
    )

    const addTrigger = await screen.findByText('+ Add company')
    fireEvent.click(addTrigger)

    const nameInput = screen.getByLabelText('Company name')
    fireEvent.change(nameInput, { target: { value: 'Razorpay' } })

    const submitBtn = screen.getByRole('button', { name: 'Add company' })
    fireEvent.click(submitBtn)

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/companies', expect.objectContaining({
        name: 'Razorpay',
        scrape_urls: [],
        auto_discover: true,
      }))
      expect(api.post).toHaveBeenCalledWith('/scrape/company/c1')
    })
  })

  it('previews fetched details when Fetch details is clicked before adding', async () => {
    api.post.mockImplementation((url) => {
      if (url === '/companies/lookup') {
        return Promise.resolve({
          data: {
            name: 'Swiggy',
            aliases: ['Swiggy India'],
            tier: 1,
            scrape_url: 'https://boards.greenhouse.io/swiggy',
            detected_ats: 'Greenhouse API',
            verified: true,
            selected_resume_ids: ['r1'],
          },
        })
      }
      if (url === '/companies') {
        return Promise.resolve({
          data: {
            id: 'c2',
            name: 'Swiggy',
            scrape_urls: ['https://boards.greenhouse.io/swiggy'],
          },
        })
      }
      return Promise.resolve({ data: {} })
    })

    render(
      <MemoryRouter>
        <Companies />
      </MemoryRouter>,
    )

    const addTrigger = await screen.findByText('+ Add company')
    fireEvent.click(addTrigger)

    fireEvent.change(screen.getByLabelText('Company name'), { target: { value: 'Swiggy' } })
    fireEvent.click(screen.getByRole('button', { name: 'Fetch details' }))

    await waitFor(() => {
      expect(screen.getByText('https://boards.greenhouse.io/swiggy')).toBeTruthy()
      expect(screen.getByText('Verified live Greenhouse board')).toBeTruthy()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Add company' }))

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/companies', expect.objectContaining({
        name: 'Swiggy',
        aliases: ['Swiggy India'],
        scrape_urls: ['https://boards.greenhouse.io/swiggy'],
        tier: 1,
        selected_resume_ids: ['r1'],
        auto_discover: false,
      }))
    })
  })
})
