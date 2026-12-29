import { useQueryClient } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { Chip } from '@/components/StatusChip';
import { Button } from '@/components/ui/button';
import { csvName, downloadCsv } from '@/lib/csv';
import { WhoWorked } from '../skills/WhoWorked';
import { STATES } from '../skills/words';
import type { Report } from './api';
import { skillsCsv } from './summary';

export type Skills = NonNullable<Report['skills']>;
type Player = Skills['players'][number];
type Capture = Skills['captures'][number];

/** Which work skills the players showed, what to try next, and who worked on each flag. */
export function SkillsSection({ skills, drill }: { skills: Skills; drill: Report['drill'] }) {
  const columns = skills.trained.filter((t) => t.kind === 'skill');
  const suggests = skills.players.some((p) => p.next.length > 0);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0">
          {skills.missing.length === 0 ? 'Every skill of this exercise was shown by someone.' : <>Nobody showed: <b className="font-semibold">{skills.missing.join(', ')}</b>.</>}
        </p>
        <Button size="sm" variant="outline" className="print:hidden" disabled={skills.players.length === 0} onClick={() => downloadCsv(csvName('skills', drill.title), skillsCsv(skills))}>
          <Download className="h-4 w-4" aria-hidden /> Skills (CSV)
        </Button>
      </div>
      {skills.players.length > 0 && (
        <div className="panel overflow-x-auto rounded-lg print:overflow-visible">
          <table className="w-full text-left [&_td]:px-3 [&_td]:py-2 [&_td]:align-top [&_th]:px-3 [&_th]:py-3">
            <thead className="border-b border-border text-xs font-semibold text-muted-foreground">
              <tr>
                <th>Player</th>
                {columns.map((c) => (
                  <th key={c.code} title={c.code} className="min-w-[7rem]">
                    {c.label}
                  </th>
                ))}
                {suggests && <th className="min-w-[13rem]">Position to try next</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {skills.players.map((p) => (
                <PlayerRow key={`${p.team} ${p.user}`} player={p} columns={columns} suggests={suggests} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Captures drillId={drill.id} captures={skills.captures} />
      <p className="text-xs text-muted-foreground">Skills from the NICE Framework {skills.version} by NIST. They show what was practised, not how well. A dash means the player did not play that side.</p>
    </div>
  );
}

function PlayerRow({ player: p, columns, suggests }: { player: Player; columns: Skills['trained']; suggests: boolean }) {
  return (
    <tr>
      <td className="min-w-[9rem]">
        {p.user_id ? (
          <Link to={`/players/${p.user_id}/skills`} className="break-all font-medium underline-offset-2 hover:underline">
            {p.user}
          </Link>
        ) : (
          <span className="break-all font-medium">{p.user}</span>
        )}
        <span className="block text-xs text-muted-foreground">{[p.team, ...p.positions].filter(Boolean).join(' · ')}</span>
      </td>
      {columns.map(({ code }) => {
        const state = p.skills[code];
        return <td key={code}>{state ? <Chip label={STATES[state].theirs} tone={STATES[state].tone} /> : <span className="text-muted-foreground">—</span>}</td>;
      })}
      {suggests && (
        <td className="text-xs">
          {p.next.map((n) => (
            <span key={n.side} className="block">
              {n.side === 'red' ? 'Red' : 'Blue'}: <b className="font-semibold">{n.position}</b>. <span className="text-muted-foreground">{n.reason}</span>
            </span>
          ))}
        </td>
      )}
    </tr>
  );
}

function Captures({ drillId, captures }: { drillId: number; captures: Capture[] }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<string | null>(null);
  if (captures.length === 0) return null;
  return (
    <div className="space-y-2">
      <h3 className="font-semibold">Who worked on each flag</h3>
      <ul className="panel divide-y divide-border rounded-lg">
        {captures.map((c) => {
          const key = `${c.round_id} ${c.team_id} ${c.flag_id}`;
          const names = c.members.filter((m) => m.ticked).map((m) => m.name);
          return (
            <li key={key} className="px-4 py-2">
              <div className="flex flex-wrap items-center justify-between gap-x-4">
                <span className="min-w-0 break-words">
                  <span className="font-medium">{c.flag}</span>: {names.join(', ') || 'nobody'}
                  <span className="block text-xs text-muted-foreground">{[c.team, `round ${c.round}`, c.set_by ? `set by ${c.set_by}` : 'not confirmed, so this is who sent the flag'].join(' · ')}</span>
                </span>
                {editing !== key && c.members.length > 1 && (
                  <Button size="sm" variant="ghost" className="print:hidden" aria-label={`Change who worked on ${c.flag}, ${c.team}, round ${c.round}`} onClick={() => setEditing(key)}>
                    Change
                  </Button>
                )}
              </div>
              {editing === key && (
                <div className="py-2 print:hidden">
                  <WhoWorked
                    drillId={drillId}
                    capture={c}
                    cancel="Cancel"
                    onCancel={() => setEditing(null)}
                    onSaved={() => {
                      setEditing(null);
                      toast.success('Skill record changed');
                      void Promise.all([['quality', drillId], ['skills']].map((queryKey) => queryClient.invalidateQueries({ queryKey })));
                    }}
                  />
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
