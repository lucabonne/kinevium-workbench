// Tests for D70 CoreClient state machine (Regression Scenario #4) and CoreManager integration.

import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
import { after, before, describe, it } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { CoreManager } from '../electron/core-manager.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(HERE, '..');
const REPO_ROOT = path.resolve(APP_ROOT, '..');
const TSC_BIN = path.join(APP_ROOT, 'node_modules', '.bin', 'tsc');

let tmpOutDir;
let CoreClient;

function makeModel(sequence = 1, rateHz = 10.0) {
  return {
    schema_version: 1,
    sequence,
    t: 1734796800.0 + sequence,
    workspaces: {
      'ws-demo': {
        id: 'ws-demo',
        trust_state: 'untrusted',
        repositories: [],
        source_ids: ['src-lidar'],
      },
    },
    targets: {
      'target-demo': {
        id: 'target-demo',
        label: 'Synthetic Demo',
        kind: 'recorded',
        environment: 'recorded',
      },
    },
    runtime: {
      'rt-lidar': {
        id: 'rt-lidar',
        context_id: 'ctx-0',
        fqn: '/lidar_driver',
        presence: 'recorded',
        first_seen: 1734796800.0,
        last_seen: 1734796800.0,
      },
    },
    topics: {
      'topic-scan': {
        id: 'topic-scan',
        context_id: 'ctx-0',
        name: '/scan',
        interface_ids: ['iface-scan'],
        endpoint_ids: [],
        rate_hz: rateHz,
      },
    },
    issues: {},
    sources: {},
    associations: {},
  };
}

before(async () => {
  tmpOutDir = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-core-client-'));
  fs.writeFileSync(path.join(tmpOutDir, 'package.json'), JSON.stringify({ type: 'module' }));
  execFileSync(
    TSC_BIN,
    [
      path.join(APP_ROOT, 'src', 'lib', 'core-client.ts'),
      path.join(APP_ROOT, 'src', 'lib', 'protocol.ts'),
      '--outDir',
      tmpOutDir,
      '--module',
      'ESNext',
      '--moduleResolution',
      'bundler',
      '--target',
      'ES2022',
      '--strict',
      '--skipLibCheck',
      '--ignoreConfig',
    ],
    { stdio: 'pipe' },
  );
  const mod = await import(pathToFileURL(path.join(tmpOutDir, 'core-client.js')).href);
  CoreClient = mod.CoreClient;
});

after(() => {
  if (tmpOutDir) {
    fs.rmSync(tmpOutDir, { recursive: true, force: true });
  }
});

