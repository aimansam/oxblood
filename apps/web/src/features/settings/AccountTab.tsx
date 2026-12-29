import { useNavigate } from 'react-router-dom';
import { useMe } from '@/api/hooks';
import { setToken } from '@/api/token';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { formatWhen } from '@/lib/utils';
import { roleLabel } from './api';
import { Row } from './Row';

export function AccountTab() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  if (!me) return null;
  return (
    <Card className="max-w-xl">
      <CardHeader><CardTitle>Your account</CardTitle></CardHeader>
      <CardContent className="divide-y divide-border">
        <Row k="Username" v={me.sub} />
        <Row k="Role" v={roleLabel(me.role)} />
        <Row k="Signed in until" v={formatWhen(new Date(me.exp * 1000).toISOString())} />
        <div className="flex flex-wrap gap-2 pt-4">
          <Button variant="outline" onClick={() => navigate('/change-password')}>Change password</Button>
          <Button variant="outline" onClick={() => { setToken(null); navigate('/login', { replace: true }); }}>Sign out</Button>
        </div>
      </CardContent>
    </Card>
  );
}
