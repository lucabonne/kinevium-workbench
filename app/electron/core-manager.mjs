// Main-process supervisor for kinevium-core.
// Security invariants (design §9.4, §12, D70):
// - Per-launch auth token (>=128 bits CSPRNG) stays strictly in main process memory.
// - NEVER passed on CLI argv, NEVER logged, NEVER persisted, NEVER sent to renderer.
// - Token is delivered exclusively over stdin JSON init line to kinevium-core --serve.
// - Refuses non-127.0.0.1 readiness or external endpoint hosts.

import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import { EventEmitter } from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, '..', '..');

const LOOPBACK_HOST = '127.0.0.1';
const PROTOCOL_VERSION = '1.0';
const PROTOCOL_VERSION_MAJOR = PROTOCOL_VERSION.split('.')[0];
const PROTOCOL_VERSION_MINOR = PROTOCOL_VERSION.split('.')[1];
const MODEL_SCHEMA_VERSION = 1;
const DEFAULT_READY_TIMEOUT_MS = 10_000;
const DEFAULT_STOP_GRACE_MS = 1_500;

const MODEL_COLLECTIONS = new Set([
  'workspaces',
  'repositories',
  'revisions',
  'targets',
  'environments',
  'contexts',
  'sources',
  'runtime',
  'associations',
  'interfaces',
  'endpoints',
  'topics',
  'dependencies',
  'changes',
  'issues',
]);

function generateLaunchToken() {
  return crypto.randomBytes(24).toString('base64url');
}

function summarizeModel(model) {
  if (!model || typeof model !== 'object') {
    return null;
  }
  const workspaces = Object.values(model.workspaces ?? {});
  const targets = Object.values(model.targets ?? {});
  const associations = Object.values(model.associations ?? {});
  const primaryWs = workspaces[0] ?? null;
  const primaryTarget = targets[0] ?? null;

  return {
    workspaceId: primaryWs?.id ?? null,
    trustState: primaryWs?.trust_state ?? null,
    targetLabel: primaryTarget?.label ?? null,
    targetKind: primaryTarget?.kind ?? null,
    targetEnvironment: primaryTarget?.environment ?? null,
    nodeCount: Object.keys(model.runtime ?? {}).length,
    sourceCount: Object.keys(model.sources ?? {}).length,
    topicCount: Object.keys(model.topics ?? {}).length,
    issueCount: Object.keys(model.issues ?? {}).length,
    unresolvedAssocCount: associations.filter((assoc) => assoc?.status === 'unresolved').length,
  };
}

function redactSecret(text, secret) {
  const safeText = String(text ?? '');
  if (!secret) {
    return safeText;
  }
  return safeText.split(secret).join('[REDACTED]');
}

function defaultCoreLaunchConfig() {
  if (process.env.KINEVIUM_CORE_BIN) {
    return {
      command: process.env.KINEVIUM_CORE_BIN,
      args: ['--serve'],
      env: { ...process.env },
    };
  }
  const venvPython = path.join(REPO_ROOT, '.venv', 'bin', 'python');
  const corePkgDir = path.join(REPO_ROOT, 'core', 'kinevium_core');
  if (fs.existsSync(venvPython) && fs.existsSync(corePkgDir)) {
    const existingPyPath = process.env.PYTHONPATH;
    return {
      command: venvPython,
      args: ['-m', 'kinevium_core', '--serve'],
      env: {
        ...process.env,
        PYTHONPATH: existingPyPath ? `${corePkgDir}${path.delimiter}${existingPyPath}` : corePkgDir,
      },
    };
  }
  return {
    command: 'kinevium-core',
    args: ['--serve'],
    env: { ...process.env },
  };
}

function validateLoopbackEndpoint(host, port) {
  if (host !== LOOPBACK_HOST) {
    throw new Error(`Refusing non-loopback core host: ${String(host)}`);
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`Invalid core loopback port: ${String(port)}`);
  }
  return { host, port };
}

export class CoreManager extends EventEmitter {
  #command;
  #args;
  #env;
  #mode;
  #readyTimeoutMs;
  #WebSocketImpl;
  #externalEndpoint;

  #child = null;
  #ws = null;
  #generation = 0;
  #oldStreams = new Set();
  #resyncCounter = 0;

