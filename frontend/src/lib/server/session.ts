import type { Cookies, RequestEvent } from '@sveltejs/kit';
import type { components } from '#lib/api/schema.d.ts';
import type { Refusal } from '#lib/portal/types.ts';
import { callApi } from './api';

const COOKIE = 'opensuite_session';

export function sessionToken(cookies: Cookies): string | undefined {
  return cookies.get(COOKIE);
}

export function clearSession(cookies: Cookies): void {
  cookies.delete(COOKIE, { path: '/' });
}

/**
 * Only a JSON request may act through the web. Another site (or another app on this host, which
 * counts as the same site) cannot send one without a CORS preflight, which is never granted.
 */
export function refuseUnlessJson(request: Request): Response | null {
  const type = request.headers.get('content-type')?.split(';')[0]?.trim();
  if (type === 'application/json') return null;
  return Response.json(
    { code: 'bad_request', message: 'The request is not valid.' },
    { status: 415 }
  );
}

export type SignIn =
  { ok: true } | { ok: false; status: number; message: string; retryAfter: number | null };

/** Exchange the passphrase for a session and keep its token in a cookie the page cannot read. */
export async function signIn(event: RequestEvent, passphrase: string): Promise<SignIn> {
  const answer = await callApi(event, '/v1/session', {
    method: 'POST',
    // Overwritten, never appended: the API limits sign-in attempts by this address.
    headers: {
      'content-type': 'application/json',
      'x-forwarded-for': event.getClientAddress()
    },
    body: JSON.stringify({ passphrase } satisfies components['schemas']['SessionIn'])
  });
  if (!answer.ok) {
    const refusal = (await answer.json().catch(() => null)) as Refusal | null;
    const wait = Number(answer.headers.get('retry-after'));
    return {
      ok: false,
      status: answer.status,
      message: refusal?.message ?? 'Signing in did not work. Try again in a moment.',
      retryAfter: wait > 0 ? wait : null
    };
  }
  const session = (await answer.json()) as components['schemas']['SessionOut'];
  event.cookies.set(COOKIE, session.token, {
    path: '/',
    httpOnly: true,
    sameSite: 'strict',
    // The home network is plain HTTP, and adapter-node assumes HTTPS unless told otherwise: the
    // browser's own Origin says which this page was served over.
    secure: event.request.headers.get('origin')?.startsWith('https://') ?? false,
    expires: new Date(session.expires_at)
  });
  return { ok: true };
}

export async function signOut(event: RequestEvent): Promise<void> {
  if (sessionToken(event.cookies)) {
    // The cookie goes even when the API cannot be told.
    await callApi(event, '/v1/session', { method: 'DELETE' }).catch(() => null);
    clearSession(event.cookies);
  }
}
