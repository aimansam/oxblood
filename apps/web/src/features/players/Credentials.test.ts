import { describe, expect, it } from 'vitest';
import { credentialsCsv, credentialsText, signInAddress } from './Credentials';

const handout = { exercise: 'Team cup', address: 'http://range.lan:5000/app/', teamName: (id: number | null) => (id === 1 ? 'Alpha' : '') };

describe('credentialsCsv', () => {
  it('writes a header and one row per player', () => {
    const csv = credentialsCsv([{ name: 'Ana Smith', username: 'ana.smith', password: 'abc123XYZ789', role: 'red', team_id: 1 }], handout);
    expect(csv.split('\n')).toEqual(['name,username,password,side,team,exercise,address', 'Ana Smith,ana.smith,abc123XYZ789,red,Alpha,Team cup,http://range.lan:5000/app/']);
  });
  it('neutralises spreadsheet formulas and quotes awkward text', () => {
    const csv = credentialsCsv([{ name: '=HYPERLINK("x")', username: 'u', password: 'p,q', role: 'blue', team_id: null }], handout);
    const row = csv.split('\n')[1];
    expect(row.startsWith(`"'=HYPERLINK(""x"")"`)).toBe(true); // a leading = is defused, quotes doubled
    expect(row).toContain('"p,q"'); // a comma keeps the cell whole
  });
});

it('copies what a player needs: where to sign in, and their team or side', () => {
  const player = { name: 'Ana', username: 'ana', password: 'pw' };
  expect(credentialsText([{ ...player, role: 'red', team_id: 1 }, { ...player, role: 'blue', team_id: null }], handout).split('\n')).toEqual(['Team cup\thttp://range.lan:5000/app/', 'Name\tUsername\tPassword\tPlace', 'Ana\tana\tpw\tAlpha', 'Ana\tana\tpw\tblue']);
});

it('does not hand out an address that only works on this computer', () => {
  expect(signInAddress(new URL('http://localhost:5000/app/players') as unknown as Location)).toBeNull();
  expect(signInAddress(new URL('http://127.0.0.1:5000/') as unknown as Location)).toBeNull();
  expect(signInAddress(new URL('https://range.lan/app/players') as unknown as Location)).toBe('https://range.lan/app/');
});
