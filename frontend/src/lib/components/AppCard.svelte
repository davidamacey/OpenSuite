<script lang="ts">
  import ArrowUpRight from '@lucide/svelte/icons/arrow-up-right';
  import type { AppCardData } from '$lib/api/types';
  import AppIcon from './AppIcon.svelte';

  let { app, checked }: { app: AppCardData; checked: string } = $props();
</script>

<article class="card" data-app={app.id} data-status={app.status}>
  <div class="head">
    <span class="tile"><AppIcon name={app.icon} /></span>
    <h3>{app.name}</h3>
  </div>
  <p class="description">{app.description}</p>
  <p class="state">
    <span class="light {app.status}" aria-hidden="true"></span>
    <span class="label">{app.status_label}</span>
    <span class="checked">{checked}</span>
  </p>
  {#if app.url}
    <a class="open" href={app.url} target="_blank" rel="external noopener noreferrer">
      Open <span class="hidden">{app.name}</span>
      <ArrowUpRight size={18} aria-hidden="true" />
    </a>
  {:else}
    <span class="open off" aria-disabled="true">Not set up yet</span>
  {/if}
</article>

<style>
  .card {
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
    padding: 1.15rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 1.1rem;
    box-shadow: var(--shadow);
  }

  .head {
    display: flex;
    align-items: center;
    gap: 0.8rem;
  }

  .tile {
    display: grid;
    flex: none;
    place-items: center;
    width: 3rem;
    height: 3rem;
    border-radius: 0.85rem;
    color: var(--tint);
    background: color-mix(in srgb, var(--tint) 13%, transparent);
  }

  h3 {
    margin: 0;
    font-size: 1.1rem;
    line-height: 1.3;
  }

  p {
    margin: 0;
  }

  .description {
    flex: 1;
    color: var(--muted);
  }

  .state {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    column-gap: 0.45rem;
    font-size: 0.9rem;
  }

  .label {
    font-weight: 600;
  }

  .checked {
    color: var(--muted);
  }

  .light {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 50%;
    background: var(--idle);
    box-shadow: 0 0 0 0.22rem color-mix(in srgb, var(--idle) 22%, transparent);
  }

  .light.up {
    background: var(--up);
    box-shadow: 0 0 0 0.22rem color-mix(in srgb, var(--up) 22%, transparent);
  }

  .light.slow {
    background: var(--slow);
    box-shadow: 0 0 0 0.22rem color-mix(in srgb, var(--slow) 22%, transparent);
  }

  .light.down {
    background: var(--down);
    box-shadow: 0 0 0 0.22rem color-mix(in srgb, var(--down) 22%, transparent);
  }

  .light.not_installed {
    background: transparent;
    border: 2px solid var(--idle);
    box-shadow: none;
  }

  .open {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.3rem;
    min-height: 3rem;
    border-radius: 0.75rem;
    background: var(--accent);
    color: var(--on-accent);
    font-weight: 600;
    text-decoration: none;
  }

  a.open:hover {
    background: var(--accent-hover);
  }

  .open.off {
    background: transparent;
    border: 1px dashed var(--border);
    color: var(--muted);
    font-weight: 500;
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
