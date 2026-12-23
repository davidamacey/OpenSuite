<script lang="ts">
  import ArrowUpRight from '@lucide/svelte/icons/arrow-up-right';
  import { resolve } from '$app/paths';
  import { dateTime, shortDate, timecode } from '#lib/portal/format.ts';
  import { APP_NAMES, REASON_LABELS } from '#lib/portal/labels.ts';
  import { markedSegments } from '#lib/portal/marks.ts';
  import { momentHref } from '#lib/portal/results.ts';
  import type { Moment } from '#lib/portal/types.ts';
  import { openPreview } from './preview';
  import Thumb from './Thumb.svelte';

  let {
    moment,
    number,
    visual = false
  }: { moment: Moment; number?: number; visual?: boolean } = $props();

  const timed = $derived(moment.asset.kind !== 'photo');
  // A moment without a picture, or with one that does not load, has no picture area.
  let pictured = $derived<boolean>(moment.has_thumbnail);
  // A cited moment leads with its picture and says the time of day, not the date alone.
  const wide = $derived(visual && pictured);
  const taken = $derived(moment.asset.captured_at);
  const when = $derived(visual && taken ? dateTime(taken) : shortDate(taken));
  const people = $derived([...new Set([moment.speaker, moment.person].filter(Boolean))]);
</script>

<article
  class={['card', 'panel', { bare: !pictured }]}
  data-moment={moment.key}
  id={number ? `source-${number}` : undefined}
>
  <div class={['head', { stacked: wide }]}>
    {#if pictured}
      <Thumb asset={moment.asset} {wide} onbroken={() => (pictured = false)} />
    {/if}
    <div class="about">
      <h2>
        <!-- Stretched over the whole card, so a thumb can tap anywhere. -->
        <a
          class="preview"
          href={resolve(momentHref(moment))}
          onclick={(event) => openPreview(event, moment)}
        >
          {#if number}<span class="number">{number}</span>{/if}
          {moment.asset.title}
        </a>
      </h2>
      <p class="where">
        <span class="app">{APP_NAMES[moment.asset.app]}</span>
        {#if timed}<span>at {timecode(moment.start_s)}</span>{/if}
        <span>{when}</span>
      </p>
    </div>
  </div>
  {#if moment.snippet}
    <p class="snippet">
      {#each markedSegments(moment.snippet, moment.marks) as segment, index (index)}
        {#if segment.marked}<mark>{segment.text}</mark>{:else}{segment.text}{/if}
      {/each}
    </p>
  {/if}
  <div class="foot">
    <ul aria-label="Why it matched">
      {#each people as person (person)}<li class="person">{person}</li>{/each}
      {#each moment.reasons as reason (reason)}<li>{REASON_LABELS[reason]}</li>{/each}
    </ul>
    {#if moment.open}
      <a class="chip open" href={moment.open} target="_blank" rel="external noopener noreferrer">
        Open in app <span class="visually-hidden">: {moment.asset.title}</span>
        <ArrowUpRight size={16} aria-hidden="true" />
      </a>
    {/if}
  </div>
</article>

<style>
  .card {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
    min-width: 0;
    padding: 1rem;
    overflow-wrap: anywhere;
    transition:
      transform 180ms ease,
      border-color 180ms ease;
  }

  @media (hover: hover) {
    .card:hover {
      transform: translateY(-2px);
      border-color: rgb(255 255 255 / 28%);
    }
  }

  .card:focus-within {
    border-color: var(--accent);
  }

  @media (prefers-reduced-motion: reduce) {
    .card {
      transition: none;
    }

    .card:hover {
      transform: none;
    }
  }

  /* Keeps its own height beside a taller card with a picture, rather than stretch around nothing. */
  .bare {
    align-self: start;
  }

  .head {
    display: flex;
    gap: 0.9rem;
  }

  .stacked {
    flex-direction: column;
  }

  .about {
    min-width: 0;
  }

  h2,
  p,
  ul {
    margin: 0;
  }

  h2 {
    font-size: 1.05rem;
    line-height: 1.35;
  }

  .preview {
    color: var(--text);
    text-decoration: none;
  }

  .preview::after {
    content: '';
    position: absolute;
    inset: 0;
    border-radius: 1.25rem;
  }

  .number {
    display: inline-block;
    min-width: 1.5rem;
    margin-right: 0.25rem;
    border-radius: 0.4rem;
    background: var(--accent);
    color: var(--on-accent);
    font-size: 0.85rem;
    text-align: center;
  }

  .where {
    display: flex;
    flex-wrap: wrap;
    gap: 0.2rem 0.7rem;
    margin-top: 0.35rem;
    color: var(--soft);
    font-size: 0.85rem;
    font-variant-numeric: tabular-nums;
  }

  .app {
    color: var(--media);
    font-weight: 600;
  }

  .snippet {
    color: var(--soft);
  }

  /* A little wider than the words, so all of the dark text sits on the light mark. */
  mark {
    padding: 1px 2px;
    background: var(--accent);
    color: var(--on-accent);
  }

  .foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    margin-top: auto;
  }

  ul {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    padding: 0;
    list-style: none;
  }

  li {
    padding: 0.1rem 0.6rem;
    border: 1px solid var(--edge);
    border-radius: 999px;
    color: var(--soft);
    font-size: 0.78rem;
  }

  .person {
    color: var(--house);
    font-weight: 600;
  }

  /* Above the stretched preview link. */
  .open {
    position: relative;
    z-index: 1;
    margin-left: auto;
  }
</style>
