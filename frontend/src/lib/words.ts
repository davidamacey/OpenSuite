/** The part of the visitor's day; each has its own background. */
export type Period = 'morning' | 'day' | 'evening' | 'night';

export function periodOf(now: Date): Period {
  const hour = now.getHours();
  if (hour >= 5 && hour < 11) return 'morning';
  if (hour >= 11 && hour < 17) return 'day';
  if (hour >= 17 && hour < 21) return 'evening';
  return 'night';
}

/** A greeting for the visitor's own clock. */
export function greeting(now: Date): string {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) return 'Good morning';
  if (hour >= 12 && hour < 17) return 'Good afternoon';
  return 'Good evening';
}

/** The time as the visitor's device writes it. */
export function clockTime(now: Date): string {
  return new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' }).format(now);
}

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });

/** "checked 20 seconds ago", from the time the API reports. */
export function checkedAgo(checkedAt: string | null, now: Date): string {
  if (!checkedAt) return 'not checked yet';
  const seconds = Math.max(0, Math.round((now.getTime() - Date.parse(checkedAt)) / 1000));
  if (seconds < 5) return 'checked just now';
  if (seconds < 90) return `checked ${relative.format(-seconds, 'second')}`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return `checked ${relative.format(-minutes, 'minute')}`;
  return `checked ${relative.format(-Math.round(minutes / 60), 'hour')}`;
}
