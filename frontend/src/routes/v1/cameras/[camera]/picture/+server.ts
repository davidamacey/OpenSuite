import { error } from '@sveltejs/kit';
import { isAssetId } from '#lib/portal/access.ts';
import { callApi, passOn } from '#lib/server/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async (event) => {
  const { camera } = event.params;
  const clip = event.url.searchParams.get('event');
  // Both are checked before they become part of the API's address.
  if (!isAssetId(camera) || (clip !== null && !isAssetId(clip))) error(404, 'No such picture.');
  const query = clip ? `?event=${clip}` : '';
  const answer = await callApi(event, `/v1/cameras/${camera}/picture${query}`);
  return passOn(answer, {
    'cache-control': answer.ok ? 'private, max-age=30' : 'no-store',
    'x-content-type-options': 'nosniff'
  });
};
