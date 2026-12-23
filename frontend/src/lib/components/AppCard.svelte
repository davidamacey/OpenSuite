<script lang="ts">
  import ArrowUpRight from '@lucide/svelte/icons/arrow-up-right';
  import type { AppCardData } from '#lib/api/types.ts';
  import AppIcon from './AppIcon.svelte';
  import StatusPill from './StatusPill.svelte';

  let { app, checked }: { app: AppCardData; checked: string } = $props();
</script>

<article class={['card', app.url && 'openable']} data-app={app.id} data-status={app.status}>
  <div class="head">
    <span class="tile"><AppIcon name={app.icon} /></span>
    <h3>{app.name}</h3>
  </div>
  <p class="description">{app.description}</p>
  <p class="state">
    <StatusPill status={app.status} label={app.status_label} />
    <span class="checked">{checked}</span>
  </p>
  {#if app.url}
    <!-- The link is stretched over the whole card, so a thumb can tap anywhere. -->
    <a class="open" href={app.url} target="_blank" rel="external noopener noreferrer">
      Open <span class="visually-hidden">{app.name}</span>
      <ArrowUpRight size={18} aria-hidden="true" />
    </a>
  {:else}
    <span class="open off" aria-disabled="true">Not set up yet</span>
  {/if}
</article>

<style>
  .card {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
    padding: 1.4rem;
    background: var(--glass);
    border: 1px solid var(--edge);
    border-radius: 1.25rem;
    backdrop-filter: blur(18px) saturate(130%);
    transition:
      transform 180ms ease,
      box-shadow 180ms ease,
      border-color 180ms ease;
  }

  @media (hover: hover) {
    .card.openable:hover {
      transform: translateY(-3px);
      border-color: rgb(255 255 255 / 28%);
      box-shadow: 0 1rem 2.5rem rgb(0 0 0 / 40%);
    }
  }

  .card:focus-within {
    border-color: var(--accent);
  }

  .head {
    display: flex;
    align-items: center;
    gap: 1rem;
  }

  .tile {
    display: grid;
    flex: none;
    place-items: center;
    width: 3.5rem;
    height: 3.5rem;
    border: 1px solid color-mix(in srgb, var(--tint) 30%, transparent);
    border-radius: 1.1rem;
    background: linear-gradient(
      145deg,
      color-mix(in srgb, var(--tint) 30%, transparent),
      color-mix(in srgb, var(--tint) 9%, transparent)
    );
    color: var(--tint);
  }

  h3 {
    margin: 0;
    font-size: 1.12rem;
    font-weight: 600;
    line-height: 1.3;
    letter-spacing: -0.01em;
  }

  p {
    margin: 0;
  }

  .description {
    flex: 1;
    color: var(--soft);
    font-size: 0.96rem;
  }

  .state {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.35rem 0.6rem;
  }

  .checked {
    color: var(--soft);
    font-size: 0.8rem;
  }

  .open {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.3rem;
    min-height: 3rem;
    border: 1px solid var(--edge);
    border-radius: 0.85rem;
    background: rgb(255 255 255 / 9%);
    color: var(--text);
    font-weight: 600;
    text-decoration: none;
    transition:
      background-color 180ms ease,
      color 180ms ease;
  }

  a.open::after {
    content: '';
    position: absolute;
    inset: 0;
    border-radius: 1.25rem;
  }

  .card:hover a.open,
  a.open:focus-visible {
    background: var(--accent);
    color: var(--on-accent);
  }

  .open.off {
    background: none;
    border-style: dashed;
    color: var(--soft);
    font-weight: 500;
  }

  @media (prefers-reduced-motion: reduce) {
    .card,
    .open {
      transition: none;
    }

    .card.openable:hover {
      transform: none;
    }
  }
</style>
