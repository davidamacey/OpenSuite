const relative = new Intl.RelativeTimeFormat('en', { numeric: 'always' });

/** A place in a recording: "12:34", or "1:02:03" past the hour. */
export function timecode(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const two = (n: number) => String(n).padStart(2, '0');
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  return hours ? `${hours}:${two(minutes)}:${two(whole % 60)}` : `${minutes}:${two(whole % 60)}`;
}

export function shortDate(iso: string | null): string {
  if (!iso) return '';
  return new Intl.DateTimeFormat('en', { dateStyle: 'medium' }).format(new Date(iso));
}

export function dateTime(iso: string | null): string {
  if (!iso) return 'never';
  return new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso)
  );
}

export function indexAge(seconds: number | null): string {
  if (seconds === null) return 'Nothing has been indexed yet';
  if (seconds < 60) return 'Index updated just now';
  if (seconds < 3600)
    return `Index updated ${relative.format(-Math.round(seconds / 60), 'minute')}`;
  if (seconds < 172_800) {
    return `Index updated ${relative.format(-Math.round(seconds / 3600), 'hour')}`;
  }
  return `Index updated ${relative.format(-Math.round(seconds / 86_400), 'day')}`;
}

/**
 * The second of the asset at which a media URL begins: an excerpt names it in `start_s`, a whole
 * file begins at zero. The contract's media has no field for it.
 */
export function mediaOffset(url: string): number {
  const start = Number(new URL(url, 'http://relative.invalid').searchParams.get('start_s'));
  return Number.isFinite(start) && start > 0 ? start : 0;
}
