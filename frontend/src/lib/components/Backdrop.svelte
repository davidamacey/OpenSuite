<script lang="ts">
  import { prefersReducedMotion } from 'svelte/motion';
  import { fade } from 'svelte/transition';
  import type { Period } from '#lib/words.ts';

  let { period }: { period: Period | null } = $props();

  const duration = $derived(prefersReducedMotion.current ? 0 : 1200);
</script>

<div class="backdrop" aria-hidden="true">
  {#if period}
    {#key period}
      <!-- The painting is the top layer; the gradients below it show when it is missing. -->
      <div class="sky {period}" data-period={period} transition:fade={{ duration }}></div>
    {/key}
  {/if}
</div>

<style>
  .backdrop,
  .sky {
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
    background-image: var(--photo), var(--fallback);
    background-position: center;
    background-size: cover;
  }

  /* The overlay that keeps light text at WCAG AA contrast: brighter skies are dimmed more. */
  .sky::after {
    content: '';
    position: absolute;
    inset: 0;
    background: linear-gradient(
      180deg,
      rgb(10 11 18 / var(--dim)) 0%,
      rgb(10 11 18 / var(--dim)) 55%,
      rgb(10 11 18 / calc(var(--dim) + 0.08)) 100%
    );
  }

  .morning {
    --dim: 0.6;
    --photo: url('/backgrounds/morning.webp');
    --fallback:
      radial-gradient(75% 55% at 78% 12%, #ffd9a0 0%, transparent 65%),
      radial-gradient(90% 60% at 10% 100%, #5c7f86 0%, transparent 70%),
      linear-gradient(170deg, #8fb4d6 0%, #e7b7a2 48%, #6d5f7c 100%);
  }

  .day {
    --dim: 0.66;
    --photo: url('/backgrounds/day.webp');
    --fallback:
      radial-gradient(60% 45% at 82% 8%, #fff0c2 0%, transparent 65%),
      radial-gradient(100% 70% at 0% 100%, #3f8a78 0%, transparent 70%),
      linear-gradient(175deg, #4f97d9 0%, #9fc9e6 55%, #5f8fa8 100%);
  }

  .evening {
    --dim: 0.4;
    --photo: url('/backgrounds/evening.webp');
    --fallback:
      radial-gradient(70% 45% at 72% 68%, #ffb066 0%, transparent 68%),
      radial-gradient(90% 60% at 5% 5%, #3b3a78 0%, transparent 70%),
      linear-gradient(180deg, #343a6e 0%, #a4527a 52%, #e07a55 78%, #3a2440 100%);
  }

  .night {
    --dim: 0.3;
    --photo: url('/backgrounds/night.webp');
    --fallback:
      radial-gradient(30% 22% at 80% 14%, #9db4e8 0%, transparent 70%),
      radial-gradient(80% 50% at 20% 100%, #4a2f57 0%, transparent 70%),
      linear-gradient(180deg, #0d1230 0%, #1c2450 55%, #15132b 100%);
  }

  @media (max-width: 899.98px) {
    .sky {
      /* A tall screen shows a slice of the painting: the slice with the lit house. */
      background-position: 80% center;
    }

    .morning {
      --photo: url('/backgrounds/morning-phone.webp');
    }

    .day {
      --photo: url('/backgrounds/day-phone.webp');
    }

    .evening {
      --photo: url('/backgrounds/evening-phone.webp');
    }

    .night {
      --photo: url('/backgrounds/night-phone.webp');
    }
  }
</style>
