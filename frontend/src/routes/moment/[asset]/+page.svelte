<script lang="ts">
  import MomentView from '$lib/components/portal/MomentView.svelte';
  import PortalShell from '$lib/components/portal/PortalShell.svelte';

  let { data } = $props();
</script>

<PortalShell title="Moment">
  <article class="panel">
    {#key data}
      <MomentView {data} />
    {/key}
  </article>
</PortalShell>

<style>
  article {
    max-width: 44rem;
    margin: 0 auto;
    padding: 1.25rem;
  }
</style>
