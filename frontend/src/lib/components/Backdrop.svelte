<script lang="ts">
  import { prefersReducedMotion } from 'svelte/motion';
  import { fade } from 'svelte/transition';
  import type { Period } from '$lib/words';

  let { period }: { period: Period | null } = $props();

  const duration = $derived(prefersReducedMotion.current ? 0 : 1200);
</script>

<div class="backdrop" aria-hidden="true">
  {#if period}
    {#key period}
      <!-- The photo is the top layer; the gradients below it show when it is missing. -->
      <div class="sky {period}" data-period={period} transition:fade={{ duration }}></div>
    {/key}
  {/if}
  <div class="shade"></div>
</div>

<style>
  .backdrop,
  .sky,
  .shade {
    position: fixed;
    inset: 0;
  }

  .backdrop {
    z-index: -1;
    /* Kept large so a phone's collapsing address bar never uncovers an edge. */
    height: 100lvh;
    pointer-events: none;
  }

  .sky {
    background-position: center;
    background-size: cover;
  }

  .morning {
    background-image:
      url('/backgrounds/morning.webp'),
      radial-gradient(75% 55% at 78% 12%, #ffd9a0 0%, transparent 65%),
      radial-gradient(90% 60% at 10% 100%, #5c7f86 0%, transparent 70%),
      linear-gradient(170deg, #8fb4d6 0%, #e7b7a2 48%, #6d5f7c 100%);
  }

  .day {
    background-image:
      url('/backgrounds/day.webp'), radial-gradient(60% 45% at 82% 8%, #fff0c2 0%, transparent 65%),
      radial-gradient(100% 70% at 0% 100%, #3f8a78 0%, transparent 70%),
      linear-gradient(175deg, #4f97d9 0%, #9fc9e6 55%, #5f8fa8 100%);
  }

  .evening {
    background-image:
      url('/backgrounds/evening.webp'),
      radial-gradient(70% 45% at 72% 68%, #ffb066 0%, transparent 68%),
      radial-gradient(90% 60% at 5% 5%, #3b3a78 0%, transparent 70%),
      linear-gradient(180deg, #343a6e 0%, #a4527a 52%, #e07a55 78%, #3a2440 100%);
  }

  .night {
    background-image:
      url('/backgrounds/night.webp'),
      radial-gradient(30% 22% at 80% 14%, #9db4e8 0%, transparent 70%),
      radial-gradient(80% 50% at 20% 100%, #4a2f57 0%, transparent 70%),
      linear-gradient(180deg, #0d1230 0%, #1c2450 55%, #15132b 100%);
  }

  /* Dark enough that light text keeps WCAG AA contrast even over a white photo. */
  .shade {
    background: linear-gradient(
      180deg,
      rgb(10 11 18 / 66%) 0%,
      rgb(10 11 18 / 64%) 45%,
      rgb(10 11 18 / 72%) 100%
    );
  }
</style>
