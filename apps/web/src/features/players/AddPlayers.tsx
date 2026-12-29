import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Select, Textarea } from '@/components/ui/field';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { teamsApi } from '../teams/api';
import { playersQuery } from './allPlayers';
import { Credentials, signInAddress } from './Credentials';
import { newPasswords, useNewPasswordsOf } from './newPasswords';
import { parseRoster, sameNameWarnings } from './parseRoster';
import { addTestPlayers } from './testPlayers';

export interface TeamTarget {
  id: number;
  name: string;
  members: number;
  side: 'red' | 'blue';
}

interface Props {
  drillId: number;
  /** The exercise's title, for the list handed to players. */
  title: string;
  teams: TeamTarget[];
  maxParticipants: number;
  enrolled: number;
  /** The exercise keeps its accounts after cleanup instead of deleting them. */
  accountsKept: boolean;
  onClose?: () => void;
}

/** Getting people in: a pasted list of names (accounts with generated passwords), or test accounts for a dry run. */
export function AddPlayers({ drillId, title, teams, maxParticipants, enrolled, accountsKept, onClose }: Props) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [chosen, setTarget] = useState<string | null>(null);
  // Until the operator picks one, the first team (or Red when there are no teams). Teams may load after this mounts.
  const target = chosen ?? (teams.length ? `team:${teams[0].id}` : 'side:red');
  const [names, setNames] = useState('');
  const created = useNewPasswordsOf(drillId).players;
  const everyone = useQuery(playersQuery).data ?? [];

  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: ['roster', drillId] }), qc.invalidateQueries({ queryKey: ['teams', drillId] }), qc.invalidateQueries({ queryKey: ['range-health', drillId] }), qc.invalidateQueries({ queryKey: ['players'] })]);
  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
      await refresh();
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const fallback = (() => {
    if (target.startsWith('team:')) {
      const team = teams.find((t) => t.id === Number(target.slice(5)));
      if (team) return { side: team.side, teamId: team.id };
    }
    return { side: target === 'side:blue' ? ('blue' as const) : ('red' as const), teamId: undefined };
  })();
  const parsed = parseRoster(names, teams, fallback);
  const free = Math.max(0, maxParticipants - enrolled);
  const tooMany = parsed.rows.length > free;
  const warnings = sameNameWarnings(parsed.rows, everyone.map((p) => ({ sub: p.sub, enrolled: p.exercises.some((e) => e.drill_id === drillId) })));
  const perTeam = teams.map((t) => ({ name: t.name, count: parsed.rows.filter((r) => r.teamId === t.id).length })).filter((t) => t.count > 0);

  const create = () =>
    act(async () => {
      const made = (
        await teamsApi.bulkCreate(drillId, {
          rows: parsed.rows.map((r) => ({ name: r.name, side: r.side, team_id: r.teamId ?? null })),
        })
      ).players;
      newPasswords.add(drillId, made);
      setNames('');
    });

  return (
    <Card className="mb-4">
      <CardHeader>
        <CardTitle>Add players</CardTitle>
        {onClose && (
          <Button size="sm" variant="ghost" onClick={onClose}>
            Close
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {free === 0 && (
          <p role="status" className="mb-4 rounded-md border border-warning bg-warning/10 px-3 py-2">
            {maxParticipants === 1 ? 'The only seat is' : `All ${maxParticipants} seats are`} taken. To add more people, give the exercise more seats on the Exercises page.
          </p>
        )}
        <Tabs defaultValue="names">
          <TabsList className="mb-4">
            <TabsTrigger value="names">Paste names</TabsTrigger>
            <TabsTrigger value="test">Test players</TabsTrigger>
          </TabsList>

          <TabsContent value="names" className="space-y-3">
            <p className="text-muted-foreground">
              One name per line. Each person gets an account and a password for you to hand over. <b className="font-medium">They choose their own password the first time they sign in</b>.
              {teams.length > 0 ? ' Put a team after a comma to place people, like "Ana Smith, Bravo".' : ' Put red or blue after a comma to choose a side, like "Ana Smith, blue".'}
            </p>
            <label className="block space-y-1">
              <span className="block text-xs text-muted-foreground">{teams.length > 0 ? 'Names without a team go to' : 'Names without a side go to'}</span>
              <Select aria-label="Add to" value={target} onChange={(e) => setTarget(e.target.value)} className="w-60">
                {teams.length > 0 ? (
                  teams.map((t) => (
                    <option key={t.id} value={`team:${t.id}`}>
                      {t.name} ({t.side})
                    </option>
                  ))
                ) : (
                  <>
                    <option value="side:red">Red team</option>
                    <option value="side:blue">Blue team</option>
                  </>
                )}
              </Select>
            </label>
            <Textarea aria-label="Player names" rows={8} value={names} placeholder={teams.length ? 'Ana Smith, Alpha\nBen Lee, Alpha\nCara Jones, Bravo' : 'Ana Smith\nBen Lee, blue\nCara Jones'} onChange={(e) => setNames(e.target.value)} />
            {parsed.errors.length > 0 && (
              <ul role="alert" className="space-y-0.5 text-xs text-danger">
                {parsed.errors.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            )}
            {parsed.rows.length > 0 && (
              <p className={tooMany ? 'text-xs text-danger' : 'text-xs text-muted-foreground'} aria-live="polite">
                {parsed.rows.length} player{parsed.rows.length === 1 ? '' : 's'}
                {perTeam.length > 0 && ` (${perTeam.map((t) => `${t.name} ${t.count}`).join(', ')})`}
                {tooMany ? `. Only ${free} seat${free === 1 ? '' : 's'} left.` : ''}
              </p>
            )}
            {warnings.length > 0 && (
              <ul aria-label="Check these names" className="space-y-1 rounded-md border border-warning bg-warning/10 px-3 py-2 text-xs">
                {warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            )}
            <Button disabled={busy || parsed.rows.length === 0 || parsed.errors.length > 0 || tooMany} onClick={create}>
              Create {parsed.rows.length || ''} account{parsed.rows.length === 1 ? '' : 's'}
            </Button>
          </TabsContent>

          <TabsContent value="test" className="space-y-3">
            <p className="text-muted-foreground">For a dry run: one Red and one Blue test account, enrolled now{teams.length > 0 ? ' in the two teams with the fewest players that play each other' : ''}. Each click adds another pair. They keep the password shown, and {accountsKept ? 'stay after the range is cleaned up; an admin can disable them in Settings.' : 'are deleted when the range is cleaned up.'}</p>
            <Button
              disabled={busy || free < 2}
              onClick={() =>
                act(async () => {
                  newPasswords.add(drillId, await addTestPlayers(drillId));
                })
              }
            >
              Add test players
            </Button>
          </TabsContent>
        </Tabs>
        {created.length > 0 && (
          <div className="mt-4">
            <Credentials
              players={created}
              handout={{ exercise: title, address: signInAddress(), teamName: (id) => teams.find((t) => t.id === id)?.name ?? '' }}
              onSaved={() => newPasswords.markSaved(drillId)}
              onDone={() => newPasswords.done(drillId)}
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
