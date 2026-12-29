import { toast } from 'sonner';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useWifi } from './api';
import { Row } from './Row';

const copy = async (label: string, value: string) => {
  try {
    await navigator.clipboard.writeText(value);
    toast.success(`${label} copied`);
  } catch {
    toast.error('Copy failed. Select the text and copy it by hand.');
  }
};

const Value = ({ label, value, missing = 'Not set' }: { label: string; value: string | null; missing?: string }) => (
  <Row
    k={label}
    v={
      value ? (
        <span className="inline-flex items-center gap-2">
          <span className="font-mono text-sm">{value}</span>
          <Button size="sm" variant="ghost" aria-label={`Copy ${label.toLowerCase()}`} onClick={() => void copy(label, value)}>Copy</Button>
        </span>
      ) : (
        missing
      )
    }
  />
);

/** What players need to join the range's own Wi-Fi, for ranges without a public address. */
export function WifiTab() {
  const wifi = useWifi();
  const data = wifi.data;
  if (wifi.isLoading) return <Skeleton className="h-64 w-full max-w-3xl" />;
  if (!data) return <ErrorNote title="The Wi-Fi details could not be loaded." error={wifi.error} onRetry={() => void wifi.refetch()} />;
  return (
    <div className="max-w-3xl space-y-4">
      <Card>
        <CardHeader><CardTitle>Joining the Wi-Fi</CardTitle></CardHeader>
        <CardContent className="divide-y divide-border">
          <p className="pb-3 text-muted-foreground">Optional. The Proxmox host can offer its own Wi-Fi, so players reach OxBlood and the range without the internet.</p>
          <Value label="Wi-Fi name" value={data.ssid} />
          <Value label="Password" value={data.passphrase} missing="Not known to this server" />
          <Value label="OxBlood address" value={data.portal_url} />
          <Value label="VPN address" value={data.openvpn_endpoint} />
          <Value label="Router address" value={data.gateway} />
          {!data.passphrase && (
            <p className="pt-3">
              To show the password here, set <code className="rounded bg-muted px-1.5 py-0.5">OXBLOOD_WIFI_AP_PASSPHRASE</code> in <code className="rounded bg-muted px-1.5 py-0.5">deploy/.env</code> on this server and restart OxBlood.
            </p>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Turning the Wi-Fi on</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <p>Run this in a copy of the OxBlood repository, on a computer that can sign in to the Proxmox host. It prints the password at the end.</p>
          <pre className="overflow-x-auto rounded border border-border bg-muted p-3 text-xs">{data.host_setup_command}</pre>
          <Button size="sm" variant="outline" onClick={() => void copy('Command', data.host_setup_command)}>Copy command</Button>
          <p className="text-muted-foreground">
            A Wi-Fi that is already on keeps its password, unless that is the one older versions gave everybody. Then it gets a new one, and everyone has to join again. Add{' '}
            <code className="rounded bg-muted px-1.5 py-0.5">--new-passphrase</code> to change it on purpose.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
