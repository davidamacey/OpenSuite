<script lang="ts">
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import type { Pathname } from '$app/types';
  import PortalShell from '$lib/components/portal/PortalShell.svelte';

  let { data, form } = $props();

  let message = $derived(form?.message ?? '');
  let retryAfter = $derived(form?.retryAfter ?? null);
  let busy = $state(false);

  async function signIn(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const field = (event.currentTarget as HTMLFormElement).elements.namedItem('passphrase');
    busy = true;
    message = '';
    try {
      const answer = await fetch('/v1/session', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ passphrase: (field as HTMLInputElement).value })
      });
      if (answer.ok) {
        // Checked on the server to be a path of this site.
        await goto(resolve(data.next as Pathname), { invalidateAll: true });
        return;
      }
      retryAfter = Number(answer.headers.get('retry-after')) || null;
      message = ((await answer.json()) as { message: string }).message;
    } catch {
      message = 'The portal is not answering. Try again in a moment.';
    } finally {
      busy = false;
    }
  }
</script>

<PortalShell title="Sign in" signedIn={false}>
  <form class="panel" method="POST" action="?/signin" onsubmit={signIn}>
    <p>Enter the household passphrase to search and ask.</p>
    <input type="hidden" name="next" value={data.next} />
    <label for="passphrase">Household passphrase</label>
    <input
      id="passphrase"
      name="passphrase"
      type="password"
      autocomplete="current-password"
      maxlength="200"
      required
    />
    {#if message}
      <p class="refused" role="alert">
        {message}
        {#if retryAfter}Try again in {retryAfter} seconds.{/if}
      </p>
    {/if}
    <button class="chip primary" disabled={busy}>{busy ? 'Signing in' : 'Sign in'}</button>
    <p class="note">Everyone who signs in can see everything the portal has indexed.</p>
  </form>
</PortalShell>

<style>
  form {
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
    max-width: 26rem;
    margin: 0 auto;
    padding: 1.5rem;
  }

  p {
    margin: 0;
  }

  label {
    font-weight: 600;
  }

  input[type='password'] {
    min-height: 3rem;
    padding: 0 1rem;
    background: rgb(255 255 255 / 8%);
    border: 1px solid var(--edge);
    border-radius: 0.85rem;
    color: var(--text);
    font: inherit;
    font-size: 1.05rem;
  }

  .refused {
    color: var(--down);
  }

  .note {
    color: var(--soft);
    font-size: 0.85rem;
  }
</style>
