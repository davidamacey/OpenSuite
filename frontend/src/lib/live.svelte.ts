import type { AppsPage } from './api/types';

const UNCHECKED_RETRY_MS = 2000;
const REQUEST_TIMEOUT_MS = 8000;

/**
 * The page as last served, re-read on the interval the API names. Call from a component's
 * `onMount`; the returned function stops the timer.
 */
export function createLivePage(initial: AppsPage | null) {
  let page = $state(initial);
  let stale = $state(initial === null);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;

  function delay(): number {
    const unchecked = !page || page.groups.some((g) => g.apps.some((a) => a.status === 'unknown'));
    return unchecked ? UNCHECKED_RETRY_MS : page!.refresh_seconds * 1000;
  }

  async function refresh(): Promise<void> {
    clearTimeout(timer);
    try {
      const answer = await fetch('/v1/apps', { signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) });
      if (!answer.ok) throw new Error(`answered ${answer.status}`);
      page = (await answer.json()) as AppsPage;
      stale = false;
    } catch {
      stale = true;
    }
    if (!stopped) {
      clearTimeout(timer);
      timer = setTimeout(refresh, delay());
    }
  }

  function start(): () => void {
    stopped = false;
    // A phone that wakes up should not show what was true before it slept.
    const onVisible = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    document.addEventListener('visibilitychange', onVisible);
    timer = setTimeout(refresh, delay());
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }

  return {
    get page() {
      return page;
    },
    get stale() {
      return stale;
    },
    start
  };
}
