import type { Cameras, ProducerKey } from './types';

/** The API's address for the cameras beside these words; null without words. */
export function camerasPath(q: string, app?: ProducerKey | null): string | null {
  if (!q) return null;
  return `/v1/cameras?${new URLSearchParams(app ? { q, app } : { q })}`;
}

/** The API decides whether the words are about cameras: the strip shows what it answers. */
export function hasCameras(found: Cameras | null): boolean {
  if (!found) return false;
  return found.cameras.length + found.events.length + found.partial.length > 0;
}
