import type { MomentData } from '#lib/portal/types.ts';

declare global {
  namespace App {
    interface PageState {
      /** The moment previewed over the results (shallow routing). */
      moment?: MomentData;
    }
  }
}

export {};
