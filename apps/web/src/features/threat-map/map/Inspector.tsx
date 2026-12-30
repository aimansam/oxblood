import { X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { openAssetConsole } from '../console';
import { STATE_TEXT, type Selection } from './RangeMap';
import { liveAsset, nodeState } from './model';
import type { Layout, LiveAsset, MapNetwork } from './types';

const words = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).replace(/_/g, ' ');

/** Details for the selected machine or link, with the way into its console. */
export function Inspector({
  selection,
  layout,
  networks,
  live,
  drillId,
  operator,
  onSelectNode,
  onClose,
}: {
  selection: Selection;
  layout: Layout;
  networks: MapNetwork[];
  live: LiveAsset[];
  drillId: number;
  operator: boolean;
  onSelectNode: (role: string) => void;
  onClose: () => void;
}) {
  if (!selection) return null;
  let body: React.ReactNode = null;

  if (selection.kind === 'node') {
    const node = layout.nodes.find((n) => n.asset.role === selection.role);
    if (!node) return null;
    const liveNode = liveAsset(node.asset, live);
    const state = nodeState(liveNode);
    const rows: [string, string][] = [
      ['Status', STATE_TEXT[state]],
      ['IP address', liveNode?.ip || 'Not assigned'],
      ['Networks', (node.asset.networks ?? []).join(', ') || 'None'],
      ...(operator ? ([['Template', node.asset.template || node.asset.kind || 'Virtual machine']] as [string, string][]) : []),
    ];
    body = (
      <>
        <span className="text-xs uppercase tracking-widest text-muted-foreground">Machine</span>
        <h3 className="mt-1 text-lg font-semibold">{node.label}</h3>
        <p className="text-muted-foreground">
          {node.meta.kind}
        </p>
        <dl className="mt-3 divide-y divide-border">
          {rows.map(([k, v]) => (
            <div key={k} className="flex justify-between gap-3 py-2">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="text-right">{v}</dd>
            </div>
          ))}
        </dl>
        {(liveNode?.error || state === 'failed') && (
          <p className="mt-2 break-words text-danger">{operator ? `What went wrong: ${liveNode?.error || 'the cause was not recorded'}` : 'This machine has a problem. Tell the operator.'}</p>
        )}
        {liveNode?.id && liveNode.console_available ? (
          <Button className="mt-3 w-full" size="sm" onClick={() => void openAssetConsole(drillId, liveNode.id as number)}>
            Open console
          </Button>
        ) : (
          <p className="mt-3 text-xs text-muted-foreground">{operator ? 'Its console opens once the machine is running.' : state === 'running' ? 'Reach it through your VPN connection. It has no console for players.' : null}</p>
        )}
      </>
    );
  } else {
    const network = networks.find((n) => n.name === selection.network) ?? ({ name: selection.network } as MapNetwork);
    const connected = layout.nodes.filter((n) => (n.asset.networks ?? []).includes(selection.network));
    body = (
      <>
        <span className="text-xs uppercase tracking-widest text-muted-foreground">Network link</span>
        <h3 className="mt-1 text-lg font-semibold">{selection.network}</h3>
        <p className="text-muted-foreground">
          VLAN {network.vlan_id ?? '—'} · {network.cidr || 'No address range given'}
        </p>
        <dl className="mt-3 divide-y divide-border">
          {(
            [
              ['Isolation', words(network.isolation || 'not given')],
              ['Internet access', words(network.egress || 'not given')],
              ['Machines on it', String(connected.length)],
            ] as [string, string][]
          ).map(([k, v]) => (
            <div key={k} className="flex justify-between gap-3 py-2">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="text-right">{v}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-3 flex flex-wrap gap-2">
          {connected.map((n) => (
            <Button key={n.key} size="sm" variant="outline" onClick={() => onSelectNode(n.asset.role)}>
              {n.label}
            </Button>
          ))}
        </div>
      </>
    );
  }

  return (
    <section aria-label="Details" className="relative rounded-lg border border-border bg-card p-4 text-sm">
      <button type="button" className="absolute right-2 top-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close details" onClick={onClose}>
        <X className="h-4 w-4" />
      </button>
      {body}
    </section>
  );
}
