import { toast } from 'sonner';
import { afterEach, expect, it, vi } from 'vitest';
import { openAssetConsole } from './console';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const answer = (status: number, body: unknown) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })));
const newTab = () => ({ opener: window as unknown, closed: false, document: document.implementation.createHTMLDocument(), location: { replace: vi.fn() }, close: vi.fn() });

it('opens one tab, cut off from this page, and sends it to the console', async () => {
  answer(200, { launch_url: 'https://pve.example/console' });
  const tab = newTab();
  const open = vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window);
  await openAssetConsole(1, 2);
  expect(open).toHaveBeenCalledTimes(1);
  expect(tab.opener).toBeNull();
  expect(tab.location.replace).toHaveBeenCalledWith('https://pve.example/console');
});

it('says so when the browser blocked the tab, and why the server refused', async () => {
  answer(200, { launch_url: 'https://pve.example/console' });
  vi.spyOn(window, 'open').mockReturnValue(null);
  const warning = vi.spyOn(toast, 'warning');
  await openAssetConsole(1, 2);
  expect(warning).toHaveBeenCalledWith('Your browser blocked the new tab.', expect.anything());

  answer(409, { detail: 'Console access is closed for this drill' });
  const tab = newTab();
  vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window);
  const error = vi.spyOn(toast, 'error');
  await openAssetConsole(1, 2);
  expect(tab.close).toHaveBeenCalled();
  expect(error).toHaveBeenCalledWith('The console could not be opened. Console access is closed for this drill');
});