  #state = 'offline';
  #activeMode = 'offline';
  #compatMode = 'full';
  #protocolVersion = null;
  #schemaVersion = null;
  #capabilities = [];
  #permissions = [];
  #streamId = null;
  #lastSeq = null;
  #stale = false;
  #liveActionsEnabled = false;
  #lastError = null;
  #model = null;

  constructor(options = {}) {
    super();
    const defaults = defaultCoreLaunchConfig();
    this.#command = options.command ?? defaults.command;
    this.#args = options.args ?? defaults.args;
    this.#env = options.env ?? defaults.env;
    this.#mode = options.mode ?? 'offline';
    this.#readyTimeoutMs = options.readyTimeoutMs ?? DEFAULT_READY_TIMEOUT_MS;
    this.#WebSocketImpl = options.WebSocketImpl ?? globalThis.WebSocket;
    this.#externalEndpoint = options.externalEndpoint ?? null;
    if (typeof this.#WebSocketImpl !== 'function') {
      throw new Error('No WebSocket implementation available in Electron main process');
    }
  }

  getStatus() {
    return {
      state: this.#state,
      mode: this.#activeMode,
      compatMode: this.#compatMode,
      protocolVersion: this.#protocolVersion,
      schemaVersion: this.#schemaVersion,
      capabilities: [...this.#capabilities],
      permissions: [...this.#permissions],
      streamId: this.#streamId,
      lastSeq: this.#lastSeq,
      stale: this.#stale,
      liveActionsEnabled: this.#liveActionsEnabled,
      lastError: this.#lastError,
      model: this.#model ? structuredClone(this.#model) : null,
      modelSummary: summarizeModel(this.#model),
    };
  }

  // While a core message is being handled, status updates are held and sent once, after the
  // message itself has been forwarded. The renderer validates each snapshot's stream_id against
  // what it has seen (D70); a status carrying the new stream_id must not arrive first, or the
  // renderer rejects the fresh snapshot as a replay and stays "resynchronising".
  #holdStatus = false;
  #statusHeld = false;

  #emitStatus() {
    if (this.#holdStatus) {
      this.#statusHeld = true;
      return;
    }
    this.emit('status', this.getStatus());
  }

  #forwardProtocolMessage(msg, token) {
    let safeMsg;
    this.#holdStatus = true;
    try {
      safeMsg = this.#handleProtocolMessage(msg, token);
    } finally {
      this.#holdStatus = false;
    }
    if (safeMsg) {
      this.emit('protocol-message', safeMsg);
    }
    if (this.#statusHeld) {
      this.#statusHeld = false;
      this.#emitStatus();
    }
  }

  #setDisconnected(reason) {
    this.#state = 'disconnected';
    this.#stale = true;
    this.#liveActionsEnabled = false;
    this.#lastError = reason;
    this.#emitStatus();
  }

