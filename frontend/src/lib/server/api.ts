import { error, redirect, type RequestEvent } from '@sveltejs/kit';
import { OPENSUITE_API_URL } from '$app/env/private';
import type { Refusal } from '#lib/portal/types.ts';
import { readSecretFile } from './gate';
import { clearSession, sessionToken } from './session';

const TIMEOUT_MS = 5000;
const PORTAL_TIMEOUT_MS = 10_000;

// Shown to the API, which asks for it when a sign-in gate is in front.
let webToken: string | null = null;

export function useWebToken(file: string | undefined): void {
  webToken = readSecretFile('OPENSUITE_WEB_API_TOKEN_FILE', file);
}

function identified(headers: Headers): Headers {
  if (webToken) headers.set('x-web-token', webToken);
  return headers;
}

function apiUrl(path: string): URL {
  return new URL(path, OPENSUITE_API_URL || 'http://127.0.0.1:5574');
}

/** Ask the API for the page, telling it which host the visitor used so links point there. */
export function requestApps(visitor: Request): Promise<Response> {
  return fetch(apiUrl('/v1/apps'), {
    headers: identified(new Headers({ 'x-forwarded-host': visitor.headers.get('host') ?? '' })),
    signal: AbortSignal.timeout(TIMEOUT_MS)
  });
}

/**
 * Call the portal API for a visitor: their session as the bearer token and their host for the
 * links. A 502 is thrown when the API does not answer.
 */
export function callApi(
  event: Pick<RequestEvent, 'request' | 'cookies'>,
  path: string,
  { headers, ...init }: RequestInit = {}
): Promise<Response> {
  const sent = new Headers(headers);
  sent.set('x-forwarded-host', event.request.headers.get('host') ?? '');
  const token = sessionToken(event.cookies);
  if (token) sent.set('authorization', `Bearer ${token}`);
  return fetch(apiUrl(path), {
    signal: AbortSignal.timeout(PORTAL_TIMEOUT_MS),
    ...init,
    headers: identified(sent)
  }).catch(() => error(502, 'The portal is not answering.'));
}

export type Answer<T> =
  { data: T; problem: null } | { data: null; problem: string; status: number };

/**
 * Read one answer for a page. An ended session goes back to sign-in; any other refusal becomes a
 * sentence for the page to show.
 */
export async function readApi<T>(event: RequestEvent, path: string): Promise<Answer<T>> {
  const answer = await callApi(event, path).catch(() => null);
  if (answer?.ok) return { data: (await answer.json()) as T, problem: null };
  if (answer?.status === 401) {
    clearSession(event.cookies);
    const next = event.url.pathname + event.url.search;
    redirect(303, `/signin?next=${encodeURIComponent(next)}`);
  }
  // The status only: a path or a body could hold what was searched for.
  console.error(`the API ${answer ? `answered ${answer.status}` : 'does not answer'}`);
  const refusal = (await answer?.json().catch(() => null)) as Refusal | null | undefined;
  return {
    data: null,
    problem: refusal?.message ?? 'The portal is not answering. Try again in a moment.',
    status: answer?.status ?? 502
  };
}

/** Pass an API answer to the browser as it is, streamed, with only the named headers. */
export function passOn(answer: Response, headers: Record<string, string> = {}): Response {
  const sent = new Headers({ 'cache-control': 'no-store', ...headers });
  for (const name of ['content-type', 'retry-after']) {
    const value = answer.headers.get(name);
    if (value) sent.set(name, value);
  }
  return new Response(answer.body, { status: answer.status, headers: sent });
}
