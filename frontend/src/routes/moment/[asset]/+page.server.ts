import { error } from '@sveltejs/kit';
import { isAssetId } from '#lib/portal/access.ts';
import type { Context, MomentData } from '#lib/portal/types.ts';
import { readApi } from '#lib/server/api.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async (event): Promise<MomentData> => {
  const { asset } = event.params;
  if (!isAssetId(asset)) error(404, 'No such moment.');
  const asked = Number(event.url.searchParams.get('t'));
  const t = Number.isFinite(asked) && asked > 0 ? asked : 0;
  const answer = await readApi<Context>(event, `/v1/assets/${asset}/context?t=${t}&span=60`);
  return { context: answer.data, problem: answer.problem, t };
};
