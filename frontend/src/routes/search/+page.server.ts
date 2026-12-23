import { readQuery, toParams } from '#lib/portal/query.ts';
import type { SearchResult } from '#lib/portal/types.ts';
import { readApi } from '#lib/server/api.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async (event) => {
  const query = readQuery(event.url.searchParams);
  if (!query.q) return { query, result: null, problem: null };
  const cursor = event.url.searchParams.get('cursor') ?? undefined;
  const answer = await readApi<SearchResult>(event, `/v1/search?${toParams(query, cursor)}`);
  return { query, result: answer.data, problem: answer.problem };
};
