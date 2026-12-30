import type { Tone } from '@/components/StatusChip';
import { formatWhen } from '@/lib/utils';
import type { Mission } from './api';

export const sideName = (side: string | null | undefined) => (side === 'red' ? 'Red' : side === 'blue' ? 'Blue' : null);

/** The word on the chip, and what is happening in one or two sentences. */
export function describeMission(m: Mission): { label: string; tone: Tone; detail: string } {
  switch (m.state) {
    case 'preparing':
      return { label: 'Getting ready', tone: 'warning', detail: 'The machines are being prepared. This page changes by itself when it starts.' };
    case 'ready':
      return { label: 'Ready', tone: 'info', detail: 'The machines are ready. The operator starts the exercise.' };
    case 'live':
      return { label: 'Live', tone: 'success', detail: waitingForRound(m) ?? `The exercise is running. ${m.vpn ? 'Connect with your VPN file, then open the map.' : 'Open the map to play.'}` };
    case 'paused':
      return { label: 'Paused', tone: 'info', detail: 'The exercise is paused. The clock has stopped, and flags count again once it resumes.' };
    case 'ended':
      return { label: 'Finished', tone: 'neutral', detail: `Finished ${formatWhen(m.ended_at)}. Thank you for playing.` };
    default:
      return { label: 'Scheduled', tone: 'neutral', detail: m.scheduled_start_at ? `Planned for ${formatWhen(m.scheduled_start_at)}. This page changes by itself when it starts.` : 'You are in this exercise. This page changes by itself when it starts.' };
  }
}

/** In team play there is nothing to do, and no side, until a round of the player's team runs. */
export function waitingForRound(m: Mission): string | null {
  if (!m.team_play || m.side) return null;
  const next = sideName(m.next_round?.side);
  if (m.next_round) return `Waiting for ${m.next_round.name}.${next ? ` Your team plays ${next}.` : ''}`;
  return 'No round is running for your team right now.';
}

const savedKey = (drillId: number) => `oxblood.vpn.${drillId}`;

/** Remember which VPN file this browser downloaded, to say when it stops working. */
export function rememberVpn(drillId: number, key: string) {
  try {
    localStorage.setItem(savedKey(drillId), key);
  } catch {
    // Private windows may refuse storage: then there is simply no reminder.
  }
}

/** Why the VPN file downloaded before no longer works, if it does not. The key is "<range>-<side>". */
export function outdatedVpn(m: Mission): string | null {
  let saved: string | null = null;
  try {
    saved = localStorage.getItem(savedKey(m.id));
  } catch {
    return null;
  }
  if (!m.vpn || !saved || saved === m.vpn.key) return null;
  const before = sideName(saved.split('-')[1]);
  const now = sideName(m.side);
  if (before && before !== now) return `You play ${now} now. The VPN file you downloaded before is for ${before}: download it again and reconnect.`;
  return 'The range was rebuilt, so the VPN file you downloaded before no longer works. Download it again and reconnect.';
}
