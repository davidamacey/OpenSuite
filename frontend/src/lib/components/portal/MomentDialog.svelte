<script lang="ts">
  import X from '@lucide/svelte/icons/x';
  import { page } from '$app/state';
  import MomentView from './MomentView.svelte';

  // The preview is a history entry: closing it, and the phone's back button, go back one.
  function close(): void {
    if (page.state.moment) history.back();
  }

  function open(dialog: HTMLDialogElement) {
    dialog.showModal();
    return () => dialog.close();
  }
</script>

{#if page.state.moment}
  <dialog
    class="panel"
    aria-label="Moment preview"
    {@attach open}
    onclose={close}
    onclick={(event) => event.target === event.currentTarget && close()}
  >
    <div class="body">
      <button type="button" class="chip" onclick={close}>
        <X size={18} aria-hidden="true" /> Close
      </button>
      {#key page.state.moment}
        <MomentView data={page.state.moment} />
      {/key}
    </div>
  </dialog>
{/if}

<style>
  dialog {
    width: min(100% - 1rem, 44rem);
    max-height: calc(100dvh - 2rem);
    padding: 0;
    /* More opaque than the cards: there is a page of text behind it, not a painting. */
    background: rgb(18 20 30 / 92%);
    color: var(--text);
  }

  dialog::backdrop {
    background: rgb(8 9 14 / 60%);
  }

  .body {
    padding: 1rem;
  }

  button {
    float: right;
    margin: 0 0 0.5rem 0.75rem;
  }
</style>
