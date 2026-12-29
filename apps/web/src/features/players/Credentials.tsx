import { Copy, Download } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import type { CreatedPlayer } from '../teams/api';

/** A spreadsheet treats a leading = + - @ as a formula; neutralise it so a pasted name cannot run one. */
const safeCell = (value: string) => {
  const text = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

/** What a player has to be told besides their own username and password. */
export interface Handout {
  exercise: string;
  /** Where players sign in; null when this browser uses an address that only works on this computer. */
  address: string | null;
  teamName: (teamId: number | null) => string;
}

export const signInAddress = ({ hostname, origin } = window.location): string | null => (/^(localhost|127\.|\[::1\])/.test(hostname) ? null : `${origin}/app/`);

export const credentialsCsv = (players: CreatedPlayer[], { exercise, address, teamName }: Handout) =>
  ['name,username,password,side,team,exercise,address', ...players.map((p) => [p.name, p.username, p.password, p.role, teamName(p.team_id), exercise, address ?? ''].map(safeCell).join(','))].join('\n');

export const credentialsText = (players: CreatedPlayer[], { exercise, address, teamName }: Handout) =>
  [[exercise, address].filter(Boolean).join('\t'), 'Name\tUsername\tPassword\tPlace', ...players.map((p) => [p.name, p.username, p.password, teamName(p.team_id) || p.role].join('\t'))].join('\n');

const fileName = (exercise: string) => `players-${exercise.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'exercise'}.csv`;

/** The accounts whose passwords were not put away with Done yet. They exist only in this tab. */
export function Credentials({ players, handout, onSaved, onDone }: { players: CreatedPlayer[]; handout: Handout; onSaved: () => void; onDone: () => void }) {
  const inTeams = players.some((p) => p.team_id !== null);
  const copyAll = async () => {
    try {
      await navigator.clipboard.writeText(credentialsText(players, handout));
      toast.success('Players and passwords copied');
      onSaved();
    } catch {
      toast.error('Copy failed. Select the table and copy it by hand.');
    }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob(['\ufeff', credentialsCsv(players, handout)], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName(handout.exercise);
    link.click();
    URL.revokeObjectURL(url);
    onSaved();
  };
  return (
    <div role="status" aria-label="New player accounts" className="space-y-3 rounded-md border border-success/40 bg-success/10 p-3">
      <div>
        <div className="font-medium text-success">{players.length} account{players.length === 1 ? '' : 's'} created and enrolled</div>
        <p className="text-xs text-muted-foreground">
          Copy or download the passwords now. They are gone once you press Done, sign out, or reload or close this page.
          {players.some((p) => p.must_change_password) && ' Each player is asked to choose their own password the first time they sign in.'}
        </p>
        <p className="mt-1 text-xs">
          {handout.address ? (
            <>
              Players sign in at <b className="select-all font-medium">{handout.address}</b>
            </>
          ) : (
            'You opened OxBlood with an address that only works on this computer. Give players the address of the server.'
          )}
        </p>
      </div>
      <div className="overflow-x-auto rounded border border-border bg-card">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Name</th>
              <th className="px-3">Username</th>
              <th className="px-3">Password</th>
              <th className="px-3">{inTeams ? 'Team' : 'Side'}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {players.map((p) => (
              <tr key={p.username}>
                <td className="px-3 py-1.5">{p.name}</td>
                <td className="px-3 font-mono">{p.username}</td>
                <td className="select-all px-3 font-mono">{p.password}</td>
                <td className="whitespace-nowrap px-3">{(inTeams && handout.teamName(p.team_id)) || <span className="capitalize">{p.role}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" onClick={copyAll}>
          <Copy className="h-4 w-4" /> Copy all
        </Button>
        <Button variant="outline" size="sm" onClick={download}>
          <Download className="h-4 w-4" /> Download CSV
        </Button>
        <Button size="sm" onClick={onDone}>
          Done
        </Button>
      </div>
    </div>
  );
}
