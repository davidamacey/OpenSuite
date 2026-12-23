const GUARDED = [
  '/search',
  '/ask',
  '/status',
  '/moment',
  '/v1/search',
  '/v1/ask',
  '/v1/assets',
  '/v1/cameras'
];

/** Whether a path is part of the portal, which the household signs in to see. Home is not. */
export function needsSession(pathname: string): boolean {
  return GUARDED.some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

/** Whether the household signs in here: yes, unless the setting says `false`. */
export function signInRequired(value: string | undefined): boolean {
  return value?.toLowerCase() !== 'false';
}

/** Where to go after signing in: a path on this site, never an address of another one. */
export function safeNext(next: string | null): string {
  const here = 'http://relative.invalid';
  if (!next?.startsWith('/')) return '/search';
  const url = new URL(next, here);
  return url.origin === here ? url.pathname + url.search : '/search';
}

/** The link to a gate's sign-out page: a web address, or nothing. */
export function signOutLink(value: string | undefined): string | null {
  if (!value || !/^https?:\/\//i.test(value)) return null;
  return URL.parse(value)?.href ?? null;
}

/** An asset's public id, as the API writes it. */
export function isAssetId(value: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
}
