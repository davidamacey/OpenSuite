<script lang="ts">
  import Search from '@lucide/svelte/icons/search';
  import { resolve } from '$app/paths';
  import { MAX_QUERY_CHARS, toParams, type SearchState } from '#lib/portal/query.ts';

  let { mode, query }: { mode: 'search' | 'ask'; query: SearchState } = $props();

  const hidden = $derived([...toParams({ ...query, q: '' })]);
  const params = $derived(toParams(query).toString());
  const label = $derived(mode === 'ask' ? 'Ask your archive a question' : 'Search everything');
</script>

<!-- A plain GET form: the address bar holds the search, with or without script. -->
<form class="bar panel" action="/{mode}" role="search">
  <Search size={20} aria-hidden="true" />
  <label class="visually-hidden" for="portal-q">{label}</label>
  <input
    id="portal-q"
    name="q"
    type="search"
    value={query.q}
    maxlength={MAX_QUERY_CHARS}
    placeholder={mode === 'ask' ? 'Ask a question' : 'Search everything'}
    autocomplete="off"
    required
  />
  {#each hidden as [name, value] (`${name}=${value}`)}
    <input type="hidden" {name} {value} />
  {/each}
  <button class="chip primary">{mode === 'ask' ? 'Ask' : 'Search'}</button>
</form>

<div class="modes">
  <a
    class="chip"
    href={resolve(`/search?${params}`)}
    aria-current={mode === 'search' ? 'page' : undefined}
  >
    Search
  </a>
  <a
    class="chip"
    href={resolve(`/ask?${params}`)}
    aria-current={mode === 'ask' ? 'page' : undefined}
  >
    Ask
  </a>
</div>

<style>
  .bar {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    max-width: 40rem;
    margin: 0 auto;
    padding: 0.4rem 0.4rem 0.4rem 1.1rem;
    border-radius: 999px;
    color: var(--soft);
  }

  .bar:focus-within {
    border-color: var(--accent);
    outline: 2px solid var(--accent);
  }

  input {
    flex: 1;
    min-width: 0;
    height: 2.75rem;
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

  .modes {
    display: flex;
    justify-content: center;
    gap: 0.5rem;
    margin-top: 0.75rem;
  }
</style>