describe('CoreClient D70 Regression Scenario #4', () => {
  it('handles snapshot, valid delta, duplicates, old stream, gap freeze/resync, unsaved edits, and op reconciliation', () => {
    const client = new CoreClient();
    assert.equal(client.getSnapshot().state, 'offline');
    assert.equal(client.getSnapshot().liveActionsEnabled, false);

    // Register local unsaved edit + in-flight command before disconnect/resync.
    client.setUnsavedEdit({
      id: 'edit-1',
      targetId: 'src-lidar',
      field: 'note',
      value: 'keep this draft safe',
      updatedAt: 100,
    });
    client.registerPendingOp({
      operationId: 'op-42',
      cmdId: 'cmd-42',
      kind: 'save_summary',
      sentAt: 101,
    });

    client.beginConnecting();
    assert.equal(client.getSnapshot().state, 'connecting');

    const helloRes = client.handleHello({
      msg_type: 'hello',
      protocol_version: '1.0',
      schema_version: 1,
      mode: 'local',
      supported_capabilities: ['snapshot.v1', 'delta.v1'],
      permissions: ['read', 'mutate'],
    });
    assert.equal(helloRes.ok, true);

    const snap1Res = client.applySnapshot({
      msg_type: 'snapshot',
      stream_id: 'stream-1',
      seq: 1,
      model: makeModel(1, 10.0),
    });
    assert.equal(snap1Res.ok, true);
    let state = client.getSnapshot();
    assert.equal(state.state, 'connected');
    assert.equal(state.stale, false);
    assert.equal(state.liveActionsEnabled, true);
    assert.equal(state.streamId, 'stream-1');
    assert.equal(state.lastSeq, 1);

    // Apply matching sequential delta (seq 1 -> 2).
    const applied = client.applyDelta({
      msg_type: 'delta',
      stream_id: 'stream-1',
      prev_seq: 1,
      seq: 2,
      t: 1734796802.0,
      ops: [
        {
          op: 'set',
          collection: 'topics',
          key: 'topic-scan',
          value: { ...makeModel(2, 12.5).topics['topic-scan'] },
        },
      ],
    });
    assert.equal(applied.result, 'applied');
    assert.equal(client.getSnapshot().lastSeq, 2);
    assert.equal(client.getSnapshot().model.topics['topic-scan'].rate_hz, 12.5);

    // Inject duplicate delta (seq <= lastSeq): ignored cleanly.
    const dup = client.applyDelta({
      msg_type: 'delta',
      stream_id: 'stream-1',
      prev_seq: 1,
      seq: 2,
      t: 1734796802.0,
      ops: [],
    });
    assert.equal(dup.result, 'ignored_duplicate');
    assert.equal(client.getSnapshot().stale, false);
    assert.equal(client.getSnapshot().state, 'connected');

    // Inject delayed delta from old/other stream: ignored cleanly.
    const oldStream = client.applyDelta({
      msg_type: 'delta',
      stream_id: 'stream-old-0',
      prev_seq: 2,
      seq: 3,
      t: 1734796803.0,
      ops: [],
    });
    assert.equal(oldStream.result, 'ignored_old_stream');
    assert.equal(client.getSnapshot().stale, false);
    assert.equal(client.getSnapshot().state, 'connected');

    // Inject sequence gap (missing seq 3): freezes view, disables live actions, emits request_snapshot.
    const gap = client.applyDelta({
      msg_type: 'delta',
      stream_id: 'stream-1',
      prev_seq: 3,
      seq: 4,
      t: 1734796804.0,
      ops: [
        {
          op: 'set',
          collection: 'topics',
          key: 'topic-scan',
          value: { ...makeModel(4, 99.0).topics['topic-scan'] },
        },
      ],
    });
    assert.equal(gap.result, 'resync_required');
    assert.equal(gap.command?.msg_type, 'request_snapshot');

    state = client.getSnapshot();
    assert.equal(state.state, 'resynchronising');
    assert.equal(state.stale, true);
    assert.equal(state.liveActionsEnabled, false);
    // Model stays frozen at last valid seq=2.
    assert.equal(state.lastSeq, 2);
    assert.equal(state.model.topics['topic-scan'].rate_hz, 12.5);

    // Further deltas while stale are ignored.
    const whileStale = client.applyDelta({
      msg_type: 'delta',
      stream_id: 'stream-1',
      prev_seq: 2,
      seq: 3,
      t: 1734796803.0,
      ops: [],
    });
    assert.equal(whileStale.result, 'ignored_stale');

    // Reusing old stream_id for replacement snapshot is rejected.
    const reused = client.applySnapshot({
      msg_type: 'snapshot',
      stream_id: 'stream-1',
      seq: 5,
      model: makeModel(5, 15.0),
    });
    assert.equal(reused.ok, false);
    assert.equal(client.getSnapshot().stale, true);

    // Replacement snapshot with fresh stream_id recovers cleanly.
    const recovered = client.applySnapshot({
      msg_type: 'snapshot',
      stream_id: 'stream-2',
      seq: 5,
      model: makeModel(5, 15.0),
    });
    assert.equal(recovered.ok, true);
    state = client.getSnapshot();
    assert.equal(state.state, 'connected');
    assert.equal(state.stale, false);
    assert.equal(state.streamId, 'stream-2');
    assert.equal(state.lastSeq, 5);
    assert.equal(state.model.topics['topic-scan'].rate_hz, 15.0);

    // Disconnect keeps unsaved local edits separate and marks pending op interrupted without retry.
    client.markDisconnected('socket closed');
    state = client.getSnapshot();
    assert.equal(state.state, 'disconnected');
    assert.equal(state.stale, true);
    assert.equal(state.liveActionsEnabled, false);
    assert.equal(state.unsavedEdits.length, 1);
    assert.equal(state.unsavedEdits[0].value, 'keep this draft safe');
    assert.equal(state.pendingOps.length, 1);
    assert.equal(state.pendingOps[0].status, 'unknown_after_disconnect');

    // Reconcile interrupted op by operation_id without repeating any mutation.
    const didReconcile = client.reconcileOperation('op-42', 'completed', 'found in journal');
    assert.equal(didReconcile, true);
    state = client.getSnapshot();
    assert.equal(state.pendingOps[0].status, 'reconciled_completed');
    assert.equal(state.pendingOps[0].reason, 'found in journal');
    assert.equal(state.unsavedEdits.length, 1);
  });

  describe('operation_outcome_unknown (KL-10, D70)', () => {
    const unknownError = (cmdId) => ({
      msg_type: 'error',
      code: 'operation_outcome_unknown',
      message: 'Operation outcome is not confirmed; it will not be repeated',
      cmd_id: cmdId,
      recoverable: true,
    });
    const withPending = () => {
      const client = new CoreClient();
      client.registerPendingOp({ operationId: 'op-1', cmdId: 'cmd-1', kind: 'request_ai_task', sentAt: 1 });
      client.registerPendingOp({ operationId: 'op-2', cmdId: 'cmd-2', kind: 'request_ai_task', sentAt: 2 });
      return client;
    };
    const statusOf = (client, id) =>
      client.getSnapshot().pendingOps.find((op) => op.operationId === id).status;

    it('marks only the named operation unknown and sends nothing', () => {
      const client = withPending();
      assert.deepEqual(client.handleMessage(unknownError('cmd-1')), []);
      assert.equal(statusOf(client, 'op-1'), 'outcome_unknown');
      assert.equal(statusOf(client, 'op-2'), 'pending');
      assert.deepEqual(client.getSnapshot().unresolvedOps.map((op) => op.operationId), ['op-1']);
    });

    it('is reconciled by a later journal answer or a human, never by a resend', () => {
      const client = withPending();
      client.handleMessage(unknownError('cmd-1'));
      client.handleMessage({ msg_type: 'ack', cmd_id: 'cmd-1', operation_id: 'cmd-1', status: 'ok' });
      assert.equal(statusOf(client, 'op-1'), 'reconciled_completed');

      client.markDisconnected('socket closed');
      assert.equal(statusOf(client, 'op-2'), 'unknown_after_disconnect');
      assert.deepEqual(client.handleMessage(unknownError('cmd-2')), []);
      assert.equal(statusOf(client, 'op-2'), 'outcome_unknown');
      client.reconcileOperation('op-2', 'aborted', 'checked on target');
      assert.equal(statusOf(client, 'op-2'), 'reconciled_aborted');
      assert.deepEqual(client.getSnapshot().unresolvedOps, []);
    });

    it('does not downgrade a resolved operation or invent one', () => {
      const client = withPending();
      client.handleMessage({ msg_type: 'ack', cmd_id: 'cmd-1', status: 'ok' });
      client.handleMessage(unknownError('cmd-1'));
      assert.equal(statusOf(client, 'op-1'), 'acknowledged');
      client.handleMessage(unknownError('cmd-none'));
      client.handleMessage(unknownError(null));
      assert.equal(client.getSnapshot().pendingOps.length, 2);
      assert.equal(statusOf(client, 'op-2'), 'pending');
    });

    it('a refusal closes a pending operation but never an operation whose outcome is unknown', () => {
      const refusal = (code, cmdId) => ({ msg_type: 'error', code, message: 'refused', cmd_id: cmdId });
      const client = withPending();
      client.handleMessage(refusal('read_only_mode', 'cmd-1'));
      assert.equal(statusOf(client, 'op-1'), 'reconciled_aborted');
      client.markDisconnected('socket closed');
      client.handleMessage(refusal('capability_unavailable', 'cmd-2'));
      assert.equal(statusOf(client, 'op-2'), 'unknown_after_disconnect');
      // The ID was used for another command: this proves nothing about the outcome.
      client.handleMessage(refusal('operation_id_conflict', 'cmd-2'));
      assert.equal(statusOf(client, 'op-2'), 'outcome_unknown');
    });
  });

  it('rejects invalid delta patch atomically without partial mutation', () => {
    const client = new CoreClient();
    client.handleHello({
      msg_type: 'hello',
      protocol_version: '1.0',
      schema_version: 1,
      mode: 'offline',
      permissions: ['read'],
    });
    client.applySnapshot({
      msg_type: 'snapshot',
      stream_id: 's-atomic',
      seq: 1,
      model: makeModel(1, 10.0),
    });
    assert.equal(client.getSnapshot().liveActionsEnabled, false);

    const outgoing = client.handleMessage({
      msg_type: 'delta',
      stream_id: 's-atomic',
      prev_seq: 1,
      seq: 2,
      t: 1734796802.0,
      ops: [
        {
          op: 'set',
          collection: 'topics',
          key: 'topic-scan',
          value: { ...makeModel(2, 20.0).topics['topic-scan'] },
        },
        {
          op: 'set',
          collection: 'topics',
          key: 'topic-mismatch',
          value: { id: 'wrong-id', context_id: 'ctx-0', name: '/bad' },
        },
      ],
    });
    assert.equal(outgoing.length, 1);
    assert.equal(outgoing[0].msg_type, 'request_snapshot');
    const snap = client.getSnapshot();
    assert.equal(snap.state, 'resynchronising');
    assert.equal(snap.stale, true);
    assert.equal(snap.model.topics['topic-scan'].rate_hz, 10.0);
  });
});

