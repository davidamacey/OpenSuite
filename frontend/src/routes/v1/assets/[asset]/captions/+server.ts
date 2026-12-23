import { error } from '@sveltejs/kit';
import { isAssetId } from '#lib/portal/access.ts';
import { captionsVtt } from '#lib/portal/media.ts';
import type { Context } from '#lib/portal/types.ts';
import { callApi } from '#lib/server/api.ts';
import type { RequestHandler } from './$types';

/** The transcript around a moment as the captions of its video. */
export const GET: RequestHandler = async (event) => {
  const { asset } = event.params;
  if (!isAssetId(asset)) error(404, 'No such captions.');
  const t = Number(event.url.searchParams.get('t')) || 0;
  const answer = await callApi(event, `/v1/assets/${asset}/context?t=${Math.max(0, t)}&span=60`);
  if (!answer.ok) error(answer.status, 'No captions.');
  const context = (await answer.json()) as Context;
  if (!context.media?.url) error(404, 'No captions.');
  return new Response(captionsVtt(context.media.url, context.items), {
    headers: { 'content-type': 'text/vtt; charset=utf-8', 'cache-control': 'no-store' }
  });
};
