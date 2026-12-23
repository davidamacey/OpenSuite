import type { IndexStatus } from '#lib/portal/types.ts';
import { readApi } from '#lib/server/api.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async (event) => {
  const answer = await readApi<IndexStatus>(event, '/v1/index/status');
  return { sources: answer.data?.sources ?? null, problem: answer.problem };
};
