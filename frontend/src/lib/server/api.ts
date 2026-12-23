import { env } from '$env/dynamic/private';

const TIMEOUT_MS = 5000;

/** Ask the API for the page, telling it which host the visitor used so links point there. */
export function requestApps(visitor: Request): Promise<Response> {
  const base = env.OPENSUITE_API_URL || 'http://127.0.0.1:5574';
  return fetch(new URL('/v1/apps', base), {
    headers: { 'x-forwarded-host': visitor.headers.get('host') ?? '' },
    signal: AbortSignal.timeout(TIMEOUT_MS)
  });
}
