import { ArrowDown, ArrowUp } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Chip } from '@/components/StatusChip';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { type Machine, type Sort, type SortKey, findMachines, gigabytes, machineStatus, percent, sortMachines } from './api';

const COLUMNS: { key: SortKey; label: string; className?: string }[] = [
  { key: 'name', label: 'Machine' },
  { key: 'used_for', label: 'Used for', className: 'hidden md:table-cell' },
  { key: 'status', label: 'Status' },
  { key: 'cpu', label: 'Processor', className: 'hidden sm:table-cell' },
  { key: 'memory', label: 'Memory', className: 'hidden sm:table-cell' },
];

function UsedFor({ machine }: { machine: Machine }) {
  const use = machine.used_for;
  if (!use) return <span className="text-muted-foreground">Not used by OxBlood</span>;
  if (use.drill_id === null) return <span>{use.title} <span className="text-muted-foreground">(saved for the next exercise)</span></span>;
  return <Link className="underline underline-offset-2" to={`/exercises?drill=${use.drill_id}`}>{use.title}</Link>;
}

export function Machines({ machines, isAdmin }: { machines: Machine[]; isAdmin: boolean }) {
  const [all, setAll] = useState(false);
  const [text, setText] = useState('');
  const [sort, setSort] = useState<Sort>({ key: 'name', down: false });
  const inRange = machines.filter((m) => m.used_for);
  const scope = all ? machines : inRange;
  const shown = sortMachines(findMachines(scope, text), sort);
  const nodes = new Set(machines.map((m) => m.node).filter(Boolean)).size;

  return (
    <Card className="lg:col-span-2">
      <CardHeader className="flex-wrap">
        <CardTitle>Machines</CardTitle>
        <div className="flex w-full flex-wrap items-center gap-x-4 gap-y-2 sm:w-auto">
          {isAdmin && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show every machine on Proxmox
            </label>
          )}
          {scope.length > 0 && <Input type="search" aria-label="Search machines" placeholder="Search machines" className="w-full sm:w-56" value={text} onChange={(e) => setText(e.target.value)} />}
        </div>
      </CardHeader>
      <CardContent>
        {scope.length === 0 ? (
          <p className="text-muted-foreground">{all ? 'Proxmox has no machines.' : 'No range machines yet. They appear here once a scenario is installed or an exercise is prepared.'}</p>
        ) : shown.length === 0 ? (
          <p className="text-muted-foreground">No machine matches “{text}”.</p>
        ) : (
          <table className="w-full text-left">
            <thead className="text-sm text-muted-foreground">
              <tr>
                {COLUMNS.map((c) => {
                  const active = sort.key === c.key;
                  const Arrow = sort.down ? ArrowDown : ArrowUp;
                  return (
                    <th key={c.key} scope="col" aria-sort={active ? (sort.down ? 'descending' : 'ascending') : undefined} className={cn('py-2 pr-4 font-medium', c.className)}>
                      <button type="button" className="inline-flex items-center gap-1 hover:text-foreground" onClick={() => setSort({ key: c.key, down: active ? !sort.down : c.key === 'cpu' || c.key === 'memory' })}>
                        {c.label}
                        {active && <Arrow className="h-3.5 w-3.5" aria-hidden />}
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {shown.map((m) => {
                const on = m.status === 'running';
                const cpu = on && m.cpu !== null ? percent(m.cpu) : '–';
                const memory = on && m.memory_used !== null && m.memory_total ? `${gigabytes(m.memory_used)} of ${gigabytes(m.memory_total)}` : '–';
                return (
                  <tr key={m.vmid} className="align-top">
                    <td className="py-2.5 pr-4">
                      <span className="break-words font-medium [overflow-wrap:anywhere]">{m.name}</span>
                      <span className="block text-sm text-muted-foreground">
                        Number {m.vmid}
                        {m.container && ', container'}
                        {nodes > 1 && m.node && `, on ${m.node}`}
                      </span>
                      <span className="block text-sm md:hidden"><UsedFor machine={m} /></span>
                      {on && <span className="block text-sm text-muted-foreground sm:hidden">Processor {cpu}, memory {memory}</span>}
                    </td>
                    <td className="hidden py-2.5 pr-4 md:table-cell"><UsedFor machine={m} /></td>
                    <td className="py-2.5 pr-4"><Chip {...machineStatus(m.status)} /></td>
                    <td className="hidden py-2.5 pr-4 tabular-nums sm:table-cell">{cpu}</td>
                    <td className="hidden py-2.5 tabular-nums sm:table-cell">{memory}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
