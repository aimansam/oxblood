import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import { ApiError, errorText } from '@/api/errors';
import { ErrorNote } from '@/components/ErrorNote';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Field } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { type Infrastructure, PROXMOX, useInfrastructure } from '../infrastructure/api';
import { Networks, Templates } from '../infrastructure/RangeNeeds';
import { type BridgeResult, type PveConfig, type PveConfigInput, adminApi, needsSecret, usePveConfig } from './api';

const linkClass = 'font-medium underline underline-offset-2';

export function ProxmoxTab() {
  const config = usePveConfig();
  const state = useInfrastructure();
  if (config.isLoading) return <Skeleton className="h-96 w-full" />;
  if (!config.data) return <ErrorNote title="The Proxmox settings could not be loaded." error={config.error} onRetry={() => void config.refetch()} />;
  const connected = state.data?.proxmox === 'connected';
  const retry = connected ? () => void state.refetch() : undefined;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Connection saved={config.data} state={state.data?.proxmox} />
      <div className="space-y-4">
        {state.isLoading && <div role="status" aria-label="Asking Proxmox"><Skeleton className="h-64 w-full" /></div>}
        {!state.data && state.isError && <ErrorNote title="Templates and networks could not be checked." error={state.error} onRetry={() => void state.refetch()} />}
        {state.data && (
          <>
            <Networks data={state.data} retry={retry} isAdmin create={<CreateNetworks networks={state.data.networks} />} />
            <Templates data={state.data} retry={retry} isAdmin />
            <p className="text-muted-foreground">Machines and storage are on the <Link className={linkClass} to="/infrastructure">Infrastructure page</Link>.</p>
          </>
        )}
      </div>
    </div>
  );
}

const toForm = (c: PveConfig): PveConfigInput => ({
  host: c.host ?? '',
  port: c.port ?? 8006,
  node: c.node ?? '',
  user: c.user ?? '',
  token_id: c.token_id ?? '',
  token_secret: '',
  clone_storage: c.clone_storage ?? '',
  seed_snippet_storage: c.seed_snippet_storage ?? '',
  verify_ssl: Boolean(c.verify_ssl),
});

