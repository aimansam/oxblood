import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ErrorNote } from '@/components/ErrorNote';
import { Chip } from '@/components/StatusChip';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import type { Infrastructure } from './api';

const linkClass = 'font-medium underline underline-offset-2';

/** A list that says what went wrong instead of looking empty. */
export function Section({ title, error, retry, empty, count, children, footer }: { title: string; error: string | null; retry?: () => void; empty: string; count: number; children: ReactNode; footer?: ReactNode }) {
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        {error && (retry ? <ErrorNote error={new Error(error)} onRetry={retry} /> : <p className="text-muted-foreground">{error}</p>)}
        {count > 0 ? <ul className="divide-y divide-border">{children}</ul> : !error && <p className="text-muted-foreground">{empty}</p>}
        {footer}
      </CardContent>
    </Card>
  );
}

export function Templates({ data, retry, isAdmin }: { data: Infrastructure; retry?: () => void; isAdmin: boolean }) {
  const { items, error } = data.templates;
  const missing = items.some((t) => t.present === false);
  return (
    <Section
      title="Machine templates"
      error={error}
      retry={retry}
      count={items.length}
      empty="No templates yet, and no installed scenario needs one."
      footer={missing && (isAdmin ? <p>To make the missing ones, press Finish install under <Link className={linkClass} to="/organizations">Organizations, Manage scenarios</Link>.</p> : <p>Ask an admin to make the missing ones.</p>)}
    >
      {items.map((t) => (
        <li key={t.name} className="flex items-start justify-between gap-3 py-2.5">
          <span className="min-w-0">
            <span className="block font-medium [overflow-wrap:anywhere]">{t.name}</span>
            <span className="block text-sm text-muted-foreground">{t.needed_by.length ? `Needed by ${t.needed_by.join(', ')}` : 'Not needed by an installed scenario'}</span>
          </span>
          <Presence present={t.present} />
        </li>
      ))}
    </Section>
  );
}

const Presence = ({ present }: { present: boolean | null }) =>
  present === null ? <Chip label="Not checked" tone="neutral" /> : present ? <Chip label="Ready" tone="success" /> : <Chip label="Missing" tone="danger" />;

/** `create` replaces the hint on where to create the missing ones, for the page where that is done. */
export function Networks({ data, retry, isAdmin, create }: { data: Infrastructure; retry?: () => void; isAdmin: boolean; create?: ReactNode }) {
  const { items, conflicts, error } = data.networks;
  const missing = items.some((n) => n.present === false);
  return (
    <Section
      title="Range networks"
      error={error}
      retry={retry}
      count={items.length}
      empty="No installed scenario needs a network."
      footer={
        <>
          {create ?? (missing && (isAdmin ? <p>Create the missing ones under <Link className={linkClass} to="/settings?tab=proxmox">Settings, Proxmox</Link>.</p> : <p>Ask an admin to create the missing ones.</p>))}
          {conflicts.length > 0 && (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger/10 px-4 py-3 text-danger">
              <b className="font-semibold">Scenarios clash over the same network.</b> Do not run them until their files are changed.
              <ul className="mt-1 list-disc pl-5">{conflicts.map((c) => <li key={c} className="break-words">{c}</li>)}</ul>
            </div>
          )}
        </>
      }
    >
      {items.map((n) => (
        <li key={n.name} className="flex items-start justify-between gap-3 py-2.5">
          <span>
            <span className="block font-medium">{n.used_by ?? 'Shared range network'}</span>
            <span className="block text-sm text-muted-foreground">Called {n.name} in Proxmox</span>
          </span>
          <Presence present={n.present} />
        </li>
      ))}
    </Section>
  );
}
