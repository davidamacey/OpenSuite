<script lang="ts">
  import Search from '@lucide/svelte/icons/search';

  let { value = $bindable('') }: { value: string } = $props();

  let input: HTMLInputElement;

  function focusOnSlash(event: KeyboardEvent): void {
    if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target === input) return;
    event.preventDefault();
    input.focus();
  }
</script>

<svelte:window onkeydown={focusOnSlash} />

<!-- Typing filters the apps; Enter searches what is in them, with or without script. -->
<form action="/search" role="search">
  <label class="search">
    <Search size={20} aria-hidden="true" />
    <span class="visually-hidden">Search apps</span>
    <input
      bind:this={input}
      bind:value
      type="search"
      name="q"
      placeholder="Search apps"
      autocomplete="off"
    />
    <kbd aria-hidden="true">/</kbd>
  </label>
  <div class="actions">
    <button>Search everything</button>
    <button formaction="/ask">Ask</button>
  </div>
</form>

<style>
  .search {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    max-width: 34rem;
    min-height: 3.5rem;
    margin: 2rem auto 0;
    padding: 0 0.9rem 0 1.25rem;
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 999px;
    backdrop-filter: blur(16px);
    color: var(--soft);
  }

  .search:focus-within {
    border-color: var(--accent);
    outline: 2px solid var(--accent);
  }

  input {
    flex: 1;
    min-width: 0;
    height: 3.25rem;
    background: none;
    border: 0;
    outline: none;
    color: var(--text);
    font: inherit;
    font-size: 1.05rem;
  }

  input::placeholder {
    color: var(--soft);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.6rem;
    margin-top: 0.9rem;
  }

  button {
    min-height: 2.75rem;
    padding: 0 1.15rem;
    background: var(--glass-strong);
    border: 1px solid var(--edge);
    border-radius: 999px;
    backdrop-filter: blur(16px);
    color: var(--text);
    font: inherit;
    font-size: 0.92rem;
    font-weight: 600;
    text-shadow: none;
    cursor: pointer;
  }

  button:hover {
    border-color: var(--accent);
  }

  kbd {
    min-width: 1.75rem;
    border: 1px solid var(--edge);
    border-radius: 0.4rem;
    font: inherit;
    font-size: 0.85rem;
    text-align: center;
  }

  /* A touch screen has no slash key to offer. */
  @media (hover: none) {
    kbd {
      display: none;
    }
  }
</style>
