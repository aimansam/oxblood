import { errorText } from '@/api/errors';
import { Button } from '@/components/ui/button';

export function ErrorNote({ error, onRetry, title }: { error: unknown; onRetry?: () => void; title?: string }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-danger/40 bg-danger/10 px-4 py-3 text-danger">
      <span className="min-w-0 break-words">
        {title && <b className="font-semibold">{title} </b>}
        {errorText(error, 'Something went wrong.')}
      </span>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}
