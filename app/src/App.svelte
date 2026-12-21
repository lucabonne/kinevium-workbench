<script lang="ts">
  import strings from './i18n/en.json';

  const versions = window.kinevium?.versions;
  // Phase 0 issue: app ↔ core handshake replaces this with the real connection state.
  let coreStatus = $state<'not-started' | 'connecting' | 'connected'>('not-started');
</script>

<main>
  <h1>{strings.app.name}</h1>
  <p class="tagline">{strings.app.nameLine}</p>

  <section class="status" aria-live="polite">
    <span class="dot {coreStatus}" aria-hidden="true"></span>
    <span>{strings.status.core}: {strings.status[coreStatus]}</span>
  </section>

  {#if versions}
    <p class="versions">Electron {versions.electron} · Chromium {versions.chrome}</p>
  {/if}
</main>

<style>
  :global(:root) {
    color-scheme: light dark;
    --bg: #ffffff;
    --fg: #111821;
    --muted: #5b6b7f;
    --accent: #1f86bf;
    font-family: Inter, system-ui, sans-serif;
  }
  @media (prefers-color-scheme: dark) {
    :global(:root) {
      --bg: #111821;
      --fg: #f1f5f9;
      --muted: #94a3b8;
      --accent: #39a8e0;
    }
  }
  :global(body) {
    margin: 0;
    background: var(--bg);
    color: var(--fg);
  }
  main {
    display: grid;
    place-content: center;
    min-height: 100vh;
    text-align: center;
    gap: 0.5rem;
  }
  h1 {
    margin: 0;
    letter-spacing: 0.2em;
  }
  .tagline,
  .versions {
    color: var(--muted);
    margin: 0;
  }
  .status {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    margin-top: 1rem;
  }
  .dot {
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    border: 2px solid var(--muted);
  }
  .dot.connected {
    background: var(--accent);
    border-color: var(--accent);
  }
</style>
