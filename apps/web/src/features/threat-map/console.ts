import { toast } from 'sonner';
import { errorText } from '@/api/errors';
import { http } from '@/api/http';

interface ConsoleTicket {
  launch_url?: string | null;
  message?: string;
}

/**
 * Ask the server for a machine's console and open it in a new tab. The tab is opened before asking,
 * during the click, because browsers block tabs that open later.
 */
export async function openAssetConsole(drillId: number, assetId: number): Promise<void> {
  // Not 'noopener': that returns no handle, so the tab could never be sent anywhere. The link back is cut by hand.
  const tab = window.open('', '_blank');
  if (tab) {
    tab.opener = null;
    tab.document.title = 'Opening console';
    tab.document.body.textContent = 'Opening the console…';
  }
  try {
    const { launch_url: url, message } = await http.post<ConsoleTicket>(`/api/v2/drills/${drillId}/access/${assetId}/console`, {});
    if (!url) {
      tab?.close();
      toast.info(message ?? 'This machine has no console.');
    } else if (tab && !tab.closed) {
      tab.location.replace(url);
      toast.success('Console opened in a new tab. Proxmox may ask you to sign in.');
    } else {
      toast.warning('Your browser blocked the new tab.', { action: { label: 'Open console', onClick: () => window.open(url, '_blank', 'noopener,noreferrer') } });
    }
  } catch (err) {
    tab?.close();
    toast.error(`The console could not be opened. ${errorText(err)}`);
  }
}
