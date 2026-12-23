<script lang="ts">
  import type { Asset } from '#lib/portal/types.ts';
  import { brokenImage } from './elements';

  let {
    asset,
    wide = false,
    onbroken
  }: { asset: Asset; wide?: boolean; onbroken: () => void } = $props();
</script>

<span class={['thumb', { wide }]}>
  <img
    src="/v1/assets/{asset.id}/thumbnail"
    alt=""
    loading="lazy"
    {@attach brokenImage(onbroken)}
  />
</span>

<style>
  .thumb {
    flex: none;
    width: 5rem;
    height: 5rem;
    overflow: hidden;
    border: 1px solid var(--edge);
    border-radius: 0.9rem;
    background: rgb(255 255 255 / 7%);
  }

  .wide {
    width: 100%;
    height: auto;
    aspect-ratio: 16 / 9;
  }

  img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
</style>
