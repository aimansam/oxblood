import { ArrowLeft, Download, Printer } from 'lucide-react';
import { type ReactNode, useEffect } from 'react';
import { Link, useParams } from 'react-router-dom';
import { EmptyState } from '@/components/EmptyState';
import { ErrorNote } from '@/components/ErrorNote';
import { PageHeader } from '@/components/PageHeader';
import { RankBadge } from '@/components/RankBadge';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { csvName, downloadCsv } from '@/lib/csv';
import { NoRank, ScoreboardView } from '../competition/ScoreboardView';
import { SIDES, SideCards } from '../scoreboard/PlayersBoard';
import { BlueSection } from './BlueSection';
import { SkillsSection } from './SkillsSection';
import { type Report, isFinished, notFound, useReport } from './api';
import { count, durationText, format, headline, momentTime, percent, period, resultsCsv } from './summary';

type Flag = Report['flags'][number];
type Moment = Report['moments'][number];

/** The report of one exercise. Also made to be printed, see the print rules in index.css. */
export function ReportDetail() {
  const { id } = useParams();
  return (
    <>
      <Link to="/reports" className="mb-4 inline-flex items-center gap-1 text-muted-foreground hover:text-foreground print:hidden">
        <ArrowLeft className="h-4 w-4" aria-hidden /> Reports
      </Link>
      {Number(id) > 0 ? <Loaded key={id} drillId={Number(id)} /> : <NotFound />}
    </>
  );
}

const NotFound = () => (
  <>
    <PageHeader title="Report" />
    <EmptyState title="This report was not found" hint="The exercise may have been deleted." />
  </>
);

function Loaded({ drillId }: { drillId: number }) {
  const { data, error, refetch } = useReport(drillId);
  if (!data) {
    if (notFound(error)) return <NotFound />;
    return (
      <>
        <PageHeader title="Report" />
        {error ? <ErrorNote title="The report could not be loaded." error={error} onRetry={() => void refetch()} /> : <Skeleton className="h-64 w-full" />}
      </>
    );
  }
  return (
    <>
      {error && !notFound(error) && (
        <div className="mb-4 print:hidden">
          <ErrorNote title="Could not refresh this report." error={error} onRetry={() => void refetch()} />
        </div>
      )}
      {isFinished(data.drill.status) && data.drill.started_at ? <Played report={data} /> : <NothingYet drill={data.drill} />}
    </>
  );
}

/** Points are left out on purpose: they may be frozen for the players, and this is no live page. */
function NothingYet({ drill }: { drill: Report['drill'] }) {
  const live = drill.status === 'active' || drill.status === 'paused';
  const cancelled = drill.status === 'cancelled';
  return (
    <>
      <PageHeader title={drill.title} description={[format(drill.type), drill.organization].filter(Boolean).join(' · ')} />
      <EmptyState
        title={live ? 'This exercise is still running' : cancelled ? 'This exercise was cancelled before it started' : 'This exercise has not started yet'}
        hint={cancelled ? 'So there is nothing to report.' : 'Its report is ready once it is stopped.'}
        action={
          !cancelled && (
            <div className="flex flex-wrap justify-center gap-2">
              {live && (
                <Button variant="outline" asChild>
                  <Link to={`/scoreboard?drill=${drill.id}`}>Scoreboard</Link>
                </Button>
              )}
              <Button variant="outline" asChild>
                <Link to={live ? `/live/${drill.id}` : '/exercises'}>{live ? 'Live range' : 'Exercises'}</Link>
              </Button>
            </div>
          )
        }
      />
    </>
  );
}

