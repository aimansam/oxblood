import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

export interface StoryEvent {
  id: number;
  kind: string;
  title: string;
  /** The title in the words the rest of the app uses. */
  text?: string;
  detail: string | null;
  side: string | null;
  actor: string | null;
  created_at: string | null;
}

/** More than fit a normal exercise; the server returns the latest. */
const SHOWN = 200;
const KIND: Record<string, string> = { lifecycle: 'Range', roster: 'Players', round: 'Round', 'first-blood': 'First blood' };

/** The recorded events of the exercise, newest at the bottom, with a replay that walks the map through them. */
export function StoryFeed({ drillId, roles, onFocusRole, onNoMatch }: { drillId: number; roles: string[]; onFocusRole: (role: string) => void; onNoMatch: () => void }) {
  const query = useQuery({
    queryKey: ['timeline', drillId],
    refetchInterval: 12_000,
    queryFn: async () => (await http.get<{ events: StoryEvent[] }>(`/api/v2/drills/${drillId}/timeline?limit=${SHOWN}`)).events,
  });
  const events = [...(query.data ?? [])].sort((a, b) => new Date(a.created_at ?? 0).getTime() - new Date(b.created_at ?? 0).getTime());
  // By id: new events push the oldest out of the list, so places in it shift.
  const [active, setActive] = useState<number | null>(null);
  const [speed, setSpeed] = useState(1);
  const [playing, setPlaying] = useState(false);
  const [replay, setReplay] = useState(false); // stopped half way, so it can go on from there

  // Keep the newest event in view, unless someone scrolled up to read.
  const log = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const newest = events[events.length - 1]?.id;
  useEffect(() => {
    if (log.current && atEnd.current) log.current.scrollTop = log.current.scrollHeight;
  }, [newest]);

  const select = (index: number) => {
    const event = events[index];
    if (!event) return;
    setActive(event.id);
    const text = [event.title, event.detail, event.actor].filter(Boolean).join(' ').toLowerCase();
    const role = roles.find((r) => text.includes(r.toLowerCase()) || text.includes(r.toLowerCase().replace(/_/g, ' ')));
    if (role) onFocusRole(role);
    else onNoMatch();
  };
  // Keep the timer pointing at the latest select() without restarting it on every render.
  const selectRef = useRef(select);
  useEffect(() => {
    selectRef.current = select;
  });

  useEffect(() => {
    if (!playing) return;
    let i = replay ? events.findIndex((e) => e.id === active) + 1 : 0;
    const step = () => {
      selectRef.current(i);
      log.current?.children[i]?.scrollIntoView?.({ block: 'nearest' });
      i += 1;
      const more = i < events.length;
      setReplay(more);
      if (!more) setPlaying(false);
    };
    step();
    const timer = setInterval(step, 2400 / speed);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, speed]);

  return (
    <section aria-label="Story feed" className="max-h-[36vh] shrink-0 overflow-hidden border-t border-border bg-card">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2">
        <div>
          <strong>Story feed</strong>
          {events.length >= SHOWN && <span className="ml-2 text-xs text-muted-foreground">the latest {SHOWN} events</span>}
        </div>
        <div className="flex items-center gap-2">
          <div role="group" aria-label="Replay speed" className="flex overflow-hidden rounded border border-border">
            {[1, 2, 4].map((s) => (
              <button key={s} type="button" aria-pressed={speed === s} className={cn('px-2 py-1 text-xs', speed === s ? 'bg-primary text-primary-foreground' : 'hover:bg-muted')} onClick={() => setSpeed(s)}>
                {s}x
              </button>
            ))}
          </div>
          <Button size="sm" variant="outline" onClick={() => void query.refetch()}>
            Refresh
          </Button>
          <Button
            size="sm"
            onClick={() => {
              if (!events.length) return void query.refetch();
              setPlaying((p) => !p);
            }}
          >
            {playing ? 'Pause story' : replay ? 'Continue story' : 'Replay story'}
          </Button>
        </div>
      </header>
      <div
        ref={log}
        role="log"
        aria-live="polite"
        className="max-h-[26vh] overflow-auto"
        onScroll={(e) => {
          const el = e.currentTarget;
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
        }}
      >
        {query.isLoading ? (
          <p className="p-3 text-muted-foreground">Loading the events…</p>
        ) : query.isError ? (
          <p className="p-3 text-muted-foreground">The events could not be loaded. Trying again.</p>
        ) : events.length === 0 ? (
          <p className="p-3 text-muted-foreground">No recorded events yet. The feed fills as the exercise progresses.</p>
        ) : (
          events.map((event, index) => {
            const side = ['red', 'blue'].includes(String(event.side).toLowerCase()) ? String(event.side).toLowerCase() : 'range';
            return (
              <button
                key={event.id}
                type="button"
                aria-current={active === event.id}
                className={cn('flex w-full items-start gap-3 border-b border-border px-3 py-2 text-left hover:bg-muted', active === event.id && 'bg-muted')}
                onClick={() => {
                  setPlaying(false);
                  setReplay(index + 1 < events.length);
                  select(index);
                }}
              >
                <time className="tabular-nums text-xs text-muted-foreground">{event.created_at ? new Date(event.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '--:--:--'}</time>
                <span className={cn('text-xs font-semibold capitalize', side === 'red' ? 'text-danger' : side === 'blue' ? 'text-info' : 'text-muted-foreground')}>{event.side || KIND[event.kind] || event.kind}</span>
                <span className="min-w-0">
                  <b className="block truncate font-medium">{event.kind === 'note' ? event.title : event.text || event.title}</b>
                  <small className="block truncate text-muted-foreground">{event.detail || event.actor || ''}</small>
                </span>
              </button>
            );
          })
        )}
      </div>
    </section>
  );
}
