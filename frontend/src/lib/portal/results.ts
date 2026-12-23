import type { Moment } from './types';

/**
 * The shown moments followed by the next page. Pages are recomputed by the API while the index
 * changes, so a moment may come again: it is shown once.
 */
export function appendMoments(shown: Moment[], next: Moment[]): Moment[] {
  const seen = new Set(shown.map((moment) => moment.key));
  return [...shown, ...next.filter((moment) => !seen.has(moment.key))];
}

/** A moment's own page, as a pathname for `resolve`: no leading slash. */
export function momentHref(moment: Moment): `moment/${string}?t=${number}` {
  return `moment/${moment.asset.id}?t=${moment.start_s}`;
}
