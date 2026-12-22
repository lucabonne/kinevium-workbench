<script lang="ts">
  import { onMount } from 'svelte';
  import strings from './i18n/en.json';
  import { CoreClient, type CoreClientSnapshot } from './lib/core-client';

  const versions = window.kinevium?.versions;
  const client = new CoreClient();
  let snapshot = $state<CoreClientSnapshot>(client.getSnapshot());
  let busy = $state(false);
  let credStatus = $state<CredentialStatus | null>(null);
  let credError = $state<string | null>(null);

  const credLabel = $derived.by(() => {
    switch (credStatus?.state) {
      case 'keyring':
        return strings.credentials.keyring;
      case 'locked':
        return strings.credentials.locked;
      case 'fallback':
        return strings.credentials.fallback;
      case 'session-only':
        return strings.credentials.sessionOnly;
      default:
        return strings.credentials.unavailable;
    }
  });

  async function runCredentialAction(action: (c: CredentialsBridge) => Promise<CredentialResult>) {
    const bridge = window.kinevium?.credentials;
    if (!bridge) return;
    const result = await action(bridge);
    if (result.ok) {
      credStatus = result.status;
      credError = null;
    } else {
      credError = `${strings.credentials.error}: ${result.code}`;
    }
  }

  const statusLabel = $derived.by(() => {
    if (snapshot.state === 'connected' && snapshot.mode === 'offline') {
      return strings.status.connectedOffline;
    }
    return strings.status[snapshot.state];
  });

  const statusShape = $derived.by(() => {
    switch (snapshot.state) {
      case 'connected':
        return snapshot.mode === 'offline' ? 'diamond' : 'solid';
      case 'connecting':
      case 'resynchronising':
        return 'dashed';
      case 'disconnected':
        return 'cross';
      default:
        return 'hollow';
    }
  });

  const topics = $derived(Object.values(snapshot.model?.topics ?? {}));
  const issues = $derived(Object.values(snapshot.model?.issues ?? {}));

  function syncSnapshot() {
    snapshot = client.getSnapshot();
  }

  async function handleReconnect() {
    if (!window.kinevium) {
      client.markOffline('Desktop bridge unavailable');
      syncSnapshot();
      return;
    }
    busy = true;
    try {
      const next = await window.kinevium.reconnectCore();
      client.hydrateFromStatus(next);
      syncSnapshot();
    } finally {
      busy = false;
    }
  }

  async function handleOpenOfflineDemo() {
    if (!window.kinevium) {
      client.markOffline('Desktop bridge unavailable');
      syncSnapshot();
      return;
    }
    busy = true;
    try {
      const next = await window.kinevium.openOfflineDemo();
      client.hydrateFromStatus(next);
      syncSnapshot();
    } finally {
      busy = false;
    }
  }

  onMount(() => {
    const bridge = window.kinevium;
    if (!bridge) {
      return;
    }

    let disposed = false;
    const unsubStatus = bridge.onCoreStatus((status) => {
      if (disposed) return;
      client.hydrateFromStatus(status);
      syncSnapshot();
    });
    const unsubMessage = bridge.onCoreMessage((msg) => {
      if (disposed) return;
      const outgoing = client.handleMessage(msg);
      for (const cmd of outgoing) {
        if (cmd.msg_type === 'request_snapshot') {
          void bridge.requestSnapshot();
        }
      }
      syncSnapshot();
    });

    void runCredentialAction((c) => c.status());
    void bridge.getCoreStatus().then((initial) => {
      if (disposed) return;
      client.hydrateFromStatus(initial);
      syncSnapshot();
    });

    return () => {
      disposed = true;
      unsubStatus();
      unsubMessage();
    };
  });
</script>

