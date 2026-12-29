export interface RosterTarget {
  id: number;
  name: string;
  side: 'red' | 'blue';
}

export interface RosterRow {
  name: string;
  side: 'red' | 'blue';
  teamId?: number;
  teamName?: string;
}

export interface ParsedRoster {
  rows: RosterRow[];
  errors: string[];
}

/**
 * One person per line. "Ana Smith" goes to the default target; "Ana Smith, Bravo" goes to team Bravo
 * (or, in an exercise without teams, "Ana Smith, blue" to the Blue side). A tab works like a comma, so a
 * column pasted from a spreadsheet works too.
 */
export function parseRoster(text: string, teams: RosterTarget[], fallback: { side: 'red' | 'blue'; teamId?: number }): ParsedRoster {
  const rows: RosterRow[] = [];
  const errors: string[] = [];
  const lines = text.split('\n');
  lines.forEach((raw, index) => {
    const line = raw.trim();
    if (!line) return;
    const split = line.search(/[,\t]/);
    const name = (split < 0 ? line : line.slice(0, split)).trim();
    const where = split < 0 ? '' : line.slice(split + 1).trim();
    if (!name) return errors.push(`Line ${index + 1}: a name is missing.`);
    if (!where) {
      const team = teams.find((t) => t.id === fallback.teamId);
      return rows.push({ name, side: fallback.side, teamId: fallback.teamId, teamName: team?.name });
    }
    const wanted = where.toLowerCase();
    const team = teams.find((t) => t.name.toLowerCase() === wanted);
    if (team) return rows.push({ name, side: team.side, teamId: team.id, teamName: team.name });
    if (teams.length === 0 && (wanted === 'red' || wanted === 'blue')) return rows.push({ name, side: wanted });
    errors.push(teams.length ? `Line ${index + 1}: there is no team called "${where}".` : `Line ${index + 1}: use red or blue after the comma.`);
  });
  return { rows, errors };
}

/** Rows grouped by where they go, in first-seen order, because the server takes one place per call. */
export function groupRoster(rows: RosterRow[]): { side: 'red' | 'blue'; teamId?: number; names: string[] }[] {
  const groups = new Map<string, { side: 'red' | 'blue'; teamId?: number; names: string[] }>();
  for (const row of rows) {
    const key = `${row.side}:${row.teamId ?? ''}`;
    const group = groups.get(key) ?? { side: row.side, teamId: row.teamId, names: [] };
    group.names.push(row.name);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** The username the server would give this name, so a second account for one person can be pointed out. */
export function usernameBase(name: string): string {
  return name
    .normalize('NFKD')
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, '')
    .normalize('NFC')
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, '.')
    .replace(/^\.+/, '')
    .slice(0, 24)
    .replace(/\.+$/, '');
}

/** People who are on the list twice or already have an account. Both are allowed (names repeat), so this only warns. */
export function sameNameWarnings(rows: RosterRow[], accounts: { sub: string; enrolled?: boolean }[]): string[] {
  const count = new Map<string, { name: string; times: number }>();
  for (const { name } of rows) {
    const base = usernameBase(name);
    if (base) count.set(base, { name: count.get(base)?.name ?? name, times: (count.get(base)?.times ?? 0) + 1 });
  }
  const warnings: string[] = [];
  for (const [base, { name, times }] of count) {
    if (times > 1) warnings.push(`${name} is on the list ${times} times and gets ${times} accounts.`);
    const existing = accounts.filter(({ sub }) => sub.toLowerCase().startsWith(base) && /^\d*$/.test(sub.slice(base.length)));
    const here = existing.filter((a) => a.enrolled);
    if (here.length > 0) warnings.push(`${name} may already be in this exercise, as ${here.map((a) => a.sub).join(', ')}.`);
    else if (existing.length > 0) warnings.push(`${name} may already have an account: ${existing.map((a) => a.sub).join(', ')}. To use it, take the name off this list and pick the account from the player list instead.`);
  }
  return warnings;
}
