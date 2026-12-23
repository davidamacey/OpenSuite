import { json } from '@sveltejs/kit';
import { refuseUnlessJson, signIn, signOut } from '$lib/server/session';
import type { RequestHandler } from './$types';

/** Sign in from the page's script: the token stays in the cookie and is never sent back. */
export const POST: RequestHandler = async (event) => {
  const refused = refuseUnlessJson(event.request);
  if (refused) return refused;
  const body = (await event.request.json().catch(() => null)) as { passphrase?: unknown } | null;
  const result = await signIn(event, String(body?.passphrase ?? ''));
  if (result.ok) return new Response(null, { status: 204 });
  return json(
    { message: result.message },
    {
      status: result.status,
      headers: result.retryAfter ? { 'retry-after': String(result.retryAfter) } : {}
    }
  );
};

export const DELETE: RequestHandler = async (event) => {
  await signOut(event);
  return new Response(null, { status: 204 });
};
