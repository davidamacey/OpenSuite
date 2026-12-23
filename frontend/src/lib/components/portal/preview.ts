import { goto, preloadData, pushState } from '$app/navigation';
import { resolve } from '$app/paths';
import { momentHref } from '$lib/portal/results';
import type { Moment, MomentData } from '$lib/portal/types';

/**
 * Show a moment over the page it was found on (SvelteKit shallow routing). The link still works
 * as a link: without script, or with a modifier key, the moment has its own page.
 */
export async function openPreview(event: MouseEvent, moment: Moment): Promise<void> {
  if (event.defaultPrevented || event.button !== 0) return;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  const href = resolve(momentHref(moment));
  const result = await preloadData(href);
  if (result.type === 'loaded' && result.status === 200) {
    pushState(href, { moment: result.data as MomentData });
  } else {
    await goto(href);
  }
}
