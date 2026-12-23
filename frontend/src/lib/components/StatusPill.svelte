<script lang="ts">
  import type { AppCardData } from '#lib/api/types.ts';

  let { status, label }: { status: AppCardData['status']; label: string } = $props();
</script>

<span class="pill {status}">
  <span class="dot" aria-hidden="true"></span>
  {label}
</span>

<style>
  .pill {
    --tone: var(--idle);
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    padding: 0.2rem 0.7rem;
    border-radius: 999px;
    background: color-mix(in srgb, var(--tone) 13%, transparent);
    color: var(--tone);
    font-size: 0.82rem;
    font-weight: 600;
  }

  .up {
    --tone: var(--up);
  }

  .slow {
    --tone: var(--slow);
  }

  .down {
    --tone: var(--down);
  }

  .dot {
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--tone);
  }

  .not_installed .dot {
    background: transparent;
    border: 1.5px solid var(--tone);
  }

  /* Only an app that is down asks for attention. */
  .down .dot {
    animation: pulse 2s ease-out infinite;
  }

  @keyframes pulse {
    0% {
      box-shadow: 0 0 0 0 color-mix(in srgb, var(--tone) 70%, transparent);
    }
    70%,
    100% {
      box-shadow: 0 0 0 0.5rem transparent;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .down .dot {
      animation: none;
    }
  }
</style>
