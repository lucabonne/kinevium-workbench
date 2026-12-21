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