<main>
  <header class="hero">
    <h1>{strings.app.name}</h1>
    <p class="tagline">{strings.app.nameLine}</p>
  </header>

  <section class="status-panel" aria-live="polite" aria-label="Core connection status">
    <div class="status-row">
      <span class="indicator {snapshot.state} {statusShape}" aria-hidden="true"></span>
      <span class="status-text">{strings.status.core}: <strong>{statusLabel}</strong></span>
    </div>

    {#if snapshot.stale || snapshot.state === 'disconnected' || snapshot.state === 'resynchronising'}
      <p class="badge badge-warn">{strings.status.staleBadge}</p>
    {:else if snapshot.state === 'connected' && !snapshot.liveActionsEnabled}
      <p class="badge badge-offline">{strings.status.readOnlyBadge}</p>
    {:else if snapshot.state === 'connected' && snapshot.liveActionsEnabled}
      <p class="badge badge-live">{strings.status.liveEnabledBadge}</p>
    {/if}

    {#if snapshot.lastError}
      <p class="error-detail">{snapshot.lastError}</p>
    {/if}

    {#if snapshot.unresolvedOps.length > 0}
      <div class="sublist" role="alert">
        <h3>{strings.operations.unresolvedHeading}</h3>
        <p class="badge badge-warn">{strings.operations.unresolvedHelp}</p>
        <ul>
          {#each snapshot.unresolvedOps as op (op.operationId)}
            <li>
              <span class="mono">{op.kind}</span>
              <span class="detail mono">{op.operationId}</span>
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    <div class="actions">
      <button type="button" onclick={handleReconnect} disabled={busy}>
        {strings.actions.reconnect}
      </button>
      <button type="button" class="secondary" onclick={handleOpenOfflineDemo} disabled={busy}>
        {strings.actions.openOfflineDemo}
      </button>
    </div>
  </section>

  {#if credStatus}
    <section class="status-panel" aria-label={strings.credentials.label}>
      <div class="status-row">
        <span class="status-text">{strings.credentials.label}: <strong>{credLabel}</strong></span>
      </div>
      {#if credStatus.warning}
        <p class="badge badge-warn">{credStatus.warning}</p>
      {/if}
      {#if credError}
        <p class="error-detail">{credError}</p>
      {/if}
      <div class="actions">
        {#if credStatus.availableActions.includes('enable_fallback_file')}
          <button type="button" class="secondary" onclick={() => runCredentialAction((c) => c.enableFallbackWithConsent())}>
            {strings.credentials.enableFallback}
          </button>
        {/if}
        {#if credStatus.availableActions.includes('migrate_fallback_to_keyring')}
          <button type="button" onclick={() => runCredentialAction((c) => c.migrateToKeyring())}>
            {strings.credentials.migrate}
          </button>
        {/if}
        {#if credStatus.availableActions.includes('retry_keyring')}
          <button type="button" onclick={() => runCredentialAction((c) => c.retryKeyring())}>
            {strings.credentials.retry}
          </button>
        {/if}
        {#if credStatus.availableActions.includes('session_only') && credStatus.state !== 'session-only'}
          <button type="button" class="secondary" onclick={() => runCredentialAction((c) => c.useSessionOnly())}>
            {strings.credentials.sessionOnlyAction}
          </button>
        {/if}
      </div>
    </section>
  {/if}

  <section class="panel" aria-label={strings.graph.heading}>
    <h2>{strings.graph.heading}</h2>

    {#if snapshot.modelSummary}
      <div class="metrics">
        <div class="metric">
          <span class="metric-label">{strings.graph.nodes}</span>
          <span class="metric-value">{snapshot.modelSummary.nodeCount}</span>
        </div>
        <div class="metric">
          <span class="metric-label">{strings.graph.sources}</span>
          <span class="metric-value">{snapshot.modelSummary.sourceCount}</span>
        </div>
        <div class="metric">
          <span class="metric-label">{strings.graph.topics}</span>
          <span class="metric-value">{snapshot.modelSummary.topicCount}</span>
        </div>
        <div class="metric">
          <span class="metric-label">{strings.graph.issues}</span>
          <span class="metric-value">{snapshot.modelSummary.issueCount}</span>
        </div>
      </div>

      <dl class="meta">
        <div>
          <dt>{strings.graph.target}</dt>
          <dd>
            {snapshot.modelSummary.targetLabel ?? '—'}
            ({snapshot.modelSummary.targetKind ?? 'unknown'} /
            {snapshot.modelSummary.targetEnvironment ?? 'unknown'})
          </dd>
        </div>
        <div>
          <dt>{strings.graph.trust}</dt>
          <dd class="mono">{snapshot.modelSummary.trustState ?? 'untrusted'}</dd>
        </div>
        <div>
          <dt>{strings.graph.stream}</dt>
          <dd class="mono">
            {snapshot.streamId ? snapshot.streamId.slice(0, 8) : '—'} · seq {snapshot.lastSeq ?? '—'}
          </dd>
        </div>
      </dl>

      {#if topics.length > 0}
        <div class="sublist">
          <h3>{strings.graph.topicsHeading}</h3>
          <ul>
            {#each topics as topic (topic.id)}
              <li>
                <span class="mono">{topic.name}</span>
                <span class="detail">
                  {topic.rate_hz !== null && topic.rate_hz !== undefined ? `${topic.rate_hz} Hz` : 'unmeasured'}
                </span>
                {#if (topic.interface_ids?.length ?? 0) > 1}
                  <span class="pill pill-error">{strings.graph.conflictTag}</span>
                {/if}
              </li>
            {/each}
          </ul>
        </div>
      {/if}

      {#if issues.length > 0}
        <div class="sublist">
          <h3>{strings.graph.issuesHeading}</h3>
          <ul>
            {#each issues as issue (issue.id)}
              <li>
                <span class="pill pill-{issue.severity}">{issue.severity}</span>
                <span class="mono">{issue.code}</span>
                <span class="detail">{issue.title}</span>
              </li>
            {/each}
          </ul>
        </div>
      {/if}
    {:else}
      <p class="empty">{strings.graph.empty}</p>
    {/if}
  </section>

  {#if versions}
    <p class="versions">Electron {versions.electron} · Chromium {versions.chrome}</p>
  {/if}
</main>

<style>
  :global(:root) {
    color-scheme: light dark;
    --bg: #f8fafc;
    --panel: #ffffff;
    --border: #cbd5e1;
    --fg: #111821;
    --muted: #475569;
    --accent: #1f86bf;
    --ok: #1d8a5c;
    --warn: #b4690e;
    --error: #c2393d;
    --violet: #6b52c4;
    font-family: Inter, system-ui, sans-serif;
  }
  @media (prefers-color-scheme: dark) {
    :global(:root) {
      --bg: #111821;
      --panel: #1c2633;
      --border: #374557;
      --fg: #f1f5f9;
      --muted: #94a3b8;
      --accent: #39a8e0;
      --ok: #39b980;
      --warn: #e9a23b;
      --error: #e35d60;
      --violet: #9478e8;
    }
  }
  :global(body) {
    margin: 0;
    background: var(--bg);
    color: var(--fg);
  }
  main {
    max-width: 780px;
    margin: 0 auto;
    padding: 3rem 1.5rem 2rem;
    display: flex;
    flex-direction: column;
    gap: 1.25rem;
  }
  .hero {
    text-align: center;
  }
  h1 {
    margin: 0;
    letter-spacing: 0.2em;
  }
  h2 {
    margin: 0 0 0.75rem;
    font-size: 1rem;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--muted);
  }
  h3 {
    margin: 1rem 0 0.4rem;
    font-size: 0.85rem;
    color: var(--muted);
  }
  .tagline,
  .versions,
  .empty {
    color: var(--muted);
    margin: 0.25rem 0 0;
  }
  .versions {
    text-align: center;
    font-size: 0.85rem;
  }
  .status-panel,
  .panel {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 1.25rem;
  }
  .status-row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    font-size: 1rem;
  }
  .indicator {
    display: inline-block;
    width: 0.75rem;
    height: 0.75rem;
    flex-shrink: 0;
    box-sizing: border-box;
    border: 2px solid var(--muted);
    border-radius: 50%;
  }
  .indicator.connected.solid {
    background: var(--ok);
    border-color: var(--ok);
  }
  .indicator.connected.diamond {
    border-radius: 2px;
    transform: rotate(45deg);
    background: var(--accent);
    border-color: var(--accent);
  }
  .indicator.dashed {
    border-style: dashed;
    border-color: var(--warn);
  }
  .indicator.cross {
    border-radius: 2px;
    border-color: var(--error);
    background: repeating-linear-gradient(
      45deg,
      transparent,
      transparent 2px,
      var(--error) 2px,
      var(--error) 4px
    );
  }
  .badge {
    display: inline-block;
    margin: 0.65rem 0 0;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    font-size: 0.82rem;
    border: 1px solid var(--border);
  }
  .badge-warn {
    border-color: var(--warn);
    color: var(--warn);
  }
  .badge-offline {
    border-color: var(--accent);
    color: var(--accent);
  }
  .badge-live {
    border-color: var(--ok);
    color: var(--ok);
  }
  .error-detail {
    margin: 0.5rem 0 0;
    color: var(--error);
    font-size: 0.85rem;
  }
  .actions {
    display: flex;
    gap: 0.6rem;
    margin-top: 0.9rem;
  }
  button {
    font: inherit;
    font-size: 0.9rem;
    padding: 0.45rem 0.9rem;
    border-radius: 6px;
    border: 1px solid var(--accent);
    background: var(--accent);
    color: #0b1219;
    font-weight: 600;
    cursor: pointer;
  }
  button.secondary {
    background: transparent;
    color: var(--fg);
    border-color: var(--border);
  }
  button:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
  .metrics {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.75rem;
  }
  .metric {
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 0.6rem 0.75rem;
  }
  .metric-label {
    display: block;
    font-size: 0.78rem;
    color: var(--muted);
  }
  .metric-value {
    font-size: 1.35rem;
    font-weight: 600;
  }
  .meta {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 0.6rem;
    margin: 1rem 0 0;
    font-size: 0.88rem;
  }
  .meta dt {
    color: var(--muted);
    font-size: 0.78rem;
  }
  .meta dd {
    margin: 0.1rem 0 0;
  }
  .sublist ul {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
  }
  .sublist li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.88rem;
  }
  .detail {
    color: var(--muted);
  }
  .mono {
    font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;
    font-size: 0.85em;
  }
  .pill {
    padding: 0.1rem 0.45rem;
    border-radius: 999px;
    border: 1px solid var(--border);
    font-size: 0.75rem;
    text-transform: uppercase;
  }
  .pill-error {
    border-color: var(--error);
    color: var(--error);
  }
  .pill-warning {
    border-color: var(--warn);
    color: var(--warn);
  }
  .pill-info {
    border-color: var(--accent);
    color: var(--accent);
  }
</style>
