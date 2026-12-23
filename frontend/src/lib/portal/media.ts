import type { ContextItem } from './types';

/** The apps whose own port serves audio or video to the preview. */
const PLAYER_APPS = new Set(['openaudio', 'opentranscribe']);

/**
 * The stretch of the asset a media URL holds: an excerpt names it in `start_s` and `end_s`, a
 * whole file has neither. The contract's media has no field for it.
 */
function span(url: string): { start: number; end: number } {
  const params = new URL(url, 'http://relative.invalid').searchParams;
  return {
    start: Number(params.get('start_s')) || 0,
    end: Number(params.get('end_s')) || Infinity
  };
}

/** Where in the player a second of the asset is. An excerpt's zero is its own start. */
export function playerTime(url: string, seconds: number): number {
  return Math.max(0, seconds - span(url).start);
}

/** The second of the asset at a position of the player. */
export function assetTime(url: string, position: number): number {
  return span(url).start + position;
}

export function canPlayAt(url: string, seconds: number): boolean {
  const { start, end } = span(url);
  return seconds >= start && seconds < end;
}

/**
 * Let the page play from the apps' own origins. Ports and schemes are the owner's settings and the
 * host is the visitor's, so they are read from the app list rather than written into the policy.
 */
export function allowMedia(csp: string, apps: { id: string; url: string | null }[]): string {
  const origins = apps
    .filter((app) => PLAYER_APPS.has(app.id))
    .flatMap((app) => (app.url ? [new URL(app.url).origin] : []));
  if (!origins.length) return csp;
  return csp.replace("media-src 'self'", `media-src 'self' ${[...new Set(origins)].join(' ')}`);
}

/** `00:12:34.500`, as WebVTT writes a time. */
function vttTime(seconds: number): string {
  return new Date(Math.round(seconds * 1000)).toISOString().slice(11, 23);
}

/** The lines around a moment as a WebVTT file, timed for the player of `url`. */
export function captionsVtt(url: string, items: ContextItem[]): string {
  const cues = items.flatMap((item) => {
    if (item.kind !== 'transcript' && item.kind !== 'caption') return [];
    if (item.start_s === null || !canPlayAt(url, item.start_s)) return [];
    const spoken = item.speaker ? `${item.speaker}: ${item.text}` : item.text;
    // One line of plain text: a blank line or an arrow would end or forge a cue.
    const text = spoken
      .replace(/\s+/g, ' ')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;');
    const end = item.end_s ?? item.start_s + 2;
    return [
      `${vttTime(playerTime(url, item.start_s))} --> ${vttTime(playerTime(url, end))}\n${text}`
    ];
  });
  return ['WEBVTT', ...cues].join('\n\n') + '\n';
}
