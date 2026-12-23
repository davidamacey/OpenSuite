<script lang="ts">
  import House from '@lucide/svelte/icons/house';
  import { onMount, type Snippet } from 'svelte';
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
  import Backdrop from '#lib/components/Backdrop.svelte';
  import { periodOf, type Period } from '#lib/words.ts';
  import MomentDialog from './MomentDialog.svelte';

  let {
    title,
    signedIn = true,
    children
  }: { title: string; signedIn?: boolean; children: Snippet } = $props();

  const links = [
    { path: '/search', name: 'Search' },
    { path: '/ask', name: 'Ask' },
    { path: '/status', name: 'Status' }
  ] as const;

  // The clock is the visitor's: it is only read in the browser.
  let period = $state<Period | null>(null);

  onMount(() => {
    const read = () => (period = periodOf(new Date()));
    read();
    const clock = setInterval(read, 60_000);
    return () => clearInterval(clock);
  });

  async function signOut(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    // SvelteKit refuses a change with no content type from any origin but ORIGIN.
    await fetch('/v1/session', {
      method: 'DELETE',
      headers: { 'content-type': 'application/json' }
    }).catch(() => null);
    await goto(resolve('/'), { refreshAll: true });
  }
</script>

<svelte:head>
  <title>{title} · OpenSuite</title>
</svelte:head>

<Backdrop {period} />

<nav aria-label="Portal">
  <a class="chip" href={resolve('/')}><House size={18} aria-hidden="true" /> Home</a>
  {#if signedIn}
    {#each links as link (link.path)}
      <a
        class="chip"
        href={resolve(link.path)}
        aria-current={page.url.pathname === link.path ? 'page' : undefined}
      >
        {link.name}
      </a>
    {/each}
    {#if page.data.signOutUrl}
      <!-- Behind a gate the session is the gate's, so signing out happens there. -->
      <a class="chip" href={page.data.signOutUrl} rel="external">Sign out</a>
    {:else if page.data.signInRequired}
      <form method="POST" action="/signin?/signout" onsubmit={signOut}>
        <button class="chip">Sign out</button>
      </form>
    {/if}
  {/if}
</nav>

<main>
  <h1>{title}</h1>
  {@render children()}
</main>

<MomentDialog />

<style>
  nav,
  main {
    max-width: 75rem;
    margin: 0 auto;
    padding: 0 1rem;
  }

  nav {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.5rem;
    padding-top: 1rem;
  }

  main {
    padding-bottom: 4rem;
  }

  /* One row of five on a phone. */
  @media (max-width: 479.98px) {
    nav {
      flex-wrap: nowrap;
      gap: 0.3rem;
      padding: 0.75rem 0.5rem 0;
    }

    nav .chip {
      gap: 0.25rem;
      padding: 0 0.65rem;
      font-size: 0.85rem;
      white-space: nowrap;
    }
  }

  /* A pane of the same glass: the heading stays readable over a moon or a bright star. */
  h1 {
    width: fit-content;
    margin: 1.25rem auto 1rem;
    padding: 0.2rem 1.25rem;
    background: var(--glass);
    border-radius: 999px;
    backdrop-filter: blur(14px);
    font-size: clamp(2rem, 6vw, 2.75rem);
    line-height: 1.1;
    letter-spacing: -0.02em;
    text-align: center;
    text-shadow: 0 1px 12px rgb(0 0 0 / 45%);
  }

  /* The portal's shared pieces of glass. */
  :global(.panel) {
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 1.25rem;
    backdrop-filter: blur(16px);
  }

  :global(.chip) {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    gap: 0.4rem;
    min-height: 2.75rem;
    padding: 0 1rem;
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 999px;
    backdrop-filter: blur(16px);
    color: var(--text);
    font: inherit;
    font-size: 0.92rem;
    font-weight: 600;
    text-decoration: none;
    cursor: pointer;
  }

  :global(.chip[aria-current]),
  :global(.chip.primary) {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }

  :global(.notice) {
    width: fit-content;
    max-width: 100%;
    margin: 1rem auto;
    padding: 0.7rem 1.2rem;
    text-align: center;
  }
</style>
