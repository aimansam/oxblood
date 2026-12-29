import { useSearchParams } from 'react-router-dom';
import { useMe } from '@/api/hooks';
import { PageHeader } from '@/components/PageHeader';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { AccountTab } from './AccountTab';
import { MaintenanceTab } from './MaintenanceTab';
import { ProxmoxTab } from './ProxmoxTab';
import { UpdatesTab } from './UpdatesTab';
import { UsersTab } from './UsersTab';
import { WifiTab } from './WifiTab';

const ACCOUNT = { id: 'account', label: 'Account', Tab: AccountTab };
const ADMIN_TABS = [
  ACCOUNT,
  { id: 'users', label: 'Users', Tab: UsersTab },
  { id: 'proxmox', label: 'Proxmox', Tab: ProxmoxTab },
  { id: 'wifi', label: 'Wi-Fi', Tab: WifiTab },
  { id: 'maintenance', label: 'Maintenance', Tab: MaintenanceTab },
  { id: 'updates', label: 'Updates', Tab: () => <UpdatesTab /> },
];

export function SettingsPage() {
  const isAdmin = useMe().data?.role === 'admin';
  const [params, setParams] = useSearchParams();
  const tabs = isAdmin ? ADMIN_TABS : [ACCOUNT];
  // An old or mistyped link opens the first tab, not an empty page.
  const open = tabs.find((t) => t.id === params.get('tab')) ?? ACCOUNT;
  return (
    <>
      <PageHeader title="Settings" description={isAdmin ? 'Your account, the people who can sign in, and this server.' : 'Your account.'} />
      <Tabs value={open.id} onValueChange={(tab) => setParams({ tab }, { replace: true })}>
        {tabs.length > 1 && (
          <TabsList className="mb-6">
            {tabs.map((t) => <TabsTrigger key={t.id} value={t.id}>{t.label}</TabsTrigger>)}
          </TabsList>
        )}
        {tabs.map(({ id, Tab }) => <TabsContent key={id} value={id}><Tab /></TabsContent>)}
      </Tabs>
    </>
  );
}
