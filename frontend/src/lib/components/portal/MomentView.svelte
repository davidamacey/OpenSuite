<script lang="ts">
  import ArrowUpRight from '@lucide/svelte/icons/arrow-up-right';
  import { placeIn, shortDate, timecode } from '#lib/portal/format.ts';
  import { APP_NAMES } from '#lib/portal/labels.ts';
  import { assetTime, canPlayAt, playerTime } from '#lib/portal/media.ts';
  import type { ContextItem, MomentData } from '#lib/portal/types.ts';
  import { brokenImage, startingAt } from './elements';

  let { data }: { data: MomentData } = $props();

  const context = $derived(data.context);
  const asset = $derived(context?.asset);
  const media = $derived(context?.media);
  const place = $derived(asset ? placeIn(asset.kind, data.t) : null);
  const thumbnail = $derived(asset ? `/v1/assets/${asset.id}/thumbnail` : '');
  const picture = $derived(media?.url?.startsWith('/') ? media.url : thumbnail);
  const playable = $derived(media && media.kind !== 'image' ? media.url : null);
  const lines = $derived(
    (context?.items ?? []).filter((item) => item.start_s !== null && item.kind !== 'title')
  );
  const about = $derived(
    (context?.items ?? []).filter((item) => item.start_s === null && item.kind !== 'title')
  );

  let player = $state<HTMLMediaElement>();
  // Where the moment is until the player moves on from it.
  let position = $derived(data.t);
  let failed = $derived<boolean>(!context);

  const current = (item: ContextItem) =>
    item.start_s !== null &&
    item.start_s <= position + 0.5 &&
    position < (item.end_s ?? item.start_s + 1);

  const cannotPlay = () => (failed = true);

  function seek(seconds: number): void {
    if (player && playable) player.currentTime = playerTime(playable, seconds);
  }

  function scrollToCurrent(list: HTMLElement): void {
    const line = list.querySelector<HTMLElement>('[aria-current]');
    if (line) list.scrollTop = line.offsetTop - list.offsetTop - list.clientHeight / 3;
  }
</script>

{#if !context || !asset}
  <p class="problem" role="alert">{data.problem}</p>
{:else}
  <header>
    <h2>{asset.title}</h2>
    <p class="where">
      <span class="app">{APP_NAMES[asset.app]}</span>
      {#if place}<span>at {place}</span>{/if}
      <span>{shortDate(asset.captured_at)}</span>
    </p>
  </header>

  {#if playable && !failed}
    {#if media?.kind === 'video'}
      <video
        bind:this={player}
        controls
        playsinline
        preload="metadata"
        src={playable}
        {@attach startingAt(playerTime(playable, data.t), cannotPlay)}
        ontimeupdate={() => (position = assetTime(playable, player?.currentTime ?? 0))}
      >
        <track
          kind="captions"
          label="Transcript"
          src="/v1/assets/{asset.id}/captions?t={data.t}"
          default
        />
      </video>
    {:else}
      <audio
        bind:this={player}
        controls
        preload="metadata"
        src={playable}
        {@attach startingAt(playerTime(playable, data.t), cannotPlay)}
        ontimeupdate={() => (position = assetTime(playable, player?.currentTime ?? 0))}
      ></audio>
    {/if}
  {:else if (asset.kind === 'photo' || asset.kind === 'video') && !failed}
    <img src={picture} alt={asset.title} {@attach brokenImage(cannotPlay)} />
  {:else}
    <p class="problem">This cannot be shown here. Open it in the app.</p>
  {/if}

  {#if context.open}
    <a
      class="chip primary open"
      href={context.open}
      target="_blank"
      rel="external noopener noreferrer"
    >
      Open in {APP_NAMES[asset.app]}
      <ArrowUpRight size={18} aria-hidden="true" />
    </a>
  {/if}

  {#if lines.length}
    <ol aria-label="Around this moment" {@attach scrollToCurrent}>
      {#each lines as line (line.id)}
        <li aria-current={current(line) ? 'time' : undefined}>
          {#if playable && !failed && canPlayAt(playable, line.start_s ?? 0)}
            <button type="button" onclick={() => seek(line.start_s ?? 0)}>
              {timecode(line.start_s ?? 0)}
            </button>
          {:else}
            <span class="at">{timecode(line.start_s ?? 0)}</span>
          {/if}
          <p>
            {#if line.speaker}<strong>{line.speaker}</strong>{/if}
            {line.text || line.label}
          </p>
        </li>
      {/each}
    </ol>
  {/if}

  {#each about as item (item.id)}
    <p class="about">{item.text || item.label}</p>
  {/each}
{/if}

<style>
  h2 {
    margin: 0;
    font-size: 1.3rem;
    line-height: 1.3;
    overflow-wrap: anywhere;
  }

  .where {
    display: flex;
    flex-wrap: wrap;
    gap: 0.2rem 0.7rem;
    margin: 0.35rem 0 1rem;
    color: var(--soft);
    font-size: 0.9rem;
  }

  .app {
    color: var(--media);
    font-weight: 600;
  }

  audio,
  video,
  img {
    display: block;
    width: 100%;
  }

  video,
  img {
    max-height: 45vh;
    border-radius: 0.9rem;
    object-fit: contain;
  }

  .open {
    margin-top: 1rem;
  }

  ol {
    max-height: 40vh;
    margin: 1rem 0 0;
    padding: 0;
    overflow-y: auto;
    list-style: none;
  }

  li {
    display: flex;
    gap: 0.75rem;
    padding: 0.4rem 0.5rem;
    border-left: 3px solid transparent;
    border-radius: 0.4rem;
    color: var(--soft);
  }

  li[aria-current] {
    border-left-color: var(--accent);
    background: rgb(255 255 255 / 9%);
    color: var(--text);
  }

  li p {
    margin: 0;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  strong {
    color: var(--house);
  }

  button,
  .at {
    flex: none;
    min-width: 3.75rem;
    min-height: 2.75rem;
    align-self: flex-start;
    background: none;
    border: 0;
    color: var(--accent);
    font: inherit;
    font-size: 0.85rem;
    font-variant-numeric: tabular-nums;
    text-align: left;
  }

  .at {
    min-height: 0;
  }

  button {
    cursor: pointer;
  }

  .about,
  .problem {
    color: var(--soft);
    overflow-wrap: anywhere;
  }
</style>
