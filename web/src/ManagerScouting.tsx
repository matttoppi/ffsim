import { useCallback, useEffect, useState } from 'react'
import { getManagerScouting, type ManagerHistoryProfile, type ManagerScoutingReport } from './api'

const POSITIONS = ['QB', 'RB', 'WR', 'TE', 'K', 'DEF'] as const
type Position = (typeof POSITIONS)[number]
type DistributionMode = 'first' | 'all'

const RB_SHAPE_LABEL: Record<string, string> = {
  zero_rb: 'Zero-RB',
  hero_rb: 'Hero-RB',
  heavy_rb: 'RB-heavy',
}

function topWeightedKey(weights: Record<string, number>): string | null {
  let best: string | null = null
  for (const [key, weight] of Object.entries(weights)) {
    if (best === null || weight > weights[best]) best = key
  }
  return best
}

function roundDistribution(
  history: ManagerHistoryProfile,
  position: Position,
  mode: DistributionMode,
): Array<[round: number, count: number]> {
  const counts = new Map<number, number>()
  if (mode === 'first') {
    for (const round of history.first_position_rounds[position] ?? []) {
      counts.set(round, (counts.get(round) ?? 0) + 1)
    }
  } else {
    for (const [round, picks] of Object.entries(history.position_picks_by_round)) {
      const count = picks[position]
      if (count) counts.set(Number(round), count)
    }
  }
  return [...counts].sort(([a], [b]) => a - b)
}

function RoundDistribution({
  history,
  position,
  mode,
}: {
  history: ManagerHistoryProfile
  position: Position
  mode: DistributionMode
}) {
  const rows = roundDistribution(history, position, mode)
  const total = rows.reduce((sum, [, count]) => sum + count, 0)
  const label = mode === 'first' ? `First ${position} round` : `All ${position} picks by round`
  if (total === 0) {
    return (
      <div>
        <dt>{label}</dt>
        <dd className="scout-dist-empty">No recorded {position} picks</dd>
      </div>
    )
  }
  const missing = mode === 'first' ? Math.max(0, history.draft_count - total) : 0
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        <p className="scout-dist-sample">
          {total} recorded {mode === 'first' ? 'drafts' : 'picks'}
          {total < 3 && ' · small sample'}
          {missing > 0 && ` · no ${position} recorded in ${missing} of ${history.draft_count} drafts`}
        </p>
        <ol className="scout-dist" aria-label={`${label} distribution`}>
          {rows.map(([round, count]) => (
            <li key={round}>
              <span className="scout-dist-round">R{round}</span>
              <span className="scout-dist-bar" aria-hidden="true">
                <span style={{ width: `${(count / total) * 100}%` }} />
              </span>
              <span className="scout-dist-value">
                {count}/{total} · {Math.round((count / total) * 100)}%
              </span>
            </li>
          ))}
        </ol>
      </dd>
    </div>
  )
}

export function ManagerScouting() {
  const [report, setReport] = useState<ManagerScoutingReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [position, setPosition] = useState<Position>('QB')
  const [mode, setMode] = useState<DistributionMode>('first')

  const load = useCallback(
    () =>
      getManagerScouting().then(
        (value) => {
          setReport(value)
          setError(null)
        },
        (cause) => {
          setError(cause instanceof Error ? cause.message : 'Manager scouting failed')
        },
      ),
    [],
  )

  useEffect(() => {
    void load()
  }, [load])

  if (error) {
    return (
      <section className="panel" aria-label="League scouting">
        <p className="eyebrow">League scouting</p>
        <p className="form-error" role="alert">{error}</p>
        <button type="button" className="button-ghost" onClick={() => void load()}>
          Retry
        </button>
      </section>
    )
  }
  if (!report) {
    return (
      <section className="panel" aria-label="League scouting">
        <p className="eyebrow">League scouting</p>
        <p className="controls-hint" role="status">Loading manager history…</p>
      </section>
    )
  }

  const context = report.target_context
  return (
    <section className="panel" aria-label="League scouting">
      <header className="scout-header">
        <div>
          <p className="eyebrow">League scouting</p>
          <h2>Manager draft history</h2>
        </div>
        <p className="scout-context">
          Target: {context.season} · {context.team_count}-team ·{' '}
          {context.scoring_type ?? 'unknown scoring'} ·{' '}
          {report.observation_count.toLocaleString()} historical picks
        </p>
      </header>
      <p className="scout-note">
        Descriptive history only — the live opponent model stays population-based;
        manager personalization is not decision-eligible.
      </p>
      <div className="scout-controls">
        <div className="projection-view-row">
          <span className="projection-view-label" id="scout-position-label">Position</span>
          <div className="projection-view-toggle" role="group" aria-labelledby="scout-position-label">
            {POSITIONS.map((option) => (
              <button
                key={option}
                type="button"
                className={option === position ? 'is-active' : undefined}
                aria-pressed={option === position}
                onClick={() => setPosition(option)}
              >
                {option}
              </button>
            ))}
          </div>
        </div>
        <div className="projection-view-row">
          <span className="projection-view-label" id="scout-mode-label">Rounds</span>
          <div className="projection-view-toggle" role="group" aria-labelledby="scout-mode-label">
            <button
              type="button"
              className={mode === 'first' ? 'is-active' : undefined}
              aria-pressed={mode === 'first'}
              onClick={() => setMode('first')}
            >
              First pick
            </button>
            <button
              type="button"
              className={mode === 'all' ? 'is-active' : undefined}
              aria-pressed={mode === 'all'}
              onClick={() => setMode('all')}
            >
              All picks
            </button>
          </div>
        </div>
      </div>
      <p className="scout-note">
        Round charts are raw, unweighted counts of recorded rounds only — not
        predictions. The history weight reflects context similarity and does not
        change the charts.
      </p>
      <div className="scout-grid">
        {report.managers.map((manager) => {
          const history = manager.history
          const starts = history?.four_round_starts
          const shape = starts && starts.sample_size > 0
            ? topWeightedKey(starts.weighted_rb_shape)
            : null
          return (
            <article className="scout-card" key={manager.roster_id ?? manager.display_name}>
              <header>
                <span className="scout-slot">
                  {manager.draft_slot != null ? `#${manager.draft_slot}` : '—'}
                </span>
                <div className="scout-name">
                  <strong>{manager.display_name}</strong>
                  {manager.team_name && <small>{manager.team_name}</small>}
                </div>
              </header>
              {history ? (
                <dl>
                  <div>
                    <dt>History depth</dt>
                    <dd>
                      {history.draft_count} drafts · {history.pick_count} picks ·
                      weight {history.weighted_draft_count.toFixed(1)}
                    </dd>
                  </div>
                  <RoundDistribution history={history} position={position} mode={mode} />
                  {starts && starts.sample_size > 0 && (
                    <div>
                      <dt>First four rounds</dt>
                      <dd>
                        {shape ? RB_SHAPE_LABEL[shape] ?? shape : '—'} starts ·
                        WR-heavy in {starts.wr_heavy}/{starts.sample_size}
                      </dd>
                    </div>
                  )}
                </dl>
              ) : (
                <p className="scout-empty">
                  No eligible draft history — the population model covers this manager.
                </p>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}
