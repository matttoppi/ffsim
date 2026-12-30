import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ManagerScouting } from './ManagerScouting'

const report = {
  model_status: { use: 'descriptive_only', decision_eligible: false },
  target_context: { season: 2026, scoring_type: 'ppr', team_count: 12 },
  observation_count: 2197,
  managers: [
    {
      user_id: 'u1',
      roster_id: 2,
      display_name: 'Chris',
      team_name: 'Team C',
      draft_slot: 3,
      history: {
        draft_count: 7,
        pick_count: 98,
        weighted_draft_count: 4.2,
        first_position_rounds: {
          QB: [2, 2, 10, 10, 10],
          TE: [8, 8, 8, 8, 9],
        },
        position_picks_by_round: {
          '2': { QB: 2 },
          '8': { TE: 4, WR: 1 },
          '9': { TE: 1 },
          '10': { QB: 3 },
          '12': { TE: 3 },
        },
        four_round_starts: {
          sample_size: 5,
          rb_shape: { heavy_rb: 3, hero_rb: 2 },
          wr_heavy: 2,
          sample_weight: 3.4,
          weighted_rb_shape: { heavy_rb: 2.2, hero_rb: 1.2 },
          weighted_wr_heavy: 1.4,
        },
        position_picks: { RB: 30, WR: 24, QB: 8 },
      },
    },
    {
      user_id: 'u2',
      roster_id: 1,
      display_name: 'Ryan',
      team_name: null,
      draft_slot: 7,
      history: null,
    },
  ],
}

function rowsOf(label: string) {
  return within(screen.getByRole('list', { name: `${label} distribution` }))
    .getAllByRole('listitem')
    .map((row) => row.textContent)
}

describe('ManagerScouting', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(() =>
      Promise.resolve(new Response(JSON.stringify(report), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })),
    ))
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  async function renderScouting() {
    await act(async () => {
      render(<ManagerScouting />)
    })
  }

  it('defaults to first QB rounds in numeric order over recorded first picks only', async () => {
    await renderScouting()

    expect(screen.getByText(/7 drafts · 98 picks · weight 4.2/)).toBeTruthy()
    expect(screen.getByText(/RB-heavy starts · WR-heavy in 2\/5/)).toBeTruthy()
    expect(screen.getByText(/5 recorded drafts · no QB recorded in 2 of 7 drafts/)).toBeTruthy()
    expect(rowsOf('First QB round')).toEqual(['R22/5 · 40%', 'R103/5 · 60%'])
    expect(screen.getByRole('button', { name: 'QB' }).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText(/not decision-eligible/)).toBeTruthy()
    expect(
      screen.getByText(/No eligible draft history — the population model covers this manager/),
    ).toBeTruthy()
  })

  it('switches every card to the selected position', async () => {
    await renderScouting()

    fireEvent.click(screen.getByRole('button', { name: 'TE' }))

    expect(screen.queryByRole('list', { name: 'First QB round distribution' })).toBeNull()
    expect(rowsOf('First TE round')).toEqual(['R84/5 · 80%', 'R91/5 · 20%'])
    expect(screen.getByText(/5 recorded drafts · no TE recorded in 2 of 7 drafts/)).toBeTruthy()
  })

  it('counts all picks in a round, not only first selections', async () => {
    await renderScouting()

    fireEvent.click(screen.getByRole('button', { name: 'TE' }))
    fireEvent.click(screen.getByRole('button', { name: 'All picks' }))

    expect(screen.getByText('8 recorded picks')).toBeTruthy()
    expect(rowsOf('All TE picks by round')).toEqual([
      'R84/8 · 50%',
      'R91/8 · 13%',
      'R123/8 · 38%',
    ])
  })

  it('reports positions with no recorded picks without a chart', async () => {
    await renderScouting()

    fireEvent.click(screen.getByRole('button', { name: 'K' }))

    expect(screen.getByText('No recorded K picks')).toBeTruthy()
    expect(screen.queryByRole('list', { name: /distribution/ })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'All picks' }))

    expect(screen.getByText('No recorded K picks')).toBeTruthy()
  })
})
