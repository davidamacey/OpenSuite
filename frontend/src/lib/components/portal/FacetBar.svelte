<script lang="ts">
  import { resolve } from '$app/paths';
  import { appName, KIND_LABELS } from '#lib/portal/labels.ts';
  import {
    toParams,
    toggleApp,
    toggleKind,
    toggleSpeaker,
    toggleYear,
    yearOf,
    type SearchState
  } from '#lib/portal/query.ts';
  import type { ProducerKey, SearchKind, SearchResult } from '#lib/portal/types.ts';

  let { query, facets }: { query: SearchState; facets: SearchResult['facets'] | null } = $props();

  type Chip = { label: string; count: number | undefined; on: boolean; next: SearchState };

  // A chip that is on stays, even when no result counts towards it, so it can be turned off.
  function values(found: { value: string; count: number }[], active: string | null) {
    if (!active || found.some((facet) => facet.value === active)) return found;
    return [...found, { value: active, count: 0 }];
  }

  const groups = $derived<{ name: string; chips: Chip[] }[]>([
    {
      name: 'Kind',
      chips: (Object.keys(KIND_LABELS) as SearchKind[]).map((kind) => ({
        label: KIND_LABELS[kind],
        count: facets?.kind.find((facet) => facet.value === kind)?.count,
        on: query.kind.includes(kind),
        next: toggleKind(query, kind)
      }))
    },
    {
      name: 'App',
      chips: values(facets?.app ?? [], query.app).map(({ value: app, count }) => ({
        label: appName(app),
        count,
        on: query.app === app,
        next: toggleApp(query, app as ProducerKey)
      }))
    },
    {
      name: 'Year',
      chips: values(facets?.year ?? [], yearOf(query)).map(({ value: year, count }) => ({
        label: year,
        count,
        on: yearOf(query) === year,
        next: toggleYear(query, year)
      }))
    },
    {
      name: 'Speaker',
      chips: values(facets?.speaker ?? [], query.speaker).map(({ value: speaker, count }) => ({
        label: speaker,
        count,
        on: query.speaker === speaker,
        next: toggleSpeaker(query, speaker)
      }))
    }
  ]);
</script>

<div class="facets">
  {#each groups as group (group.name)}
    {#if group.chips.length}
      <div class="row" role="group" aria-label={group.name}>
        {#each group.chips as chip (chip.label)}
          <a
            class="chip"
            href={resolve(`/search?${toParams(chip.next)}`)}
            aria-current={chip.on ? 'true' : undefined}
            data-sveltekit-noscroll
            data-sveltekit-keepfocus
          >
            {chip.label}
            {#if chip.count}<span class="count">{chip.count}</span>{/if}
          </a>
        {/each}
      </div>
    {/if}
  {/each}
  {#if facets}
    <p class="hint">Numbers are counted in the top results.</p>
  {/if}
</div>

<style>
  .facets {
    margin-top: 1.25rem;
  }

  /* A long row scrolls inside itself: the page never scrolls sideways. */
  .row {
    display: flex;
    gap: 0.5rem;
    overflow-x: auto;
    padding: 0.3rem;
    scrollbar-width: thin;
  }

  /* A finger needs no scrollbar. */
  @media (hover: none) {
    .row {
      scrollbar-width: none;
    }
  }

  /* Centred while it fits, and still scrollable from the first chip when it does not. */
  .row > :first-child {
    margin-left: auto;
  }

  .row > :last-child {
    margin-right: auto;
  }

  .count {
    font-weight: 500;
    opacity: 0.85;
  }

  .hint {
    width: fit-content;
    margin: 0.25rem auto 0;
    padding: 0.1rem 0.7rem;
    background: var(--glass-strong);
    border-radius: 999px;
    color: var(--soft);
    font-size: 0.78rem;
  }
</style>