describe('CoreManager integration with kinevium-core --serve', () => {
  it('connects via stdin token, emits zero secrets, reconnects with fresh streamId, and marks disconnected on kill', async () => {
    const seenMessages = [];
    const seenStatuses = [];
    const manager = new CoreManager({ mode: 'offline' });
    manager.on('status', (s) => seenStatuses.push(s));
    manager.on('protocol-message', (m) => seenMessages.push(m));

    try {
      const s1 = await manager.openOfflineDemo();
      assert.equal(s1.state, 'connected');
      assert.equal(s1.mode, 'offline');
      assert.equal(s1.stale, false);
      assert.equal(s1.liveActionsEnabled, false);
      assert.equal(s1.modelSummary?.nodeCount, 3);
      assert.equal(s1.modelSummary?.topicCount, 2);
      assert.equal(s1.modelSummary?.issueCount, 2);
      assert.equal(s1.modelSummary?.trustState, 'untrusted');
      assert.equal(s1.modelSummary?.targetKind, 'recorded');
      assert.ok(s1.streamId);
      assert.equal('token' in s1, false);
      assert.ok(seenStatuses.some((s) => s.state === 'connecting'));
      assert.ok(seenMessages.some((m) => m.msg_type === 'hello'));
      assert.ok(seenMessages.some((m) => m.msg_type === 'snapshot'));

      const firstStreamId = s1.streamId;
      const s2 = await manager.reconnect();
      assert.equal(s2.state, 'connected');
      assert.equal(s2.stale, false);
      assert.notEqual(s2.streamId, firstStreamId);

      await manager.stop();
      assert.equal(manager.getStatus().state, 'offline');
      assert.equal(manager.getStatus().stale, true);
      assert.equal(manager.getStatus().liveActionsEnabled, false);
    } finally {
      await manager.stop();
    }
  });

  it('rejects wrong token with 4401 without leaking snapshot and handles killed core', async () => {
    const venvPython = path.join(REPO_ROOT, '.venv', 'bin', 'python');
    const corePkgDir = path.join(REPO_ROOT, 'core', 'kinevium_core');
    const realToken = crypto.randomBytes(24).toString('base64url');
    const child = spawn(venvPython, ['-m', 'kinevium_core', '--serve'], {
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONPATH: corePkgDir },
    });

    try {
      child.stdin.write(`${JSON.stringify({ token: realToken, mode: 'offline' })}\n`);
      const rl = readline.createInterface({ input: child.stdout });
      const readyLine = await new Promise((resolve) => rl.once('line', resolve));
      rl.close();
      const ready = JSON.parse(readyLine);
      assert.equal(ready.host, '127.0.0.1');

      // Wrong token must be rejected with 4401 and zero snapshot leaked.
      const badManager = new CoreManager({
        externalEndpoint: { host: ready.host, port: ready.port, token: `wrong-${realToken}` },
      });
      const badStatus = await badManager.start();
      assert.equal(badStatus.state, 'disconnected');
      assert.equal(badStatus.stale, true);
      assert.equal(badStatus.liveActionsEnabled, false);
      assert.equal(badStatus.model, null);
      assert.equal(JSON.stringify(badStatus).includes(realToken), false);

      // Valid token connects, then killing core marks disconnected + stale.
      const goodManager = new CoreManager({
        externalEndpoint: { host: ready.host, port: ready.port, token: realToken },
      });
      const disconnectedPromise = new Promise((resolve) => {
        goodManager.on('status', (status) => {
          if (status.state === 'disconnected') resolve(status);
        });
      });

      const okStatus = await goodManager.start();
      assert.equal(okStatus.state, 'connected');
      assert.equal(okStatus.stale, false);
      assert.ok(okStatus.model);

      child.kill('SIGTERM');
      const afterKill = await disconnectedPromise;
      assert.equal(afterKill.state, 'disconnected');
      assert.equal(afterKill.stale, true);
      assert.equal(afterKill.liveActionsEnabled, false);
      await goodManager.stop();
    } finally {
      if (child.exitCode === null) {
        child.kill('SIGKILL');
      }
    }
  });

  it('leaves no core running after overlapping starts and a stop', async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kinevium-starts-'));
    // Runs the real core, after noting its PID, so the file lists every core that was started.
    const launch = [
      'import os, runpy, sys',
      'with open(os.environ["CORE_PIDS"], "a") as fh: fh.write(f"{os.getpid()}\\n")',
      'sys.argv = ["kinevium_core", "--serve"]',
      'runpy.run_module("kinevium_core", run_name="__main__")',
    ].join('\n');
    const manager = new CoreManager({
      command: path.join(REPO_ROOT, '.venv', 'bin', 'python'),
      args: ['-c', launch],
      env: {
        ...process.env,
        PYTHONPATH: path.join(REPO_ROOT, 'core', 'kinevium_core'),
        CORE_PIDS: path.join(dir, 'pids'),
      },
    });
    let pids = [];
    try {
      await Promise.all([manager.start('offline'), manager.start('offline'), manager.start('offline')]);
      assert.equal(manager.getStatus().state, 'connected');
      await manager.stop();
      assert.equal(manager.getStatus().state, 'offline');
      pids = fs.readFileSync(path.join(dir, 'pids'), 'utf8').trim().split('\n').map(Number);
      for (const pid of pids) {
        assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' }, `core ${pid} still runs`);
      }
    } finally {
      await manager.stop();
      for (const pid of pids) {
        try {
          process.kill(pid, 'SIGKILL'); // a lost core would keep this test process alive
        } catch {
          // Already gone, as expected.
        }
      }
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

  it('survives a core that exits without reading its input', async () => {
    const uncaught = [];
    const onUncaught = (err) => uncaught.push(err);
    process.on('uncaughtException', onUncaught);
    try {
      const manager = new CoreManager({ command: 'true', args: [], env: { ...process.env } });
      // More than a pipe holds, so the write is still pending when the process ends.
      const status = await manager.start('x'.repeat(1_000_000));
      assert.equal(status.state, 'disconnected');
    } finally {
      process.off('uncaughtException', onUncaught);
    }
    assert.deepEqual(uncaught, []);
  });

  it('refuses non-loopback external endpoint host', async () => {
    const manager = new CoreManager({
      externalEndpoint: {
        host: '0.0.0.0',
        port: 9999,
        token: crypto.randomBytes(24).toString('base64url'),
      },
    });
    const status = await manager.start();
    assert.equal(status.state, 'disconnected');
    assert.equal(status.stale, true);
    assert.match(status.lastError ?? '', /non-loopback/i);
  });
});

function helloFor(version, extra = {}) {
  return {
    msg_type: 'hello',
    protocol_version: version,
    schema_version: 1,
    mode: 'local',
    supported_capabilities: ['snapshot.v1', 'delta.v1'],
    permissions: ['read', 'mutate'],
    ...extra,
  };
}

describe('Version negotiation and mixed-version read-only fallback (design §12, D46/D70)', () => {
  it('same major + same minor connects in full mode and may enable live actions', () => {
    const client = new CoreClient();
    assert.equal(client.handleHello(helloFor('1.0')).ok, true);
    client.applySnapshot({ msg_type: 'snapshot', stream_id: 's-full', seq: 1, model: makeModel(1) });
    const snap = client.getSnapshot();
    assert.equal(snap.compatMode, 'full');
    assert.equal(snap.liveActionsEnabled, true);
    assert.equal(client.isCommandAllowed('request_ai_task'), true);
  });

  it('same major + different minor connects read-only: no mutate permission, mutating commands disabled', () => {
    const client = new CoreClient();
    const res = client.handleHello(helloFor('1.7'));
    assert.equal(res.ok, true);
    client.applySnapshot({ msg_type: 'snapshot', stream_id: 's-ro', seq: 1, model: makeModel(1) });
    const snap = client.getSnapshot();
    assert.equal(snap.state, 'connected');
    assert.equal(snap.compatMode, 'read_only');
    assert.equal(snap.liveActionsEnabled, false);
    assert.deepEqual(snap.permissions, ['read']);
    assert.equal(client.isCommandAllowed('request_ai_task'), false);
    for (const allowed of ['ping', 'request_snapshot', 'select_scope', 'auth']) {
      assert.equal(client.isCommandAllowed(allowed), true, allowed);
    }
  });

  it('honours a core-declared read_only compat_mode even when versions match', () => {
    const client = new CoreClient();
    client.handleHello(helloFor('1.0', { compat_mode: 'read_only' }));
    assert.equal(client.getSnapshot().compatMode, 'read_only');
    assert.equal(client.getSnapshot().liveActionsEnabled, false);
  });

  it('different major is refused with a clear disconnected status', () => {
    const client = new CoreClient();
    const res = client.handleHello(helloFor('2.0'));
    assert.equal(res.ok, false);
    assert.match(res.reason, /incompatible protocol_version 2\.0/);
    const snap = client.getSnapshot();
    assert.equal(snap.state, 'disconnected');
    assert.equal(snap.liveActionsEnabled, false);
    assert.match(snap.lastError ?? '', /incompatible protocol_version/);
  });

  it('malformed or missing version is refused', () => {
    for (const bad of ['', 'garbage', '1']) {
      const client = new CoreClient();
      assert.equal(client.handleHello(helloFor(bad)).ok, false, bad);
    }
  });
});

describe('CoreManager mixed-version handling (fake WebSocket)', () => {
  function fakeWebSocketFor(hello) {
    return class FakeWebSocket {
      static sent = [];
      readyState = 0;
      #listeners = new Map();
      constructor() {
        queueMicrotask(() => {
          this.readyState = 1;
          this.#emit('open', {});
        });
      }
      addEventListener(type, fn) {
        this.#listeners.set(type, [...(this.#listeners.get(type) ?? []), fn]);
      }
      #emit(type, event) {
        for (const fn of this.#listeners.get(type) ?? []) fn(event);
      }
      send(raw) {
        const msg = JSON.parse(raw);
        FakeWebSocket.sent.push(msg);
        if (msg.msg_type !== 'auth') return;
        queueMicrotask(() => {
          this.#emit('message', { data: JSON.stringify(hello) });
          if (hello.protocol_version.startsWith('1.')) {
            this.#emit('message', {
              data: JSON.stringify({
                msg_type: 'snapshot',
                stream_id: 'fake-stream',
                seq: 1,
                model: makeModel(1),
              }),
            });
          }
        });
      }
      close() {
        this.readyState = 3;
      }
    };
  }

  it('sends its protocol version in auth and connects read-only on minor mismatch', async () => {
    const WebSocketImpl = fakeWebSocketFor(helloFor('1.9', { compat_mode: 'read_only' }));
    const manager = new CoreManager({
      WebSocketImpl,
      externalEndpoint: { host: '127.0.0.1', port: 65000, token: crypto.randomBytes(24).toString('base64url') },
    });
    try {
      const status = await manager.start();
      assert.equal(WebSocketImpl.sent[0].client_protocol_version, '1.0');
      assert.equal(status.state, 'connected');
      assert.equal(status.compatMode, 'read_only');
      assert.equal(status.liveActionsEnabled, false);
      assert.deepEqual(status.permissions, ['read']);
    } finally {
      await manager.stop();
    }
  });

  it('refuses a major mismatch with a clear status', async () => {
    const WebSocketImpl = fakeWebSocketFor(helloFor('2.0'));
    const manager = new CoreManager({
      WebSocketImpl,
      externalEndpoint: { host: '127.0.0.1', port: 65000, token: crypto.randomBytes(24).toString('base64url') },
    });
    try {
      const status = await manager.start();
      assert.equal(status.state, 'disconnected');
      assert.equal(status.model, null);
      assert.match(status.lastError ?? '', /Incompatible core protocol 2\.0/);
    } finally {
      await manager.stop();
    }
  });
});

