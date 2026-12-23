import { redirect, type RequestEvent } from '@sveltejs/kit';
import type { Handle, ServerInit } from '@sveltejs/kit/hooks';
import {
  OPENSUITE_GATE_SECRET_FILE,
  OPENSUITE_REQUIRE_SIGNIN,
  OPENSUITE_WEB_API_TOKEN_FILE
} from '$app/env/private';
import { needsSession, signInRequired } from '#lib/portal/access.ts';
import { allowMedia } from '#lib/portal/media.ts';
import type { AppsPage } from '#lib/api/types.ts';
import { requestApps, useWebToken } from '#lib/server/api.ts';
import { cameThroughGate, readGateSecret } from '#lib/server/gate.ts';
import { sessionToken } from '#lib/server/session.ts';

const CSP = 'content-security-policy';
// Asked by the container's own health check, which does not come through the gate.
const HEALTH_PATH = '/healthz';

let gateSecret: Buffer | null = null;

export const init: ServerInit = () => {
  gateSecret = readGateSecret(OPENSUITE_GATE_SECRET_FILE);
  useWebToken(OPENSUITE_WEB_API_TOKEN_FILE);
};

async function apps(event: RequestEvent): Promise<AppsPage['groups'][number]['apps']> {
  try {
    const answer = await requestApps(event.request);
    if (!answer.ok) return [];
    return ((await answer.json()) as AppsPage).groups.flatMap((group) => group.apps);
  } catch {
    // Without the list the page still loads; only its player stays closed.
    return [];
  }
}

/**
 * Behind a gate, refuse whatever did not come through it. Send a visitor without a session to sign in before any portal page. The API checks the session
 * itself; this only spares the visitor a page that could not load.
 */
export const handle: Handle = async ({ event, resolve }) => {
  if (event.url.pathname !== HEALTH_PATH && !cameThroughGate(event.request, gateSecret)) {
    return new Response('Forbidden', { status: 403 });
  }
  const required = signInRequired(OPENSUITE_REQUIRE_SIGNIN);
  const { pathname, search } = event.url;
  if (required && needsSession(pathname) && !sessionToken(event.cookies)) {
    if (pathname.startsWith('/v1/')) {
      return Response.json(
        { code: 'signin_required', message: 'Please sign in.' },
        { status: 401 }
      );
    }
    redirect(303, `/signin?next=${encodeURIComponent(pathname + search)}`);
  }
  const response = await resolve(event);
  // Every document, Home too: the client router keeps the first document's policy.
  const csp = response.headers.get(CSP);
  if (csp) response.headers.set(CSP, allowMedia(csp, await apps(event)));
  return response;
};
