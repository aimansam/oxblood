type Cell = string | number | null | undefined;

/** A spreadsheet treats a leading = + - @ as a formula; neutralise it so a pasted name cannot run one. */
const safeCell = (value: Cell) => {
  if (typeof value === 'number') return String(value);
  const raw = value ?? '';
  const text = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

export const csvText = (header: string[], rows: Cell[][]) => [header, ...rows].map((row) => row.map(safeCell).join(',')).join('\n');

/** "players-national-cyber-cup.csv" */
export const csvName = (kind: string, title: string) => `${kind}-${title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'exercise'}.csv`;

export function downloadCsv(name: string, text: string) {
  const url = URL.createObjectURL(new Blob(['\ufeff', text], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
