<script lang="ts">
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
  import CamerasNow from '#lib/components/portal/CamerasNow.svelte';
  import FacetBar from '#lib/components/portal/FacetBar.svelte';
  import MomentCard from '#lib/components/portal/MomentCard.svelte';
  import PortalShell from '#lib/components/portal/PortalShell.svelte';
  import QueryBar from '#lib/components/portal/QueryBar.svelte';
  import { indexAge } from '#lib/portal/format.ts';
  import { appName } from '#lib/portal/labels.ts';
  import { toParams } from '#lib/portal/query.ts';
  import { appendMoments } from '#lib/portal/results.ts';
  import type { Refusal, SearchResult } from '#lib/portal/types.ts';

  let { data } = $props();

  // Starts again from the server's page each time the search changes.
  let shown = $derived({
    moments: data.result?.moments ?? [],
    cursor: data.result?.next_cursor ?? null,
    problem: ''
  });
  let loading = $state(false);

  async function loadMore(event: MouseEvent): Promise<void> {
    event.preventDefault();
    if (loading || !shown.cursor) return;
    const search = data;
    loading = true;
    try {
      const answer = await fetch(`/v1/search?${toParams(data.query, shown.cursor)}`);
      if (answer.status === 401) {
        const here = encodeURIComponent(page.url.pathname + page.url.search);
        await goto(resolve(`/signin?next=${here}`));
        return;
      }
      const body: unknown = await answer.json();
      if (data !== search) return;
      if (!answer.ok) {
        shown = { ...shown, problem: (body as Refusal).message };
        return;
      }
      const next = body as SearchResult;
      shown = {
        moments: appendMoments(shown.moments, next.moments),
        cursor: next.next_cursor,
        problem: ''
      };
    } catch {
      if (data === search) shown = { ...shown, problem: 'Could not load more. Try again.' };
    } finally {
      loading = false;
    }
  }
</script>

<PortalShell title="Search">
  <QueryBar mode="search" query={data.query} />

  {#if data.query.q}
    <FacetBar query={data.query} facets={data.result?.facets ?? null} />
    <CamerasNow q={data.query.q} app={data.query.app} />
  {/if}

  {#if data.problem}
    <p class="notice panel" role="alert">{data.problem}</p>
  {:else if data.result}
    {#if data.result.partial.length}
      <p class="notice panel" role="status">
        {data.result.partial.map(appName).join(' and ')} did not answer in time, so some moments may be
        missing.
      </p>
    {/if}
    <div class="grid">
      {#each shown.moments as moment (moment.key)}
        <MomentCard {moment} />
      {/each}
    </div>
    {#if !shown.moments.length}
      <p class="notice panel" role="status">Nothing matches “{data.query.q}”.</p>
    {/if}
    {#if shown.problem}
      <p class="notice panel" role="alert">{shown.problem}</p>
    {/if}
    {#if shown.cursor}
      <p class="more">
        <a
          class="chip"
          href={resolve(`/search?${toParams(data.query, shown.cursor)}`)}
          onclick={loadMore}
        >
          {loading ? 'Loading' : 'Load more'}
        </a>
      </p>
    {/if}
    <p class="notice panel age">{indexAge(data.result.index_age_s)}</p>
  {:else}
    <p class="notice panel">Find what was said, heard or seen in your recordings and photos.</p>
  {/if}
</PortalShell>

<style>
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 28rem), 1fr));
    gap: 1rem;
    margin-top: 1.25rem;
  }

  .more {
    display: flex;
    justify-content: center;
  }

  .age {
    color: var(--soft);
    font-size: 0.82rem;
  }
</style>
