<script lang="ts">
  import type { AskState } from '#lib/portal/ask.ts';
  import AnswerText from './AnswerText.svelte';

  let { answer }: { answer: AskState } = $props();

  const writing = $derived(answer.phase === 'waiting' || answer.phase === 'answering');
</script>

<section class="answer panel" aria-label="Answer" aria-live="polite" aria-busy={writing}>
  {#if answer.text}
    <AnswerText text={answer.text} moments={answer.moments} />
  {:else if writing}
    <p class="waiting">
      {answer.moments.length ? 'Writing the answer' : 'Looking through your archive'}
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

  .failure {
    color: var(--slow);
  }

  .failure:not(:first-child) {
    margin-top: 0.75rem;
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
