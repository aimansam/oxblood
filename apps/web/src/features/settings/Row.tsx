import type { ReactNode } from 'react';

/** One line of a card: what it is on the left, the value on the right. */
export const Row = ({ k, v }: { k: string; v: ReactNode }) => (
  <div className="flex items-center justify-between gap-4 py-2">
    <span className="shrink-0 text-muted-foreground">{k}</span>
    <span className="min-w-0 text-right [overflow-wrap:anywhere]">{v}</span>
  </div>
);