  #setOffline(reason = null) {
    this.#state = 'offline';
    this.#activeMode = 'offline';
    this.#liveActionsEnabled = false;
    this.#lastError = reason;
    if (this.#model !== null) {
      this.#stale = true;
    }
    this.#emitStatus();
  }

  async start(modeOverride) {
    if (modeOverride) {
      this.#mode = modeOverride;
    }
    // Claim the generation before the first await: of two overlapping starts, only the later one
    // may spawn a core. Otherwise the other core would be lost and keep running.
    const gen = ++this.#generation;
    this.#state = 'connecting';
    this.#liveActionsEnabled = false;
    this.#lastError = null;
    if (this.#model !== null) {
      this.#stale = true;
    }
    this.#emitStatus();

    await this.#teardownActive();
    if (gen !== this.#generation) {
      return this.getStatus();
    }

    const token = this.#externalEndpoint?.token ?? generateLaunchToken();
    try {
      let endpoint;
      if (this.#externalEndpoint) {
        endpoint = validateLoopbackEndpoint(
          this.#externalEndpoint.host,
          this.#externalEndpoint.port,
        );
      } else {
        endpoint = await this.#spawnAndAwaitReady(gen, token, this.#mode);
      }
      if (gen !== this.#generation) {
        return this.getStatus();
      }
      await this.#connectWebSocket(gen, endpoint.host, endpoint.port, token);
      return this.getStatus();
    } catch (err) {
      if (gen === this.#generation) {
        const message = redactSecret(err instanceof Error ? err.message : String(err), token);
        this.#setDisconnected(message);
      }
      await this.#teardownChild(gen);
      return this.getStatus();
    }
  }

  async openOfflineDemo() {
    return this.start('offline');
  }

  async reconnect() {
    return this.start(this.#mode);
  }

  requestSnapshot(cmdId) {
    if (!this.#ws || this.#ws.readyState !== 1) {
      return false;
    }
    this.#resyncCounter += 1;
    const msg = {
      msg_type: 'request_snapshot',
      cmd_id: cmdId ?? `resync-${this.#resyncCounter}`,
      workspace_ids: [],
      revision_ids: [],
      target_ids: [],
      contexts: [],
    };
    this.#ws.send(JSON.stringify(msg));
    return true;
  }

  async stop() {
    const gen = ++this.#generation;
    await this.#teardownActive();
    if (gen === this.#generation) {
      this.#setOffline(null);
    }
  }

  async #teardownActive() {
    const ws = this.#ws;
    this.#ws = null;
    if (ws) {
      try {
        if (ws.readyState === 0 || ws.readyState === 1) {
          ws.close(1000, 'shutdown');
        }
      } catch {
        // Ignore errors while tearing down a closing socket.
      }
    }
    const child = this.#child;
    this.#child = null;
    if (child) {
      await terminateChild(child);
    }
  }

  async #teardownChild(gen) {
    if (gen !== this.#generation) {
      return;
    }
    const child = this.#child;
    this.#child = null;
    if (child) {
      await terminateChild(child);
    }
  }

  #spawnAndAwaitReady(gen, token, mode) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finishResolve = (val) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve(val);
      };
      const finishReject = (err) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        reject(err);
      };

      const child = spawn(this.#command, this.#args, {
        shell: false,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: this.#env,
      });
      this.#child = child;

      let stderrTail = '';
      child.stderr.on('data', (chunk) => {
        const cleaned = redactSecret(chunk.toString('utf8'), token);
        stderrTail = (stderrTail + cleaned).slice(-512);
      });

      const timer = setTimeout(() => {
        finishReject(new Error('Timed out waiting for kinevium-core readiness'));
      }, this.#readyTimeoutMs);

      const rl = readline.createInterface({ input: child.stdout });
      rl.once('line', (line) => {
        rl.close();
        try {
          const parsed = JSON.parse(line);
          if (parsed?.ready !== true) {
            finishReject(new Error('kinevium-core reported ready=false'));
            return;
          }
          const endpoint = validateLoopbackEndpoint(parsed.host, parsed.port);
          finishResolve(endpoint);
        } catch (err) {
          finishReject(
            new Error(
              `Invalid readiness JSON from kinevium-core: ${err instanceof Error ? err.message : String(err)}`,
            ),
          );
        }
      });

      child.once('error', (err) => {
        finishReject(new Error(`Failed to spawn kinevium-core: ${err.message}`));
        if (gen === this.#generation && this.#child === child) {
          this.#child = null;
          this.#setDisconnected(`Core process error: ${err.message}`);
        }
      });

      child.once('exit', (code, signal) => {
        rl.close();
        const detail = signal ? `signal ${signal}` : `code ${code}`;
        const suffix = stderrTail.trim() ? `: ${stderrTail.trim()}` : '';
        if (!settled) {
          finishReject(new Error(`kinevium-core exited before ready (${detail})${suffix}`));
        }
        if (gen === this.#generation && this.#child === child) {
          this.#child = null;
          this.#setDisconnected(`Core process exited (${detail})`);
        }
      });

      // Deliver per-launch auth token strictly over stdin JSON line (never argv).
      // A core that exits early breaks the pipe; without a listener that error is uncaught.
      child.stdin.on('error', (err) => {
        finishReject(new Error(`Failed to send init payload to kinevium-core: ${err.message}`));
      });
      const initPayload = `${JSON.stringify({ token, mode })}\n`;
      child.stdin.write(initPayload, 'utf8');
    });
  }

  #connectWebSocket(gen, host, port, token) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const url = `ws://${host}:${port}/`;
      const ws = new this.#WebSocketImpl(url);
      this.#ws = ws;

      const timer = setTimeout(() => {
        if (!settled) {
          settled = true;
          try {
            ws.close(1000, 'auth_timeout');
          } catch {
            // Ignore close failure.
          }
          reject(new Error('Timed out waiting for core handshake snapshot'));
        }
      }, this.#readyTimeoutMs);

      const resolveOnce = () => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          resolve();
        }
      };

      const rejectOnce = (err) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          reject(err);
        }
      };

      ws.addEventListener('open', () => {
        if (gen !== this.#generation) {
          ws.close(1000, 'stale');
          return;
        }
        ws.send(
          JSON.stringify({ msg_type: 'auth', token, client_protocol_version: PROTOCOL_VERSION }),
        );
      });

      ws.addEventListener('message', (event) => {
        if (gen !== this.#generation) {
          return;
        }
        let msg;
        try {
          msg = JSON.parse(String(event.data));
        } catch {
          this.#lastError = 'Invalid JSON received from core';
          this.#emitStatus();
          return;
        }

        this.#forwardProtocolMessage(msg, token);

        if (msg?.msg_type === 'snapshot' && this.#state === 'connected') {
          resolveOnce();
        } else if (msg?.msg_type === 'hello' && this.#state === 'disconnected') {
          // Major protocol / schema mismatch: refuse immediately instead of waiting for a timeout.
          rejectOnce(new Error(this.#lastError ?? 'Incompatible core protocol'));
        } else if (
          msg?.msg_type === 'error' &&
          (msg.code === 'auth_failed' ||
            msg.code === 'auth_timeout' ||
            msg.code === 'protocol_incompatible')
        ) {
          rejectOnce(new Error(redactSecret(msg.message ?? 'Authentication failed', token)));
        }
      });

      ws.addEventListener('error', () => {
        if (gen !== this.#generation) {
          return;
        }
        rejectOnce(new Error('WebSocket error connecting to kinevium-core'));
      });

      ws.addEventListener('close', (event) => {
        if (gen !== this.#generation) {
          return;
        }
        if (this.#ws === ws) {
          this.#ws = null;
        }
        const reason =
          event.code === 4401
            ? 'Authentication failed (4401)'
            : `Disconnected from core (close code ${event.code})`;
        if (!settled) {
          rejectOnce(new Error(reason));
        }
        this.#setDisconnected(reason);
      });
    });
  }

  #handleProtocolMessage(msg, token) {
    if (!msg || typeof msg !== 'object' || typeof msg.msg_type !== 'string') {
      return null;
    }

    switch (msg.msg_type) {
      case 'hello': {
        const peerVersion = String(msg.protocol_version ?? '');
        const [major = '', minor = ''] = peerVersion.split('.');
        if (major !== PROTOCOL_VERSION_MAJOR || msg.schema_version !== MODEL_SCHEMA_VERSION) {
          this.#setDisconnected(
            `Incompatible core protocol ${peerVersion} / schema ${String(msg.schema_version)}`,
          );
          return msg;
        }
        this.#protocolVersion = peerVersion;
        this.#schemaVersion = msg.schema_version;
        this.#activeMode = typeof msg.mode === 'string' ? msg.mode : 'offline';
        this.#capabilities = Array.isArray(msg.supported_capabilities)
          ? [...msg.supported_capabilities]
          : [];
        // Same major, different minor (or core-declared read_only): read-only compatible subset.
        this.#compatMode =
          minor !== PROTOCOL_VERSION_MINOR || msg.compat_mode === 'read_only' ? 'read_only' : 'full';
        this.#permissions = (Array.isArray(msg.permissions) ? msg.permissions : []).filter(
          (perm) => this.#compatMode === 'full' || perm !== 'mutate',
        );
        this.#liveActionsEnabled = false;
        this.#emitStatus();
        return msg;
      }

      case 'snapshot': {
        const modelSeq = msg.model?.sequence ?? 0;
        if (
          typeof msg.stream_id !== 'string' ||
          msg.stream_id.length === 0 ||
          msg.stream_id === this.#streamId ||
          this.#oldStreams.has(msg.stream_id) ||
          msg.seq !== modelSeq
        ) {
          this.#state = 'resynchronising';
          this.#stale = this.#model !== null;
          this.#liveActionsEnabled = false;
          this.#lastError = 'Invalid or non-fresh snapshot received from core';
          this.#emitStatus();
          return msg;
        }
        if (this.#streamId !== null) {
          this.#oldStreams.add(this.#streamId);
        }
        this.#streamId = msg.stream_id;
        this.#lastSeq = msg.seq;
        this.#model = structuredClone(msg.model);
        this.#stale = false;
        this.#lastError = null;
        this.#state = 'connected';
        this.#liveActionsEnabled =
          this.#compatMode === 'full' &&
          this.#activeMode !== 'offline' &&
          this.#permissions.includes('mutate');
        this.#emitStatus();
        return msg;
      }

      case 'delta': {
        if (this.#streamId === null || this.#lastSeq === null || this.#model === null) {
          this.#freezeAndResync('No snapshot received before delta');
          return msg;
        }
        if (msg.stream_id !== this.#streamId) {
          return msg;
        }
        if (this.#stale || msg.seq <= this.#lastSeq) {
          return msg;
        }
        if (msg.prev_seq !== this.#lastSeq || msg.seq !== msg.prev_seq + 1) {
          this.#freezeAndResync(
            `Sequence gap: expected prev_seq=${this.#lastSeq}, seq=${this.#lastSeq + 1}, got prev_seq=${msg.prev_seq}, seq=${msg.seq}`,
          );
          return msg;
        }
        const candidate = structuredClone(this.#model);
        const ops = Array.isArray(msg.ops) ? msg.ops : [];
        for (const op of ops) {
          if (!op || !MODEL_COLLECTIONS.has(op.collection)) {
            this.#freezeAndResync(`Invalid delta collection: ${String(op?.collection)}`);
            return msg;
          }
          const col = candidate[op.collection] ?? {};
          if (op.op === 'set') {
            if (!op.value || typeof op.value !== 'object' || Array.isArray(op.value) || op.value.id !== op.key) {
              this.#freezeAndResync(`Invalid set op for ${op.collection}:${op.key}`);
              return msg;
            }
            col[op.key] = structuredClone(op.value);
            candidate[op.collection] = col;
          } else if (op.op === 'remove') {
            if (op.value !== null && op.value !== undefined) {
              this.#freezeAndResync(`Invalid remove op for ${op.collection}:${op.key}`);
              return msg;
            }
            delete col[op.key];
            candidate[op.collection] = col;
          } else {
            this.#freezeAndResync(`Unknown delta op: ${String(op.op)}`);
            return msg;
          }
        }
        candidate.sequence = msg.seq;
        candidate.t = msg.t;
        this.#model = candidate;
        this.#lastSeq = msg.seq;
        this.#lastError = null;
        this.#emitStatus();
        return msg;
      }

      case 'error': {
        const sanitized = {
          ...msg,
          message: redactSecret(msg.message ?? '', token),
        };
        this.#lastError = `${sanitized.code}: ${sanitized.message}`;
        if (
          sanitized.code === 'auth_failed' ||
          sanitized.code === 'auth_timeout' ||
          sanitized.code === 'protocol_incompatible'
        ) {
          this.#setDisconnected(this.#lastError);
        } else {
          this.#emitStatus();
        }
        return sanitized;
      }

      case 'ack':
        return msg;

      default:
        return null;
    }
  }

  #freezeAndResync(reason) {
    this.#stale = true;
    this.#liveActionsEnabled = false;
    this.#state = 'resynchronising';
    this.#lastError = reason;
    this.#emitStatus();
    this.requestSnapshot();
  }
}

function terminateChild(child) {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(termTimer);
      clearTimeout(killTimer);
      resolve();
    };
    child.once('exit', finish);
    try {
      child.stdin.end();
    } catch {
      // Ignore broken stdin pipe during shutdown.
    }
    const termTimer = setTimeout(() => {
      if (!done) {
        try {
          child.kill('SIGTERM');
        } catch {
          finish();
        }
      }
    }, DEFAULT_STOP_GRACE_MS);
    const killTimer = setTimeout(() => {
      if (!done) {
        try {
          child.kill('SIGKILL');
        } catch {
          finish();
        }
      }
    }, DEFAULT_STOP_GRACE_MS * 2);
  });
}
