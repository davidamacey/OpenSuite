<script lang="ts">
  import { camerasPath, hasCameras } from '#lib/portal/cameras.ts';
  import { dateTime } from '#lib/portal/format.ts';
  import { appName } from '#lib/portal/labels.ts';
  import type { Cameras, ProducerKey } from '#lib/portal/types.ts';
  import { brokenImage } from './elements';
  import MomentCard from './MomentCard.svelte';

  let { q, app }: { q: string; app: ProducerKey | null } = $props();

  let found = $state<Cameras | null>(null);
  let broken = $state<string[]>([]);

  // Its own request: the results and the answer never wait for the cameras.
  $effect(() => {
    const path = camerasPath(q, app);
    found = null;
    broken = [];
    if (!path) return;
    const controller = new AbortController();
    fetch(path, { signal: controller.signal })
      .then(async (response) => {
        if (response.ok) found = (await response.json()) as Cameras;
      })
      // The page is whole without the strip.
      .catch(() => null);
    return () => controller.abort();
  });
</script>

{#if found && hasCameras(found)}
  <section aria-label="Cameras now">
    <h2>Cameras now</h2>
    {#if found.partial.length}
      <p class="notice panel" role="status">
        {found.partial.map(appName).join(' and ')} did not answer, so the cameras' pictures are missing.
      </p>
    {/if}
    <ul class="shots">
      {#each found.cameras as camera (camera.id)}
        <li class="panel">
          {#if camera.picture && !broken.includes(camera.id)}
            <a href={camera.picture} target="_blank" rel="external noopener noreferrer">
              <img
                src={camera.picture}
                alt="Latest picture of the {camera.name} camera"
                {@attach brokenImage(() => broken.push(camera.id))}
              />
              <span class="visually-hidden">Open the full picture</span>
            </a>
          {:else}
            <p class="none">No picture</p>
          {/if}
          <p class="name">{camera.name}</p>
          <p class="when">
            {#if camera.place}<span>{camera.place}</span>{/if}
            {#if camera.picture_at}<span>{dateTime(camera.picture_at)}</span>{/if}
          </p>
        </li>
      {/each}
    </ul>
    {#if found.events.length}
      <h2>Recent camera events</h2>
      <div class="grid">
        {#each found.events as moment (moment.key)}
          <MomentCard {moment} visual />
        {/each}
      </div>
    {/if}
  </section>
{/if}

<style>
  h2 {
    width: fit-content;
    margin: 1.5rem auto 0;
    padding: 0.3rem 0.85rem;
    background: var(--glass-strong);
    border-radius: 999px;
    color: var(--soft);
    font-size: 0.78rem;
    font-weight: 600;
    letter-spacing: 0.18em;
    text-transform: uppercase;
  }

  .shots,
  .grid {
    display: grid;
    gap: 1rem;
    margin: 1rem 0 0;
  }

  .shots {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
    padding: 0;
    list-style: none;
  }

  .grid {
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 20rem), 1fr));
  }

  li {
    min-width: 0;
    padding: 0.75rem;
    overflow-wrap: anywhere;
  }

  img,
  .none {
    display: block;
    width: 100%;
    aspect-ratio: 16 / 9;
    border-radius: 0.9rem;
    object-fit: cover;
  }

  .none {
    display: grid;
    place-items: center;
    border: 1px solid var(--edge);
    color: var(--soft);
  }

  p {
    margin: 0;
  }

  .name {
    margin-top: 0.5rem;
    font-weight: 600;
  }

  .when {
    display: flex;
    flex-wrap: wrap;
    gap: 0.2rem 0.7rem;
    color: var(--soft);
    font-size: 0.85rem;
    font-variant-numeric: tabular-nums;
  }
</style>
