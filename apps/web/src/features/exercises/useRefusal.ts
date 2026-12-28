import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { busyDrillId, errorText } from '@/api/errors';

/** Say why the server refused. When another exercise holds the range, offer the way to it. */
export function useRefusal(drillId?: number) {
  const navigate = useNavigate();
  return (err: unknown) => {
    const other = busyDrillId(err);
    toast.error(errorText(err), other && other !== drillId ? { action: { label: 'View it', onClick: () => navigate(`/exercises?drill=${other}`) } } : undefined);
  };
}