function Played({ report }: { report: Report }) {
  const { drill, board, sides, flags, moments, observations, skills } = report;
  // Also the name a browser gives the PDF.
  useEffect(() => {
    const before = document.title;
    document.title = `${drill.title} report`;
    return () => {
      document.title = before;
    };
  }, [drill.title]);

  return (
    <>
      <PageHeader
        title={drill.title}
        description={[format(drill.type), drill.organization, period(drill.started_at, drill.ended_at)].filter(Boolean).join(' · ')}
        actions={
          <div className="flex flex-wrap gap-2 print:hidden">
            <Button onClick={() => window.print()}>
              <Printer className="h-4 w-4" aria-hidden /> Print or save as PDF
            </Button>
            <Button variant="outline" disabled={report.players.length === 0} onClick={() => downloadCsv(csvName('results', drill.title), resultsCsv(report))}>
              <Download className="h-4 w-4" aria-hidden /> Results (CSV)
            </Button>
          </div>
        }
      />
      <div className="space-y-8">
        <Summary report={report} />
        <Section title="Result">
          {board ? <ScoreboardView board={{ ...board, players: [] }} /> : sides && <SideCards sides={sides} />}
          {report.team_scorecards.length > 0 && <TeamTable report={report} />}
        </Section>
        <Section title="Players">{report.players.length === 0 ? <p className="text-muted-foreground">Nobody took part.</p> : <PlayerTable report={report} />}</Section>
        {skills && (
          <Section title="Skills">
            <SkillsSection skills={skills} drill={drill} />
          </Section>
        )}
        <Section title="What stands out">
          {observations.length === 0 ? (
            <p className="text-muted-foreground">Nothing unusual.</p>
          ) : (
            <ul className="list-disc space-y-1 pl-5">
              {observations.map((note) => (
                <li key={note} className="break-words">
                  {note}
                </li>
              ))}
            </ul>
          )}
        </Section>
        {flags.length > 0 && (
          <Section title="Flags">
            <FlagTable flags={flags} />
          </Section>
        )}
        {!!report.blue?.length && (
          <Section title="Blue's work">
            <BlueSection rounds={report.blue} />
          </Section>
        )}
        <Section title="Key moments">
          {moments.length === 0 ? (
            <p className="text-muted-foreground">Nothing was recorded.</p>
          ) : (
            <ol className="panel divide-y divide-border rounded-lg">
              {moments.map((m, i) => (
                <MomentRow key={i} moment={m} day={drill.started_at} />
              ))}
            </ol>
          )}
        </Section>
      </div>
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-3">
      <h2 className="text-lg font-bold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function Summary({ report: { drill, result, flags, rounds, players: everyone, referee_actions } }: { report: Report }) {
  const captured = flags.filter((f) => f.captures.length > 0).length;
  const played = rounds.filter((r) => r.status !== 'pending').length;
  const changes = Object.values(referee_actions).reduce((sum, n) => sum + n, 0);
  const tiles = [
    { label: 'Time played', value: durationText(drill.duration_s), more: [drill.planned_minutes && `${durationText(drill.planned_minutes * 60)} planned`, drill.paused_s ? `paused for ${durationText(drill.paused_s)}` : ''] },
    { label: 'Players', value: everyone.length, more: [`${everyone.filter((p) => p.points > 0).length} scored`] },
    { label: 'Flags captured', value: `${captured} of ${flags.length}`, more: [] },
    ...(rounds.length ? [{ label: 'Rounds', value: played === rounds.length ? played : `${played} of ${rounds.length}`, more: [changes ? count(changes, 'operator change') : ''] }] : []),
  ];
  return (
    <div className="panel space-y-4 rounded-lg p-5">
      <p className="break-words text-2xl font-extrabold tracking-tight">{headline(result)}</p>
      {drill.status === 'cancelled' && <p>The exercise was cancelled, so this is not a final result.</p>}
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {tiles.map((t) => (
          <div key={t.label}>
            <dt className="hud-label">{t.label}</dt>
            <dd className="text-xl font-bold tabular-nums">{t.value}</dd>
            <dd className="text-xs text-muted-foreground">{t.more.filter(Boolean).join(', ')}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** The first column is the name; numbers are on the right. Wide tables scroll on a phone. */
function Table({ head, children }: { head: { label: string; title?: string; left?: boolean }[]; children: ReactNode }) {
  return (
    <div className="panel overflow-x-auto rounded-lg print:overflow-visible">
      <table className="w-full text-left [&_td]:px-3 [&_td]:py-2 [&_th]:px-3 [&_th]:py-3">
        <thead className="border-b border-border text-xs font-semibold text-muted-foreground">
          <tr>
            {head.map((h) => (
              <th key={h.label} title={h.title} className={h.left ? '' : 'text-right'}>
                {h.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">{children}</tbody>
      </table>
    </div>
  );
}

const Num = ({ children, strong }: { children: ReactNode; strong?: boolean }) => <td className={`whitespace-nowrap text-right tabular-nums ${strong ? 'font-bold' : 'text-muted-foreground'}`}>{children}</td>;

const EFFORT = [{ label: 'Flags' }, { label: 'First', title: 'Flags they captured before anyone else' }, { label: 'Wrong guesses' }, { label: 'Accuracy', title: 'Correct answers out of all they sent' }];

function TeamTable({ report }: { report: Report }) {
  return (
    <Table head={[{ label: 'Team', left: true }, { label: 'As Red' }, { label: 'As Blue' }, ...EFFORT, { label: 'Time to a flag', title: 'Half of their flags were captured within this time of the round' }]}>
      {report.team_scorecards.map((t) => (
        <tr key={t.team_id}>
          <td className="break-words font-medium">{t.name}</td>
          <Num>{t.red_points}</Num>
          <Num>{t.blue_points}</Num>
          <Num>{t.flags}</Num>
          <Num>{t.first_bloods}</Num>
          <Num>{t.wrong_attempts}</Num>
          <Num>{percent(t.accuracy)}</Num>
          <Num>{durationText(t.median_capture_s)}</Num>
        </tr>
      ))}
    </Table>
  );
}

function PlayerTable({ report }: { report: Report }) {
  const teams = report.board !== null && report.board !== undefined;
  return (
    <Table head={[...(teams ? [] : [{ label: 'Rank', left: true }]), { label: 'Player', left: true }, { label: teams ? 'Team' : 'Side', left: true }, { label: 'Points' }, ...EFFORT]}>
      {report.players.map((p) => (
        <tr key={p.user}>
          {!teams && <td>{p.rank && (p.points || p.flags) ? <RankBadge rank={p.rank} /> : <NoRank />}</td>}
          <td className="min-w-[8rem] break-all font-medium">{p.user}</td>
          <td>{teams ? (p.team ?? 'No team') : <Side side={p.side} />}</td>
          <Num strong>{p.points}</Num>
          <Num>{p.flags}</Num>
          <Num>{p.first_bloods}</Num>
          <Num>{p.wrong_attempts}</Num>
          <Num>{percent(p.accuracy)}</Num>
        </tr>
      ))}
    </Table>
  );
}

function Side({ side }: { side: string | null | undefined }) {
  return side === 'red' || side === 'blue' ? <Chip label={SIDES[side].label} tone={SIDES[side].tone} /> : null;
}

function FlagTable({ flags }: { flags: Flag[] }) {
  return (
    <Table head={[{ label: 'Flag', left: true }, { label: 'Captured by', left: true }, { label: 'Points' }]}>
      {flags.map((f) => (
        <tr key={f.flag_id}>
          <td className="align-top">
            <span className="mr-2 break-words font-medium">{f.name}</span>
            <Side side={f.side} />
          </td>
          <td>
            {f.captures.length === 0 ? (
              <span className="text-muted-foreground">Nobody</span>
            ) : (
              <ul className="space-y-1">
                {f.captures.map((c, i) => (
                  <li key={i}>
                    {[c.who, c.team].filter(Boolean).join(', ') || 'Unknown player'}{' '}
                    <span className="text-xs text-muted-foreground">{[c.round && `round ${c.round}`, c.after_s != null && `after ${durationText(c.after_s)}`, c.first && 'first'].filter(Boolean).join(', ')}</span>
                  </li>
                ))}
              </ul>
            )}
          </td>
          <Num>{f.points}</Num>
        </tr>
      ))}
    </Table>
  );
}

function MomentRow({ moment: m, day }: { moment: Moment; day: string | null | undefined }) {
  const by = [m.who, m.team].filter(Boolean).join(', ');
  return (
    <li className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-4 py-2">
      <span className="w-full shrink-0 text-xs tabular-nums text-muted-foreground sm:w-44">
        {momentTime(m.at, day)}
        {m.played_s != null && m.played_s > 0 && ` · ${durationText(m.played_s)} in`}
      </span>
      <span className="min-w-0 flex-1 break-words">
        <span className={m.kind === 'flag' ? 'font-medium' : ''}>{m.text}</span> {m.kind === 'flag' && <Side side={m.side} />}
        {(by || m.first) && <span className="block text-xs text-muted-foreground">{[by && (m.points != null && m.kind === 'referee' && m.who && m.team ? `for ${m.team}, by ${m.who}` : by), m.first && 'first to capture it'].filter(Boolean).join(' · ')}</span>}
      </span>
      {m.points != null && <span className="font-semibold tabular-nums">{m.points > 0 ? `+${m.points}` : m.points}</span>}
    </li>
  );
}
