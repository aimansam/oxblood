import { Award, KeyRound, LogOut, Moon, Sun } from 'lucide-react';
import { Link, Outlet, useNavigate } from 'react-router-dom';
import { useMe } from '@/api/hooks';
import { setToken } from '@/api/token';
import { BrandMark, Wordmark } from '@/components/BrandMark';
import { Button } from '@/components/ui/button';
import { useTheme } from '@/lib/theme';
import { useMyMissions } from '@/features/mission/api';
import { cn } from '@/lib/utils';

/** Players get no menu: their mission, the live map and their skills. */
export function ParticipantShell() {
  const navigate = useNavigate();
  const { data: me } = useMe();
  // Teams swap sides, so while a mission is open its side counts and not the account's.
  const mission = useMyMissions().data?.open[0];
  const side = mission ? mission.side : me?.role;
  const [theme, toggleTheme] = useTheme();
  return (
    <div className="flex h-full flex-col print:block print:h-auto">
      <header className="print:hidden flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-card px-4">
        {/* On a phone the player's own name needs the room more. */}
        <span className="shrink-0 sm:hidden">
          <BrandMark />
        </span>
        <span className="hidden sm:block">
          <Wordmark />
        </span>
        <div className="flex min-w-0 items-center gap-1 sm:gap-3">
          <span className="min-w-0 truncate text-muted-foreground" title={me?.sub}>
            {me?.sub}
          </span>
          {side && <span className={cn('shrink-0 rounded-full px-2.5 py-0.5 text-xs font-bold uppercase text-on-tone', side === 'red' ? 'bg-danger' : 'bg-info')}>{side}</span>}
          <Button variant="ghost" size="icon" className="shrink-0" asChild>
            <Link to="/skills" aria-label="My skills" title="My skills">
              <Award className="h-4 w-4" />
            </Link>
          </Button>
          <Button variant="ghost" size="icon" className="shrink-0" asChild>
            <Link to="/change-password" aria-label="Change password" title="Change password">
              <KeyRound className="h-4 w-4" />
            </Link>
          </Button>
          <Button variant="ghost" size="icon" className="shrink-0" onClick={toggleTheme} aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'} title="Theme">
            {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </Button>
          <Button variant="ghost" size="icon" className="shrink-0" aria-label="Sign out" title="Sign out" onClick={() => { setToken(null); navigate('/login', { replace: true }); }}>
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </header>
      <main className="flex-1 overflow-y-auto bg-muted/40 print:overflow-visible print:bg-transparent">
        <Outlet />
      </main>
    </div>
  );
}
