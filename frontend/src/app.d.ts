import type { MomentData } from '$lib/portal/types';

declare global {
  namespace App {
    interface PageState {
      /** The moment previewed over the results (shallow routing). */
      moment?: MomentData;
    }
  }
}

export {};
