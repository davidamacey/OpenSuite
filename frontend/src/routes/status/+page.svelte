<script lang="ts">
  import { onMount } from 'svelte';
  import { refreshAll } from '$app/navigation';
  import PortalShell from '#lib/components/portal/PortalShell.svelte';
  import StatusPill from '#lib/components/StatusPill.svelte';
  import { dateTime } from '#lib/portal/format.ts';
  import { APP_NAMES, SOURCE_STATES } from '#lib/portal/labels.ts';
  import type { SourceStatus } from '#lib/portal/types.ts';

  let { data } = $props();

  // The pill's colours are Home's: green, amber, red and grey.
  const tones = {
    ok: 'up',
    never: 'not_installed',
    backing_off: 'slow',
    auth_failed: 'down',
    delete_guard: 'slow'
  } as const satisfies Record<SourceStatus['state'], string>;

  onMount(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') void refreshAll();
    }, 15_000);
    return () => clearInterval(timer);
  });
</script>

<PortalShell title="Index status">
  {#if data.problem}
    <p class="notice panel" role="alert">{data.problem}</p>
  {:else if data.sources?.length}
    <div class="grid">
      {#each data.sources as source (`${source.app}/${source.account}`)}
        <article class="panel" data-source={source.app} data-state={source.state}>
          <h2>{APP_NAMES[source.app]}</h2>
          <p class="account">{source.account}</p>
          <StatusPill status={tones[source.state]} label={SOURCE_STATES[source.state]} />
          <dl>
            <dt>Last synced</dt>
            <dd>{dateTime(source.last_success_at)}</dd>
            {#if source.state !== 'ok'}
              <dt>Last tried</dt>
              <dd>{dateTime(source.last_attempt_at)}</dd>
            {/if}
            {#if source.next_attempt_at}
              <dt>Next try</dt>
              <dd>{dateTime(source.next_attempt_at)}</dd>
            {/if}
            <dt>Recordings and photos</dt>
            <dd>{source.asset_count.toLocaleString('en')}</dd>
            <dt>Searchable lines</dt>
            <dd>{source.item_count.toLocaleString('en')}</dd>
          </dl>
        </article>
      {/each}
    </div>
  {:else}
    <p class="notice panel">No app is being indexed yet.</p>
  {/if}
</PortalShell>

<style>
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 21rem), 1fr));
    gap: 1rem;
  }

  article {
    padding: 1.25rem;
    overflow-wrap: anywhere;
  }

  h2 {
    margin: 0;
    font-size: 1.12rem;
  }

  .account {
    margin: 0 0 0.6rem;
    color: var(--soft);
    font-size: 0.9rem;
  }

  dl {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.35rem 1rem;
    margin: 0.9rem 0 0;
    font-size: 0.92rem;
  }

  dt {
    color: var(--soft);
  }

  dd {
    margin: 0;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
</style>
