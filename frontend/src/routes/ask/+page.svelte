<script lang="ts">
  import { onDestroy } from 'svelte';
  import { afterNavigate, goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
  import AskAnswer from '#lib/components/portal/AskAnswer.svelte';
  import CamerasNow from '#lib/components/portal/CamerasNow.svelte';
  import MomentCard from '#lib/components/portal/MomentCard.svelte';
  import PortalShell from '#lib/components/portal/PortalShell.svelte';
  import QueryBar from '#lib/components/portal/QueryBar.svelte';
  import {
    applyAskEvent,
    citedOrder,
    endAsk,
    failAsk,
    newAsk,
    type AskState
  } from '#lib/portal/ask.ts';
  import { askBody, readQuery, type SearchState } from '#lib/portal/query.ts';
  import { readAskEvents } from '#lib/portal/sse.ts';
  import type { Refusal } from '#lib/portal/types.ts';

  const query = $derived(readQuery(page.url.searchParams));
  let answer = $state<AskState | null>(null);
  let running: AbortController | undefined;
  // Set with the answer, so a preview's address over it does not start the strip again.
  let asked = $state<SearchState | null>(null);

  // The cards of what the answer cites come first, in its order; the other matches follow.
  const sources = $derived(answer?.moments.map((moment, i) => ({ moment, number: i + 1 })) ?? []);
  const cited = $derived(
    answer
      ? citedOrder(answer.text, answer.moments.length).map((number) => sources[number - 1]!)
      : []
  );
  const others = $derived(sources.filter((source) => !cited.includes(source)));

  async function ask(question: SearchState, signal: AbortSignal): Promise<void> {
    let current = newAsk();
    const show = (next: AskState) => {
      // A newer question owns the page.
      if (!signal.aborted) answer = current = next;
    };
    show(current);
    try {
      const response = await fetch('/v1/ask', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(askBody(question)),
        signal
      });
      if (response.status === 401) {
        const here = encodeURIComponent(page.url.pathname + page.url.search);
        await goto(resolve(`/signin?next=${here}`));
        return;
      }
      if (!response.ok || !response.body) {
        const refusal = (await response.json().catch(() => null)) as Refusal | null;
        show(failAsk(current, refusal?.message));
        return;
      }
      for await (const event of readAskEvents(response.body)) show(applyAskEvent(current, event));
      show(endAsk(current));
    } catch {
      show(endAsk(current));
    }
  }

  // Runs on arrival and on every new question; a preview opened over the answer is not one.
  afterNavigate(() => {
    running?.abort();
    answer = null;
    asked = query.q ? query : null;
    if (!query.q) return;
    running = new AbortController();
    void ask(query, running.signal);
  });

  onDestroy(() => running?.abort());
</script>

<PortalShell title="Ask">
  <QueryBar mode="ask" {query} />
  <noscript><p class="notice panel">Asking needs JavaScript. Search works without it.</p></noscript>

  {#if asked}
    <CamerasNow q={asked.q} app={asked.app} />
  {/if}

  {#if answer}
    <AskAnswer {answer} />
    {#if cited.length}
      <h2>Where this comes from</h2>
      <div class="grid">
        {#each cited as { moment, number } (moment.key)}
          <MomentCard {moment} {number} visual />
        {/each}
      </div>
    {/if}
    {#if others.length}
      <h2>{cited.length ? 'Also matched' : 'What matches'}</h2>
      <div class="grid">
        {#each others as { moment, number } (moment.key)}
          <MomentCard {moment} {number} />
        {/each}
      </div>
    {/if}
  {:else}
    <p class="notice panel">
      Ask about anything in your recordings and photos. The answer shows where it found it.
    </p>
  {/if}
</PortalShell>

<style>
  h2 {
    width: fit-content;
    margin: 2rem auto 0;
    padding: 0.3rem 0.85rem;
    background: var(--glass-strong);
    border-radius: 999px;
    color: var(--soft);
    font-size: 0.78rem;
    font-weight: 600;
    letter-spacing: 0.18em;
    text-transform: uppercase;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 28rem), 1fr));
    gap: 1rem;
    margin-top: 1rem;
  }
</style>
