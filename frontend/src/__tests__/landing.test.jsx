import React from 'react'
import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import Landing from '../screens/Landing'

describe('Landing screen', () => {
  it('renders hero, how-it-works, features, kanban, analytics, and dark CTA', () => {
    render(
      <MemoryRouter>
        <Landing />
      </MemoryRouter>,
    )

    expect(
      screen.getByText(/Your intelligent command center for finding, evaluating, and landing your next job\./i),
    ).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'How it works' })).toBeTruthy()
    expect(screen.getByText('1. Collect roles automatically')).toBeTruthy()
    expect(screen.getByText('2. Score resume fit')).toBeTruthy()
    expect(screen.getByText('3. Tailor and track')).toBeTruthy()
    expect(screen.getByText('AI Compatibility Scoring')).toBeTruthy()
    expect(screen.getByText('Strong Match')).toBeTruthy()
    expect(screen.getByText('Resume Tailoring & Cover Letter Editor')).toBeTruthy()
    expect(screen.getByText('Ready for your next role?')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Get started free' }).getAttribute('href')).toBe('/feed')
  })

  it('switches hero preview job details and toggles tailored diff', () => {
    render(
      <MemoryRouter>
        <Landing />
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole('button', { name: /AI Product Lead/i }))
    expect(screen.getByText(/Shape enterprise voice and multilingual model tooling/i)).toBeTruthy()

    const toggleBtn = screen.getByRole('button', { name: /Preview original/i })
    fireEvent.click(toggleBtn)
    expect(screen.getByRole('button', { name: /Apply tailored rewrite/i })).toBeTruthy()
  })
})
