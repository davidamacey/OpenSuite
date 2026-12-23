<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import AppCard from '#lib/components/AppCard.svelte';
  import Backdrop from '#lib/components/Backdrop.svelte';
  import SearchBox from '#lib/components/SearchBox.svelte';
  import { filterGroups } from '#lib/filter.ts';
  import { createLivePage } from '#lib/live.svelte.ts';
  import { checkedAgo, clockTime, greeting, periodOf } from '#lib/words.ts';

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

<Backdrop period={now ? periodOf(now) : null} />

<header>
  {#if data.signOutUrl}
    <a class="signout" href={data.signOutUrl} rel="external">Sign out</a>
  {/if}
  <p class="suite">{title}</p>
  <h1>{now ? greeting(now) : 'Welcome home'}</h1>
  <p class="time">{now ? clockTime(now) : ' '}</p>
  <SearchBox bind:value={query} />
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
    max-width: 75rem;
    margin: 0 auto;
    padding: 0 1.25rem;
  }

  header {
    padding-top: clamp(2.5rem, 8vh, 5.5rem);
    text-align: center;
    text-shadow: 0 1px 12px rgb(0 0 0 / 45%);
  }

  .signout {
    position: absolute;
    top: 1rem;
    right: 1rem;
    display: inline-flex;
    align-items: center;
    min-height: 2.75rem;
    padding: 0 1rem;
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 999px;
    backdrop-filter: blur(16px);
    color: var(--text);
    font-size: 0.92rem;
    font-weight: 600;
    text-decoration: none;
  }

  .suite {
    margin: 0;
    color: var(--text);
    font-size: 0.82rem;
    font-weight: 600;
    letter-spacing: 0.22em;
    text-transform: uppercase;
  }

  h1 {
    margin: 0.6rem 0 0;
    font-size: clamp(2.5rem, 8vw, 4.25rem);
    font-weight: 700;
    line-height: 1.08;
    letter-spacing: -0.03em;
  }

  .time {
    margin: 0.5rem 0 0;
    font-size: clamp(1.25rem, 3vw, 1.6rem);
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }

  main {
    padding-bottom: 4rem;
  }

  section {
    --tint: var(--media);
    margin-top: 3rem;
  }

  section.house {
    --tint: var(--house);
  }

  section.docs_tools {
    --tint: var(--docs);
  }

  /* A small pane of the same glass: headings scroll across bright parts of the painting. */
  h2 {
    width: fit-content;
    margin: 0 0 1rem;
    padding: 0.3rem 0.85rem;
    background: var(--glass);
    border-radius: 999px;
    backdrop-filter: blur(14px);
    color: var(--soft);
    font-size: 0.78rem;
    font-weight: 600;
    letter-spacing: 0.18em;
    text-transform: uppercase;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 21rem), 1fr));
    gap: 1.25rem;
  }

  .notice {
    width: fit-content;
    margin: 2rem auto 0;
    padding: 0.6rem 1.1rem;
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 999px;
    text-align: center;
  }
</style>