describe('Main-to-renderer event order keeps the view live (D70, E02)', () => {
  // A scriptable fake core: every auth or request_snapshot gets a hello (auth only) and a
  // snapshot on a fresh stream_id, as the real core does (ws_server assigns uuid4 per snapshot).
  function scriptedCore() {
    let streams = 0;
    return class ScriptedWebSocket {
      readyState = 0;
      #listeners = new Map();
      constructor() {
        queueMicrotask(() => {
          this.readyState = 1;
          this.#emit('open', {});
        });
      }
      addEventListener(type, fn) {
        this.#listeners.set(type, [...(this.#listeners.get(type) ?? []), fn]);
      }
      #emit(type, event) {
        for (const fn of this.#listeners.get(type) ?? []) fn(event);
      }
      #snapshot() {
        streams += 1;
        const msg = { msg_type: 'snapshot', stream_id: `stream-${streams}`, seq: 1, model: makeModel(1) };
        this.#emit('message', { data: JSON.stringify(msg) });
      }
      send(raw) {
        const msg = JSON.parse(raw);
        if (msg.msg_type === 'auth') {
          queueMicrotask(() => {
            this.#emit('message', { data: JSON.stringify(helloFor('1.0')) });
            this.#snapshot();
          });
        } else if (msg.msg_type === 'request_snapshot') {
          queueMicrotask(() => this.#snapshot());
        }
      }
      close() {
        this.readyState = 3;
      }
    };
  }

  // Feed CoreManager events to a renderer CoreClient exactly as App.svelte does.
  function wireRenderer(manager, events) {
    const client = new CoreClient();
    manager.on('status', (status) => {
      events.push(['status', status.streamId]);
      client.hydrateFromStatus(status);
    });
    manager.on('protocol-message', (msg) => {
      events.push([msg.msg_type, msg.stream_id ?? null]);
      for (const cmd of client.handleMessage(msg)) {
        if (cmd.msg_type === 'request_snapshot') manager.requestSnapshot();
      }
    });
    return client;
  }

  async function settle() {
    for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
  }

  it('forwards a snapshot before the status that carries its stream_id', async () => {
    const events = [];
    const manager = new CoreManager({
      WebSocketImpl: scriptedCore(),
      externalEndpoint: { host: '127.0.0.1', port: 65000, token: crypto.randomBytes(24).toString('base64url') },
    });
    wireRenderer(manager, events);
    try {
      await manager.start();
      await settle();
      const snapAt = events.findIndex(([kind, id]) => kind === 'snapshot' && id === 'stream-1');
      const statusAt = events.findIndex(([kind, id]) => kind === 'status' && id === 'stream-1');
      assert.ok(snapAt >= 0 && statusAt >= 0, JSON.stringify(events));
      assert.ok(snapAt < statusAt, `snapshot must reach the renderer first: ${JSON.stringify(events)}`);
    } finally {
      await manager.stop();
    }
  });

  it('renderer is connected and not stale after the first and a requested snapshot', async () => {
    const events = [];
    const manager = new CoreManager({
      WebSocketImpl: scriptedCore(),
      externalEndpoint: { host: '127.0.0.1', port: 65000, token: crypto.randomBytes(24).toString('base64url') },
    });
    const client = wireRenderer(manager, events);
    try {
      await manager.start();
      await settle();
      let view = client.getSnapshot();
      assert.equal(view.state, 'connected', JSON.stringify(view.lastError));
      assert.equal(view.stale, false);
      assert.equal(view.streamId, 'stream-1');

      manager.requestSnapshot();
      await settle();
      view = client.getSnapshot();
      assert.equal(view.state, 'connected', JSON.stringify(view.lastError));
      assert.equal(view.stale, false);
      assert.equal(view.streamId, 'stream-2');
      assert.equal(manager.getStatus().streamId, 'stream-2');
      // Exactly one snapshot per request: no resynchronisation loop.
      assert.equal(events.filter(([kind]) => kind === 'snapshot').length, 2);
    } finally {
      await manager.stop();
    }
  });
});

