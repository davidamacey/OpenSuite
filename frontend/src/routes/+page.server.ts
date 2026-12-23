import type { AppsPage } from '#lib/api/types.ts';
import { requestApps } from '#lib/server/api.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ request }) => {
  try {
    const answer = await requestApps(request);
    if (answer.ok) return { page: (await answer.json()) as AppsPage };
    console.error(`the API answered ${answer.status}`);
  } catch (cause) {
    console.error('the API does not answer', cause);
  }
  return { page: null };
};
