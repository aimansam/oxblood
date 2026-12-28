import { cn } from '@/lib/utils';

export type Tone = 'success' | 'warning' | 'danger' | 'info' | 'neutral';

const TONES: Record<Tone, string> = {
  success: 'bg-success text-on-tone',
  warning: 'bg-warning text-black',
  danger: 'bg-danger text-on-tone',
  info: 'bg-info text-on-tone',
  neutral: 'bg-muted text-muted-foreground',
};

/** Drill status -> label and tone. Unknown statuses render neutral instead of breaking. */
export function drillStatusTone(status: string): { label: string; tone: Tone } {
  switch (status) {
    case 'active':
      return { label: 'Live', tone: 'success' };
    case 'scheduled':
      return { label: 'Scheduled', tone: 'warning' };
    case 'paused':
      return { label: 'Paused', tone: 'info' };
    case 'completed':
      return { label: 'Completed', tone: 'neutral' };
    case 'cancelled':
      return { label: 'Cancelled', tone: 'danger' };
    default:
      return { label: status || 'Unknown', tone: 'neutral' };
  }
}

export function StatusChip({ status }: { status: string }) {
  return <Chip {...drillStatusTone(status)} />;
}

export function Chip({ label, tone }: { label: string; tone: Tone }) {
  return <span className={cn('inline-flex shrink-0 items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold', TONES[tone])}>{label}</span>;
}