describe('Core restart never replays commands (P0-13 / E02, D70)', () => {
  function recordingWebSocket() {
    return class RecordingWebSocket {
      static instances = [];
      static streamCounter = 0;
      readyState = 0;
      sent = [];
      #listeners = new Map();
      constructor() {
        RecordingWebSocket.instances.push(this);
        queueMicrotask(() => {
          this.readyState = 1;
          this.#emit('open', {});
        });
      }
      addEventListener(type, fn) {
        this.#listeners.set(type, [...(this.#listeners.get(type) ?? []), fn]);
      }
      #emit(type, event) {
        for (const fn of this.#listeners.get(type) ?? []) fn(event);
      }
      send(raw) {
        const msg = JSON.parse(raw);
        this.sent.push(msg);
        if (msg.msg_type !== 'auth') return;
        RecordingWebSocket.streamCounter += 1;
        const streamId = `restart-stream-${RecordingWebSocket.streamCounter}`;
        queueMicrotask(() => {
          this.#emit('message', { data: JSON.stringify(helloFor('1.0')) });
          this.#emit('message', {
            data: JSON.stringify({
              msg_type: 'snapshot',
              stream_id: streamId,
              seq: 1,
              model: makeModel(1),
            }),
          });
        });
      }
      killCore() {
        this.readyState = 3;
        this.#emit('close', { code: 1006 });
      }
      close() {
        this.readyState = 3;
      }
    };
  }

  it('re-authenticates after the core process dies without re-sending any prior command', async () => {
    const WebSocketImpl = recordingWebSocket();
    const manager = new CoreManager({
      WebSocketImpl,
      externalEndpoint: {
        host: '127.0.0.1',
        port: 65000,
        token: crypto.randomBytes(24).toString('base64url'),
      },
    });
    try {
      const s1 = await manager.start();
      assert.equal(s1.state, 'connected');
      assert.equal(manager.requestSnapshot('cmd-before-restart'), true);

      WebSocketImpl.instances[0].killCore();
      assert.equal(manager.getStatus().state, 'disconnected');
      assert.equal(manager.getStatus().stale, true);
      assert.equal(manager.getStatus().liveActionsEnabled, false);
      assert.equal(manager.requestSnapshot('cmd-while-down'), false, 'no send on a dead socket');

      const s2 = await manager.reconnect();
      assert.equal(s2.state, 'connected');
      assert.notEqual(s2.streamId, s1.streamId);

      const allSent = WebSocketImpl.instances.flatMap((ws) => ws.sent);
      assert.deepEqual(
        WebSocketImpl.instances[1].sent.map((m) => m.msg_type),
        ['auth'],
        'the restarted core only ever sees an auth frame',
      );
      assert.equal(allSent.filter((m) => m.cmd_id === 'cmd-before-restart').length, 1);
      assert.equal(allSent.filter((m) => m.cmd_id === 'cmd-while-down').length, 0);
    } finally {
      await manager.stop();
    }
  });

  it('a new connection attempt marks unanswered commands as unconfirmed, and only a final status settles them', () => {
    for (const interrupt of [
      (c) => c.beginConnecting(),
      (c) => c.hydrateFromStatus({ ...c.getSnapshot(), state: 'connecting' }),
    ]) {
      const client = new CoreClient();
      client.handleHello(helloFor('1.0'));
      client.applySnapshot({ msg_type: 'snapshot', stream_id: 's-a', seq: 1, model: makeModel(1) });
      client.registerPendingOp({ operationId: 'op-1', cmdId: 'cmd-1', kind: 'request_ai_task', sentAt: 1 });
      interrupt(client);
      assert.equal(client.getSnapshot().unresolvedOps.length, 1);
      client.applyAck({ msg_type: 'ack', cmd_id: 'cmd-1', operation_id: 'op-1', status: 'accepted' });
      assert.equal(client.getSnapshot().unresolvedOps.length, 1);
      client.applyAck({ msg_type: 'ack', cmd_id: 'cmd-1', operation_id: 'op-1', status: 'ok' });
      assert.equal(client.getSnapshot().pendingOps[0].status, 'reconciled_completed');
    }
  });

  it('surfaces interrupted commands as unknown outcome and emits no command on resnapshot', () => {
    const client = new CoreClient();
    client.handleHello(helloFor('1.0'));
    client.applySnapshot({ msg_type: 'snapshot', stream_id: 's-a', seq: 1, model: makeModel(1) });
    client.registerPendingOp({ operationId: 'op-1', cmdId: 'cmd-1', kind: 'request_ai_task', sentAt: 1 });

    client.markDisconnected('core killed');
    assert.equal(client.getSnapshot().pendingOps[0].status, 'unknown_after_disconnect');

    // Restarted core: new stream, new hello and snapshot. Nothing is re-sent or silently completed.
    client.beginConnecting();
    const out = [
      ...client.handleMessage(helloFor('1.0')),
      ...client.handleMessage({ msg_type: 'snapshot', stream_id: 's-b', seq: 1, model: makeModel(1) }),
    ];
    assert.deepEqual(out, []);
    const state = client.getSnapshot();
    assert.equal(state.state, 'connected');
    assert.equal(state.stale, false);
    assert.equal(state.pendingOps.length, 1);
    assert.equal(state.pendingOps[0].status, 'unknown_after_disconnect');

    // A late ack from the dead core's journal can only reconcile, never re-dispatch.
    client.applyAck({ msg_type: 'ack', cmd_id: 'cmd-1', operation_id: 'op-1', status: 'completed' });
    assert.equal(client.getSnapshot().pendingOps[0].status, 'reconciled_completed');
  });
});
