import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Select } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { competitionApi, useMatchMode, useTeams } from '../competition/api';
import { participantName, teamsApi, useRoster } from '../teams/api';
import { Positions } from '../skills/Positions';
import { fillPositions, savePositions, usePositions } from '../skills/api';
import { ROW_BUTTON } from './NewPassword';
import { PlayerRow } from './PlayerRow';
import { candidateLabel } from './SideRoster';

/** The server's limit. */
const MAX_TEAM_NAME = 40;

/** The teams of a competition: members, captains, renaming, and the shared/separate range choice. */
export function TeamRoster({ drillId, scheduled, rosterEditable, live, full }: { drillId: number; scheduled: boolean; rosterEditable: boolean; live: boolean; full: boolean }) {
  const qc = useQueryClient();
  const teams = useTeams(drillId);
  const matchMode = useMatchMode(drillId).data ?? 'shared';
  const roster = useRoster(drillId);
  const positions = usePositions().data ?? [];
  const [pick, setPick] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [removingTeams, setRemovingTeams] = useState(false);

  const refresh = async () => {
    await Promise.all(['teams', 'roster', 'rounds', 'range-health'].map((key) => qc.invalidateQueries({ queryKey: [key, drillId] })));
  };
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true);
    try {
      await fn();
      if (ok) toast.success(ok);
      await refresh();
    } catch (e) {
      toast.error(errorText(e));
      await refresh().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  if (teams.isLoading || roster.isLoading) return <Skeleton className="h-48 w-full" />;
  const list = teams.data ?? [];
  if (list.length === 0) return null;

  const inTeam = new Set(list.flatMap((t) => t.members.map((m) => m.user_id)));
  const enrolledFree = (roster.data?.participants ?? []).filter((p) => !inTeam.has(p.user_id));
  const candidates = full ? [] : (roster.data?.candidates ?? []);
  const signedInAt = new Map((roster.data?.participants ?? []).map((p) => [p.user_id, p.last_login_at]));

  const addPlayer = (teamId: number) =>
    act(async () => {
      const value = pick[teamId];
      if (!value) return;
      const [kind, id] = value.split(':');
      const userId = Number(id);
      if (kind === 'new') {
        const candidate = candidates.find((c) => c.id === userId);
        await teamsApi.assign(drillId, userId, candidate?.role === 'blue' ? 'blue' : 'red', teamId);
      } else {
        await competitionApi.assign(drillId, teamId, userId);
      }
      setPick((s) => ({ ...s, [teamId]: '' }));
    }, 'Player added');

  /** Only where one is missing; what was chosen stays. */
  const fill = async () => {
    const { changed } = await fillPositions(drillId);
    toast.success(changed === 0 ? 'Everyone already has their positions' : `${changed} player${changed === 1 ? '' : 's'} got a position`);
  };

  return (
    <div className="space-y-4">
      {list.length >= 4 && list.length % 2 === 0 && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-semibold">Range</div>
              <p className="text-muted-foreground">
                {matchMode === 'separate'
                  ? `Each pair of teams plays on its own copy of the range (${list.length / 2} matches), so one team's flags and changes cannot help another match.`
                  : 'All teams share one range.'}
              </p>
            </div>
            <Select
              aria-label="Range layout"
              className="w-60"
              value={matchMode}
              disabled={busy || !scheduled}
              onChange={(e) => act(() => competitionApi.setMatchMode(drillId, e.target.value as 'shared' | 'separate'), 'Range layout saved')}
            >
              <option value="shared">One shared range</option>
              <option value="separate">One range per match</option>
            </Select>
          </CardContent>
        </Card>
      )}
      <p className="text-muted-foreground">
        {inTeam.size} of {list.reduce((n, t) => n + t.member_count, 0) + enrolledFree.length} enrolled players are in a team.
        {enrolledFree.length > 0 && ` Not in a team, so they cannot score: ${enrolledFree.map(participantName).join(', ')}.`}
      </p>
      {rosterEditable && inTeam.size > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="min-w-0 max-w-2xl flex-1 basis-72 text-muted-foreground">
            A position says which steps a player leads. It is a guide: everyone can still do every step, and it does not change the points. The captain is also the incident lead when the team plays Blue.
          </p>
          <Button variant="outline" disabled={busy} onClick={() => void act(fill)}>
            Fill in positions
          </Button>
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {list.map((team) => (
          <Card key={team.id}>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-full" style={{ background: team.color ?? 'currentColor' }} aria-hidden />
                <TeamName name={team.name} disabled={busy || !rosterEditable} onSave={(name) => act(() => competitionApi.renameTeam(drillId, team.id, name), 'Team renamed')} />
              </CardTitle>
              <span className="text-xs text-muted-foreground">
                {matchMode === 'separate' && <>Match {team.match_number} · </>}
                {team.member_count} player{team.member_count === 1 ? '' : 's'}
              </span>
            </CardHeader>
            <CardContent className="space-y-3">
              {team.members.length === 0 ? (
                <p className="text-muted-foreground">No players yet.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {team.members.map((m) => (
                    <PlayerRow
                      key={m.user_id}
                      userId={m.user_id}
                      username={m.sub ?? `User ${m.user_id}`}
                      lastLoginAt={signedInAt.get(m.user_id)}
                      editable={rosterEditable}
                      live={live}
                      busy={busy}
                      badge={team.captain_user_id === m.user_id && <span className="rounded border border-border px-1.5 text-xs uppercase text-muted-foreground">Captain</span>}
                      detail={
                        <Positions
                          name={m.sub ?? `User ${m.user_id}`}
                          captain={team.captain_user_id === m.user_id}
                          held={m.positions}
                          positions={positions}
                          editable={rosterEditable}
                          busy={busy}
                          onChange={(held) => void act(() => savePositions(drillId, team.id, m.user_id, held), `Position of ${m.sub} saved`)}
                        />
                      }
                      onRemove={() => void act(() => teamsApi.remove(drillId, m.user_id), 'Player removed from exercise')}
                    >
                      {team.captain_user_id !== m.user_id && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className={ROW_BUTTON}
                          aria-label={`Make ${m.sub} captain of ${team.name}`}
                          disabled={busy}
                          onClick={() => act(() => competitionApi.setCaptain(drillId, team.id, m.user_id), `${m.sub} is captain`)}
                        >
                          Make captain
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" className={ROW_BUTTON} aria-label={`Take ${m.sub} out of ${team.name}`} disabled={busy} onClick={() => act(() => competitionApi.unassign(drillId, team.id, m.user_id), 'Player removed from team')}>
                        Remove from team
                      </Button>
                    </PlayerRow>
                  ))}
                </ul>
              )}
              {rosterEditable && (
                <div className="flex gap-2">
                  <Select aria-label={`Add a player to ${team.name}`} value={pick[team.id] ?? ''} onChange={(e) => setPick((s) => ({ ...s, [team.id]: e.target.value }))}>
                    <option value="">{enrolledFree.length + candidates.length > 0 ? 'Add a player…' : full ? 'All seats are taken' : 'No other players'}</option>
                    {enrolledFree.map((p) => (
                      <option key={`e${p.user_id}`} value={`enrolled:${p.user_id}`}>
                        {p.username ?? p.sub ?? `User ${p.user_id}`}
                      </option>
                    ))}
                    {candidates.map((c) => (
                      <option key={`n${c.id}`} value={`new:${c.id}`}>
                        {candidateLabel(c)}, not enrolled yet
                      </option>
                    ))}
                  </Select>
                  <Button variant="outline" disabled={busy || !pick[team.id]} onClick={() => addPlayer(team.id)}>
                    Add
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
      {scheduled && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setRemovingTeams(true)}>
            Remove the teams
          </Button>
          <span className="text-xs text-muted-foreground">Goes back to plain Red against Blue.</span>
        </div>
      )}
      <ConfirmDialog
        open={removingTeams}
        title="Remove the teams?"
        description="The teams, their names and the round schedule are deleted. The players stay in the exercise, on Red or Blue."
        confirmLabel="Remove the teams"
        destructive
        onConfirm={() => {
          setRemovingTeams(false);
          void act(() => competitionApi.removeTeams(drillId), 'Teams removed');
        }}
        onCancel={() => setRemovingTeams(false)}
      />
    </div>
  );
}

function TeamName({ name, disabled, onSave }: { name: string; disabled: boolean; onSave: (name: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(name);
  if (!editing) {
    return (
      <button className="text-left hover:underline disabled:cursor-not-allowed disabled:no-underline disabled:opacity-70" title="Rename" disabled={disabled} onClick={() => { setValue(name); setEditing(true); }}>
        {name}
      </button>
    );
  }
  const finish = (save: boolean) => {
    setEditing(false);
    if (save && value.trim() && value.trim() !== name) onSave(value.trim());
  };
  return (
    <Input
      autoFocus
      aria-label="Team name"
      value={value}
      disabled={disabled}
      maxLength={MAX_TEAM_NAME}
      className="h-7 w-36"
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => finish(true)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') finish(true);
        if (e.key === 'Escape') finish(false);
      }}
    />
  );
}
