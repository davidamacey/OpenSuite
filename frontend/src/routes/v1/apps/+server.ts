import { error } from '@sveltejs/kit';
import { requestApps } from '#lib/server/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ request }) => {
  const answer = await requestApps(request).catch(() => error(502, 'the API does not answer'));
  return new Response(answer.body, {
    status: answer.status,
    headers: { 'content-type': 'application/json', 'cache-control': 'no-store' }
  });
};
