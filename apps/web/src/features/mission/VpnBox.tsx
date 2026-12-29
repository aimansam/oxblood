import { Download } from 'lucide-react';
import { useState } from 'react';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';
import { Button } from '@/components/ui/button';
import type { Mission } from './api';
import { outdatedVpn, rememberVpn, sideName } from './describe';

/** The player's OpenVPN file, and when to fetch it again: it belongs to one side of one range. */
export function VpnBox({ mission }: { mission: Mission }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const vpn = mission.vpn;
  if (!vpn) return null;
  const outdated = outdatedVpn(mission);

  const download = async () => {
    setBusy(true);
    setError(null);
    try {
      const url = URL.createObjectURL(await http.file(`/api/v2/drills/${mission.id}/openvpn-config`));
      const link = document.createElement('a');
      link.href = url;
      link.download = `oxblood-${mission.side}.ovpn`;
      link.click();
      URL.revokeObjectURL(url);
      rememberVpn(mission.id, vpn.key);
      setDone(vpn.key);
    } catch (err) {
      setError(errorText(err, 'Try again in a moment.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="VPN" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1 basis-60">
          <h2 className="font-semibold">Connect to the range</h2>
          <p className="text-muted-foreground">Import this file in OpenVPN on your own computer.{mission.team_play && ' Each side has its own file.'}</p>
        </div>
        <Button variant="outline" onClick={download} disabled={busy || Boolean(vpn.problem)}>
          <Download className="h-4 w-4" /> {busy ? 'Downloading…' : `VPN file for ${sideName(mission.side)}`}
        </Button>
      </div>
      {vpn.problem && (
        <p role="alert" className="text-danger">
          {vpn.problem}
        </p>
      )}
      {!vpn.problem && outdated && (
        <p role="alert" className="rounded-lg border border-warning bg-warning/10 px-3 py-2">
          {outdated}
        </p>
      )}
      {error && (
        <p role="alert" className="text-danger">
          The VPN file could not be downloaded. {error}
        </p>
      )}
      {!error && done === vpn.key && (
        <p role="status" className="text-muted-foreground">
          Downloaded oxblood-{mission.side}.ovpn.
        </p>
      )}
    </section>
  );
}
