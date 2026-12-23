<script lang="ts">
  import AudioLines from '@lucide/svelte/icons/audio-lines';
  import Clapperboard from '@lucide/svelte/icons/clapperboard';
  import Image from '@lucide/svelte/icons/image';
  import type { Asset } from '#lib/portal/types.ts';
  import { brokenImage } from './elements';

  let {
    asset,
    picture,
    wide = false
  }: { asset: Asset; picture: boolean; wide?: boolean } = $props();

  const icons = { recording: AudioLines, audio: AudioLines, photo: Image, video: Clapperboard };
  const Icon = $derived(icons[asset.kind]);
  let broken = $derived<boolean>(!picture);
</script>

<span class={['thumb', { wide: wide && !broken }]}>
  {#if broken}
    <Icon size={28} strokeWidth={1.5} aria-hidden="true" />
  {:else}
    <img
      src="/v1/assets/{asset.id}/thumbnail"
      alt=""
      loading="lazy"
      {@attach brokenImage(() => (broken = true))}
    />
  {/if}
</span>

<style>
  .thumb {
    display: grid;
    flex: none;
    place-items: center;
    width: 5rem;
    height: 5rem;
    overflow: hidden;
    border: 1px solid var(--edge);
    border-radius: 0.9rem;
    background: rgb(255 255 255 / 7%);
    color: var(--media);
  }

  .wide {
    width: 100%;
    height: auto;
    aspect-ratio: 16 / 9;
  }

  img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
</style>
