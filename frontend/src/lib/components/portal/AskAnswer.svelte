<script lang="ts">
  import { resolve } from '$app/paths';
  import { citeSegments, type AskState } from '#lib/portal/ask.ts';
  import { momentHref } from '#lib/portal/results.ts';
  import type { Moment } from '#lib/portal/types.ts';
  import { openPreview } from './preview';

  let { answer }: { answer: AskState } = $props();

  const segments = $derived(citeSegments(answer.text, answer.moments.length));
  const writing = $derived(answer.phase === 'waiting' || answer.phase === 'answering');
</script>

{#snippet citation(number: number, moment: Moment)}
  <a
    class="cite"
    href={resolve(momentHref(moment))}
    aria-label="Source {number}: {moment.asset.title}"
    onclick={(event) => openPreview(event, moment)}
  >
    {number}
  </a>
{/snippet}

<section class="answer panel" aria-label="Answer" aria-live="polite" aria-busy={writing}>
  {#if answer.text}
    <p class="text">
      {#each segments as segment, index (index)}
        {#if 'text' in segment}{segment.text}{:else}
          {@render citation(segment.cite, answer.moments[segment.cite - 1]!)}
        {/if}
      {/each}
    </p>
  {:else if writing}
    <p class="waiting">
      {answer.moments.length ? 'Glimmer is thinking' : 'Looking through your archive'}
    </p>
  {/if}
  {#if answer.failure}
    <p class="failure" role="status">{answer.failure}</p>
  {/if}
</section>

<style>
  .answer {
    max-width: 46rem;
    margin: 1.5rem auto 0;
    padding: 1.25rem 1.4rem;
    overflow-wrap: anywhere;
  }

  p {
    margin: 0;
  }

  .text {
    font-size: 1.08rem;
    line-height: 1.7;
    white-space: pre-wrap;
  }

  .cite {
    display: inline-block;
    min-width: 1.75rem;
    margin: 0 0.1rem;
    border-radius: 0.45rem;
    background: var(--accent);
    color: var(--on-accent);
    font-size: 0.85rem;
    font-weight: 700;
    line-height: 1.75rem;
    text-align: center;
    text-decoration: none;
  }

  .text + .failure {
    margin-top: 0.75rem;
  }

  .failure {
    color: var(--slow);
  }

  .waiting {
    color: var(--soft);
    animation: breathe 1.6s ease-in-out infinite alternate;
  }

  @keyframes breathe {
    to {
      opacity: 0.6;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .waiting {
      animation: none;
    }
  }
</style>
