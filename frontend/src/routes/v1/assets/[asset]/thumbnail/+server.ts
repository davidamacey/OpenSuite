import { error } from '@sveltejs/kit';
import { isAssetId } from '#lib/portal/access.ts';
import { callApi, passOn } from '#lib/server/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async (event) => {
  const { asset } = event.params;
  // Checked before it becomes part of the API's path.
  if (!isAssetId(asset)) error(404, 'No such picture.');
  const answer = await callApi(event, `/v1/assets/${asset}/thumbnail`);
  return passOn(answer, {
    'cache-control': answer.ok ? 'private, max-age=86400' : 'no-store',
    'x-content-type-options': 'nosniff'
  });
};
