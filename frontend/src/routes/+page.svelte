<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import Search from '@lucide/svelte/icons/search';
  import AppCard from '$lib/components/AppCard.svelte';
  import { filterGroups } from '$lib/filter';
  import { createLivePage } from '$lib/live.svelte';
  import { checkedAgo, greeting } from '$lib/words';

  let { data } = $props();

  const live = createLivePage(untrack(() => data.page));
  let query = $state('');
  // The clock is the visitor's: it is only read in the browser, never while the server renders.
  let now = $state<Date | null>(null);

  const groups = $derived(filterGroups(live.page?.groups ?? [], query));
  const title = $derived(live.page?.title ?? 'OpenSuite');

  onMount(() => {
    now = new Date();
    const clock = setInterval(() => (now = new Date()), 5000);
    const stop = live.start();
    return () => {
      clearInterval(clock);
      stop();
    };
  });
</script>

<svelte:head>
  <title>{title} · Home</title>
</svelte:head>

<header>
  <p class="suite">{title}</p>
  <h1>{now ? greeting(now) : 'Welcome home'}</h1>
  <p class="lead">Everything that runs at home, in one place.</p>
  <label class="search">
    <Search size={20} aria-hidden="true" />
    <span class="hidden">Search apps</span>
    <input type="search" placeholder="Search apps" autocomplete="off" bind:value={query} />
  </label>
</header>

<main>
  {#if live.stale}
    <p class="notice" role="status">
      {live.page
        ? 'The server is not answering. This is the last thing it said.'
        : 'The server is not answering yet. Trying again.'}
    </p>
  {/if}

  {#each groups as group (group.id)}
    <section class={group.id} aria-labelledby="group-{group.id}">
      <h2 id="group-{group.id}">{group.name}</h2>
      <div class="grid">
        {#each group.apps as app (app.id)}
          <AppCard {app} checked={now ? checkedAgo(app.checked_at, now) : ''} />
        {/each}
      </div>
    </section>
  {:else}
    {#if live.page}
      <p class="notice" role="status">No app matches “{query}”.</p>
    {/if}
  {/each}
</main>

<style>
  header,
  main {
    max-width: 72rem;
    margin: 0 auto;
    padding: 0 1rem;
  }

  header {
    padding-top: 2.5rem;
    text-align: center;
  }

  .suite {
    margin: 0;
    color: var(--accent);
    font-size: 0.85rem;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }

  h1 {
    margin: 0.3rem 0 0;
    font-family: ui-serif, Georgia, 'Times New Roman', serif;
    font-size: clamp(2.1rem, 7vw, 3.2rem);
    font-weight: 600;
    line-height: 1.15;
  }

  .lead {
    margin: 0.4rem 0 0;
    color: var(--muted);
  }

  .search {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    max-width: 30rem;
    min-height: 3.25rem;
    margin: 1.5rem auto 0;
    padding: 0 1.1rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 999px;
    box-shadow: var(--shadow);
    color: var(--muted);
  }

  .search:focus-within {
    border-color: var(--accent);
    outline: 2px solid var(--accent);
  }

  input {
    flex: 1;
    min-width: 0;
    height: 3rem;
    background: none;
    border: 0;
    outline: none;
    color: var(--text);
    font: inherit;
  }

  main {
    padding-bottom: 3rem;
  }

  section {
    --tint: var(--media);
    margin-top: 2.25rem;
  }

  section.house {
    --tint: var(--house);
  }

  section.docs_tools {
    --tint: var(--docs);
  }

  h2 {
    margin: 0 0 0.9rem;
    font-size: 1.2rem;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 19rem), 1fr));
    gap: 1rem;
  }

  .notice {
    margin: 2rem 0 0;
    text-align: center;
    color: var(--muted);
  }

  .hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
</style>
