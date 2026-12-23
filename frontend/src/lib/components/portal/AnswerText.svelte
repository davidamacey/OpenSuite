<script lang="ts">
  import { answerBlocks, type Block, type Inline } from '#lib/portal/markdown.ts';
  import type { Moment } from '#lib/portal/types.ts';
  import { showSource } from './elements';

  let { text, moments }: { text: string; moments: Moment[] } = $props();

  const content = $derived(answerBlocks(text, moments.length));
</script>

{#snippet inline(parts: Inline[])}
  {#each parts as part, index (index)}
    {#if 'text' in part}{part.text}{:else if 'break' in part}<br />{:else if 'cite' in part}<a
        class="cite"
        href="#source-{part.cite}"
        aria-label="Source {part.cite}: {moments[part.cite - 1]!.asset.title}"
        onclick={(event) => showSource(event, `source-${part.cite}`)}
      >
        {part.cite}
      </a>{:else if part.mark === 'strong'}<strong>{@render inline(part.of)}</strong>{:else}<em>
        {@render inline(part.of)}
      </em>{/if}
  {/each}
{/snippet}

{#snippet block(content: Block[])}
  {#each content as part, index (index)}
    {#if part.kind === 'list'}
      <svelte:element
        this={part.ordered ? 'ol' : 'ul'}
        start={part.ordered ? part.start : undefined}
      >
        {#each part.items as item, at (at)}
          <li>{@render block(item)}</li>
        {/each}
      </svelte:element>
    {:else}
      <p class={{ verbatim: part.kind === 'verbatim' }}>{@render inline(part.of)}</p>
    {/if}
  {/each}
{/snippet}

<div class="text">
  {@render block(content)}
</div>

<style>
  .text {
    font-size: 1.08rem;
    line-height: 1.7;
  }

  p,
  ul,
  ol {
    margin: 0;
  }

  ul,
  ol {
    padding-left: 1.5rem;
  }

  .text > :global(* + *) {
    margin-top: 0.75rem;
  }

  .verbatim {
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
</style>