function Connection({ saved, state }: { saved: PveConfig; state?: Infrastructure['proxmox'] }) {
  const qc = useQueryClient();
  const [edited, setEdited] = useState<PveConfigInput | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const form = edited ?? toForm(saved);
  const set = <K extends keyof PveConfigInput>(key: K, value: PveConfigInput[K]) => setEdited({ ...form, [key]: value });
  const secretNeeded = needsSecret(saved, form);
  const own = saved.source === 'db';

  const run = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      toast.success(done);
      await qc.invalidateQueries({ queryKey: ['pve-config'] });
      setEdited(null);
      // Everything read from Proxmox may come from another host now.
      void qc.invalidateQueries({ queryKey: ['infrastructure'] });
      void qc.invalidateQueries({ queryKey: ['orphans'] });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
      setAsking(false);
    }
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    void run(() => adminApi.savePve(form), 'Proxmox accepted the connection. It is saved.');
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Connection</CardTitle>
        {state && <span className={state === 'connected' ? 'font-medium text-success' : 'font-medium text-danger'}>{PROXMOX[state].label}</span>}
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="space-y-3">
          <p className="text-muted-foreground">{own ? 'These settings were saved here.' : saved.host ? 'These settings come from the file deploy/.env on the server. Saving here replaces them.' : 'OxBlood needs a Proxmox host to build ranges on.'}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Address"><Input value={form.host} onChange={(e) => set('host', e.target.value)} placeholder="https://proxmox.example" required /></Field>
            <Field label="Port"><Input inputMode="numeric" value={form.port || ''} onChange={(e) => set('port', Number(e.target.value.replace(/\D/g, '')))} placeholder="8006" /></Field>
            <Field label="User"><Input value={form.user} onChange={(e) => set('user', e.target.value)} placeholder="oxblood@pve" autoComplete="off" /></Field>
            <Field label="Node" hint="Leave empty if Proxmox has only one."><Input value={form.node} onChange={(e) => set('node', e.target.value)} /></Field>
            <Field label="Token ID"><Input value={form.token_id} onChange={(e) => set('token_id', e.target.value)} autoComplete="off" placeholder="oxblood@pve!drill" required /></Field>
            <Field label="Token secret" hint={secretNeeded ? (saved.token_secret ? 'Needed again, because the address or the token changed.' : undefined) : 'Saved. Leave empty to keep it.'}>
              <Input type="password" value={form.token_secret} onChange={(e) => set('token_secret', e.target.value)} autoComplete="off" required={secretNeeded} />
            </Field>
            <Field label="Storage for machine disks"><Input value={form.clone_storage} onChange={(e) => set('clone_storage', e.target.value)} placeholder="local-lvm" /></Field>
            <Field label="Storage for setup files"><Input value={form.seed_snippet_storage} onChange={(e) => set('seed_snippet_storage', e.target.value)} placeholder="local" /></Field>
          </div>
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1" checked={form.verify_ssl} onChange={(e) => set('verify_ssl', e.target.checked)} />
            <span>Check the certificate<span className="block text-xs text-muted-foreground">Leave this off if Proxmox uses the certificate it made itself.</span></span>
          </label>
          {error && <p role="alert" className="text-danger">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy || !form.host.trim() || !form.token_id.trim() || (secretNeeded && !form.token_secret)}>{busy ? 'Checking…' : 'Check and save'}</Button>
            {edited && <Button type="button" variant="outline" disabled={busy} onClick={() => { setEdited(null); setError(null); }}>Discard changes</Button>}
            {own && !edited && <Button type="button" variant="outline" disabled={busy} onClick={() => setAsking(true)}>{saved.env_host ? 'Go back to deploy/.env' : 'Disconnect'}</Button>}
          </div>
        </form>
      </CardContent>
      <ConfirmDialog
        open={asking}
        title={saved.env_host ? 'Go back to the settings in deploy/.env?' : 'Disconnect from Proxmox?'}
        description={
          saved.env_host
            ? `The connection saved here is deleted, with its token. OxBlood then uses ${saved.env_host} from the file deploy/.env.`
            : 'The connection saved here is deleted, with its token. The server has no other one, so no range can be built until you fill it in again.'
        }
        confirmLabel={saved.env_host ? 'Go back' : 'Disconnect'}
        destructive
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void run(() => adminApi.revertPve(), saved.env_host ? `OxBlood uses ${saved.env_host} now` : 'Disconnected from Proxmox')}
      />
    </Card>
  );
}

const plural = (names: string[]) => `${names.length} network${names.length === 1 ? '' : 's'}`;
const reason = (e: unknown) => (e instanceof ApiError && e.status === 403 ? 'The Proxmox account OxBlood uses may not create networks. Give it the right Sys.Modify on the host.' : errorText(e));

/** Shows what would be created before anything changes on the host. */
function CreateNetworks({ networks }: { networks: Infrastructure['networks'] }) {
  const qc = useQueryClient();
  const [plan, setPlan] = useState<BridgeResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  if (!networks.items.some((n) => n.present === false)) return null;

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setNote(null);
    try {
      await work();
    } catch (e) {
      setNote(reason(e));
      setPlan(null);
    } finally {
      setBusy(false);
    }
  };
  const waiting = 'saved in Proxmox but not active. In Proxmox, open the host, then Network, and press Apply Configuration.';
  const look = () =>
    run(async () => {
      const found = await adminApi.setupBridges(true);
      if (found.added.length) setPlan(found);
      else setNote(`The missing networks are ${waiting}`);
    });
  const create = () =>
    run(async () => {
      const made = await adminApi.setupBridges(false);
      setPlan(null);
      if (made.ok) toast.success(`${plural(made.added)} created`);
      else setNote(`The new networks are ${waiting}`);
      await qc.invalidateQueries({ queryKey: ['infrastructure'] });
    });

  return (
    <div className="space-y-2">
      <Button size="sm" variant="outline" disabled={busy || networks.conflicts.length > 0} onClick={() => void look()}>{busy ? 'Working…' : 'Create the missing networks'}</Button>
      {note && <p role="alert">{note}</p>}
      <ConfirmDialog
        open={plan !== null}
        title={`Create ${plural(plan?.added ?? [])}?`}
        description={`This changes the network settings of the Proxmox host${plan?.node ? ` ${plan.node}` : ''}. It adds ${plan?.added.join(', ')} and leaves the networks that are there alone.`}
        confirmLabel="Create"
        busy={busy}
        onCancel={() => setPlan(null)}
        onConfirm={() => void create()}
      />
    </div>
  );
}
