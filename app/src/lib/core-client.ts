/* D70 client-side state machine for KINEVIUM app <-> core protocol v1.0. */

import { MODEL_SCHEMA_VERSION, PROTOCOL_VERSION } from './protocol.js';
import type {
  AckMessage,
  AppToCoreMessage,
  CoreToAppMessage,
  DeltaMessage,
  DeltaOp,
  ErrorMessage,
  HelloMessage,
  RequestSnapshotMessage,
  SnapshotMessage,
  SystemModel,
} from './protocol.js';

export type ConnectionState =
  | 'offline'
  | 'connecting'
  | 'connected'
  | 'disconnected'
  | 'resynchronising';

export type DeltaApplyResult =
  | 'applied'
  | 'ignored_old_stream'
  | 'ignored_duplicate'
  | 'ignored_stale'
  | 'resync_required';

export type PendingOpStatus =
  | 'pending'
  | 'acknowledged'
  | 'unknown_after_disconnect'
  | 'outcome_unknown'
  | 'reconciled_completed'
  | 'reconciled_aborted';

export interface PendingOperation {
  operationId: string;
  cmdId: string;
  kind: string;
  status: PendingOpStatus;
  reason: string | null;
  sentAt: number;
}

export interface UnsavedEdit {
  id: string;
  targetId: string;
  field: string;
  value: unknown;
  updatedAt: number;
}

export interface ModelSummary {
  workspaceId: string | null;
  trustState: string | null;
  targetLabel: string | null;
  targetKind: string | null;
  targetEnvironment: string | null;
  nodeCount: number;
  sourceCount: number;
  topicCount: number;
  issueCount: number;
  unresolvedAssocCount: number;
}

/**
 * Negotiated protocol compatibility (design §12, D46/D70).
 * - `full`: same major and minor protocol version.
 * - `read_only`: same major, different minor. Connected in the compatible read-only subset:
 *   hello, snapshot, delta, ack and error are consumed, and only `auth`, `ping`,
 *   `request_snapshot` and `select_scope` may be sent. Mutating commands are disabled
 *   client-side (`isCommandAllowed`) and refused core-side (`read_only_mode`).
 * A different major is refused (`handleHello` returns `ok: false`).
 */
export type CompatMode = 'full' | 'read_only';

/** Commands that mutate state; refused in `read_only` compat mode. Mirrors core MUTATING_COMMANDS. */
export const MUTATING_COMMANDS: ReadonlySet<string> = new Set(['request_ai_task']);

/** Core errors sent before dispatch: the named command was not executed. */
const REFUSED_BEFORE_DISPATCH: ReadonlySet<string> = new Set([
  'read_only_mode',
  'capability_unavailable',
]);

function isUnresolved(status: PendingOpStatus): boolean {
  return status === 'unknown_after_disconnect' || status === 'outcome_unknown';
}

export interface CoreClientSnapshot {
  state: ConnectionState;
  mode: string;
  compatMode: CompatMode;
  protocolVersion: string | null;
  schemaVersion: number | null;
  capabilities: string[];
  permissions: string[];
  streamId: string | null;
  lastSeq: number | null;
  stale: boolean;
  liveActionsEnabled: boolean;
  lastError: string | null;
  model: SystemModel | null;
  modelSummary: ModelSummary | null;
  unsavedEdits: UnsavedEdit[];
  pendingOps: PendingOperation[];
  /** Operations whose outcome is not confirmed; the user must check the target (never resent). */
  unresolvedOps: PendingOperation[];
}

export type SafeCoreStatus = Omit<
  CoreClientSnapshot,
  'unsavedEdits' | 'pendingOps' | 'unresolvedOps'
>;

export interface HandleDeltaOutcome {
  result: DeltaApplyResult;
  command?: RequestSnapshotMessage;
}

export interface HandleHelloOutcome {
  ok: boolean;
  reason?: string;
}

export interface HandleSnapshotOutcome {
  ok: boolean;
  reason?: string;
}

const MODEL_COLLECTIONS = new Set<DeltaOp['collection']>([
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

let commandCounter = 0;

export function createRequestSnapshot(cmdId?: string): RequestSnapshotMessage {
  commandCounter += 1;
  return {
    msg_type: 'request_snapshot',
    cmd_id: cmdId ?? `resync-${commandCounter}`,
    workspace_ids: [],
    revision_ids: [],
    target_ids: [],
    contexts: [],
  };
}

function majorVersion(version: string): string {
  const [major] = version.split('.');
  return major ?? '';
}

function minorVersion(version: string): string {
  const [, minor] = version.split('.');
  return minor ?? '';
}

/** Negotiate compat mode for a peer version; `null` means refuse (major mismatch or malformed). */
export function negotiateCompatMode(peerVersion: string): CompatMode | null {
  if (!/^\d+\.\d+(\.\d+)*$/.test(peerVersion)) {
    return null;
  }
  if (majorVersion(peerVersion) !== majorVersion(PROTOCOL_VERSION)) {
    return null;
  }
  return minorVersion(peerVersion) === minorVersion(PROTOCOL_VERSION) ? 'full' : 'read_only';
}

function deepClone<T>(value: T): T {
  return structuredClone(value);
}

export function summarizeModel(model: SystemModel | null): ModelSummary | null {
  if (model === null) {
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
    unresolvedAssocCount: associations.filter((assoc) => assoc.status === 'unresolved').length,
  };
}

/**
 * Pure D70 protocol state machine.
 *
 * Guarantees:
 * - A snapshot establishes a fresh `stream_id` with `seq === model.sequence`.
 * - Deltas apply atomically only when `stream_id` matches, `prev_seq === lastSeq`,
 *   and `seq === prev_seq + 1`.
 * - Duplicate deltas (`seq <= lastSeq`) and old-stream deltas are ignored cleanly.
 * - Gaps or invalid patches freeze the view (`stale = true`, live actions disabled),
 *   transition to `'resynchronising'`, and emit a `request_snapshot` command.
 * - Unsaved local edits stay separate across disconnect and resynchronisation.
 * - Interrupted pending operations are reconciled by `operation_id` and NEVER retried.
 */
export class CoreClient {
  private state: ConnectionState = 'offline';
  private mode = 'offline';
  private compatMode: CompatMode = 'full';
  private protocolVersion: string | null = null;
  private schemaVersion: number | null = null;
  private capabilities: string[] = [];
  private permissions: string[] = [];
  private streamId: string | null = null;
  private lastSeq: number | null = null;
  private stale = false;
  private liveActionsEnabled = false;
  private lastError: string | null = null;
  private model: SystemModel | null = null;
  private readonly oldStreams = new Set<string>();
  private readonly unsavedEdits = new Map<string, UnsavedEdit>();
  private readonly pendingOps = new Map<string, PendingOperation>();

  beginConnecting(): void {
    this.state = 'connecting';
    this.lastError = null;
    this.liveActionsEnabled = false;
    if (this.model !== null) {
      this.stale = true;
    }
    this.markPendingOpsInterrupted();
  }

  markOffline(reason: string | null = null): void {
    this.state = 'offline';
    this.mode = 'offline';
    this.liveActionsEnabled = false;
    this.lastError = reason;
    if (this.model !== null) {
      this.stale = true;
    }
    this.markPendingOpsInterrupted();
  }

  markDisconnected(reason = 'disconnected'): void {
    this.state = 'disconnected';
    this.stale = true;
    this.liveActionsEnabled = false;
    this.lastError = reason;
    this.markPendingOpsInterrupted();
  }

  setUnsavedEdit(edit: UnsavedEdit): void {
    this.unsavedEdits.set(edit.id, deepClone(edit));
  }

  clearUnsavedEdit(id: string): void {
    this.unsavedEdits.delete(id);
  }

  registerPendingOp(op: {
    operationId: string;
    cmdId: string;
    kind: string;
    sentAt: number;
  }): void {
    this.pendingOps.set(op.operationId, {
      operationId: op.operationId,
      cmdId: op.cmdId,
      kind: op.kind,
      status: 'pending',
      reason: null,
      sentAt: op.sentAt,
    });
  }

  reconcileOperation(
    operationId: string,
    outcome: 'completed' | 'aborted',
    reason: string | null = null,
  ): boolean {
    const existing = this.pendingOps.get(operationId);
    if (!existing) {
      return false;
    }
    existing.status = outcome === 'completed' ? 'reconciled_completed' : 'reconciled_aborted';
    existing.reason = reason;
    return true;
  }

  handleHello(msg: HelloMessage): HandleHelloOutcome {
    const peerVersion = msg.protocol_version ?? '';
    const peerSchema = msg.schema_version;
    const negotiated = negotiateCompatMode(peerVersion);
    if (negotiated === null) {
      const reason = `incompatible protocol_version ${peerVersion || '(missing)'}; expected ${PROTOCOL_VERSION} major`;
      this.markDisconnected(reason);
      return { ok: false, reason };
    }
    if (peerSchema !== MODEL_SCHEMA_VERSION) {
      const reason = `incompatible schema_version ${String(peerSchema)}; expected ${MODEL_SCHEMA_VERSION}`;
      this.markDisconnected(reason);
      return { ok: false, reason };
    }
    this.protocolVersion = peerVersion;
    this.schemaVersion = peerSchema;
    this.mode = msg.mode ?? 'offline';
    // Either side can force the read-only subset; never upgrade beyond what the core granted.
    this.compatMode = negotiated === 'read_only' || msg.compat_mode === 'read_only' ? 'read_only' : 'full';
    this.capabilities = [...(msg.supported_capabilities ?? [])];
    this.permissions = (msg.permissions ?? []).filter(
      (perm) => this.compatMode === 'full' || perm !== 'mutate',
    );
    this.liveActionsEnabled = false;
    this.lastError = null;
    return { ok: true };
  }

  applySnapshot(msg: SnapshotMessage): HandleSnapshotOutcome {
    if (!msg.stream_id) {
      return this.rejectSnapshot('snapshot stream_id must be non-empty');
    }
    if (msg.stream_id === this.streamId || this.oldStreams.has(msg.stream_id)) {
      return this.rejectSnapshot(`snapshot stream_id ${msg.stream_id} must be fresh (D70)`);
    }
    const modelSeq = msg.model.sequence ?? 0;
    if (msg.seq !== modelSeq) {
      return this.rejectSnapshot(
        `snapshot seq ${msg.seq} does not match model.sequence ${modelSeq}`,
      );
    }

    if (this.streamId !== null) {
      this.oldStreams.add(this.streamId);
    }
    this.streamId = msg.stream_id;
    this.lastSeq = msg.seq;
    this.model = deepClone(msg.model);
    this.stale = false;
    this.lastError = null;
    this.state = 'connected';
    this.liveActionsEnabled = this.computeLiveActionsEnabled();
    return { ok: true };
  }

  applyDelta(msg: DeltaMessage): HandleDeltaOutcome {
    if (this.streamId === null || this.lastSeq === null || this.model === null) {
      return this.freezeAndResync('no snapshot received before delta');
    }
    if (msg.stream_id !== this.streamId) {
      return { result: 'ignored_old_stream' };
    }
    if (this.stale) {
      return { result: 'ignored_stale' };
    }
    if (msg.seq <= this.lastSeq) {
      return { result: 'ignored_duplicate' };
    }
    if (msg.prev_seq !== this.lastSeq || msg.seq !== msg.prev_seq + 1) {
      return this.freezeAndResync(
        `sequence gap: expected prev_seq=${this.lastSeq}, seq=${this.lastSeq + 1}, got prev_seq=${msg.prev_seq}, seq=${msg.seq}`,
      );
    }

    const candidate = deepClone(this.model);
    const ops = msg.ops ?? [];
    for (let idx = 0; idx < ops.length; idx += 1) {
      const op = ops[idx];
      if (!MODEL_COLLECTIONS.has(op.collection)) {
        return this.freezeAndResync(`op[${idx}]: unknown collection ${String(op.collection)}`);
      }
      const existingMap = (candidate[op.collection] ?? {}) as Record<string, unknown>;
      if (op.op === 'set') {
        if (op.value === null || op.value === undefined || typeof op.value !== 'object' || Array.isArray(op.value)) {
          return this.freezeAndResync(`op[${idx}]: set requires non-null object value`);
        }
        const entityId = (op.value as Record<string, unknown>).id;
        if (entityId !== op.key) {
          return this.freezeAndResync(
            `op[${idx}]: entity id ${String(entityId)} does not match op key ${op.key}`,
          );
        }
        existingMap[op.key] = deepClone(op.value);
        (candidate as unknown as Record<string, Record<string, unknown>>)[op.collection] = existingMap;
      } else if (op.op === 'remove') {
        if (op.value !== null && op.value !== undefined) {
          return this.freezeAndResync(`op[${idx}]: remove must not carry a value`);
        }
        delete existingMap[op.key];
        (candidate as unknown as Record<string, Record<string, unknown>>)[op.collection] = existingMap;
      } else {
        return this.freezeAndResync(`op[${idx}]: unknown delta op ${String(op.op)}`);
      }
    }

    candidate.sequence = msg.seq;
    candidate.t = msg.t;
    this.model = candidate;
    this.lastSeq = msg.seq;
    this.lastError = null;
    return { result: 'applied' };
  }

  applyAck(msg: AckMessage): void {
    const op = this.findOp(msg.operation_id ?? null, msg.cmd_id);
    if (!op) {
      return;
    }
    if (msg.status === 'completed' || msg.status === 'ok') {
      op.status = isUnresolved(op.status) ? 'reconciled_completed' : 'acknowledged';
    } else if (msg.status === 'aborted' || msg.status === 'error' || msg.status === 'rejected') {
      op.status = 'reconciled_aborted';
    } else if (op.status === 'pending') {
      op.status = 'acknowledged';
    } else {
      // A status that is not final cannot settle an unconfirmed outcome.
      return;
    }
    op.reason = msg.reason ?? null;
  }

  handleError(msg: ErrorMessage): void {
    this.lastError = `${msg.code}: ${msg.message}`;
    if (msg.code === 'auth_failed' || msg.code === 'auth_timeout') {
      this.markDisconnected(this.lastError);
      return;
    }
    this.applyOperationError(msg);
  }

  /**
   * Record what an error proves about the operation it names (D70, KL-10). An unconfirmed
   * outcome stays unresolved until the core's journal or a human settles it; nothing is resent.
   */
  private applyOperationError(msg: ErrorMessage): void {
    const op = this.findOp(null, msg.cmd_id ?? null);
    if (!op || (op.status !== 'pending' && !isUnresolved(op.status))) {
      return;
    }
    if (msg.code === 'operation_outcome_unknown' || msg.code === 'operation_id_conflict') {
      op.status = 'outcome_unknown';
      op.reason = msg.message;
    } else if (op.status === 'pending' && REFUSED_BEFORE_DISPATCH.has(msg.code)) {
      // Refusing a later request says nothing about an earlier, unconfirmed dispatch.
      op.status = 'reconciled_aborted';
      op.reason = msg.message;
    }
  }

  private findOp(operationId: string | null, cmdId: string | null): PendingOperation | undefined {
    const byId = operationId !== null ? this.pendingOps.get(operationId) : undefined;
    if (byId || cmdId === null) {
      return byId;
    }
    return Array.from(this.pendingOps.values()).find((op) => op.cmdId === cmdId);
  }

  handleMessage(msg: CoreToAppMessage): AppToCoreMessage[] {
    switch (msg.msg_type) {
      case 'hello':
        this.handleHello(msg);
        return [];
      case 'snapshot':
        this.applySnapshot(msg);
        return [];
      case 'delta': {
        const outcome = this.applyDelta(msg);
        return outcome.command ? [outcome.command] : [];
      }
      case 'ack':
        this.applyAck(msg);
        return [];
      case 'error':
        this.handleError(msg);
        return [];
    }
  }

  hydrateFromStatus(status: SafeCoreStatus): void {
    this.state = status.state;
    this.mode = status.mode;
    this.compatMode = status.compatMode ?? 'full';
    this.protocolVersion = status.protocolVersion;
    this.schemaVersion = status.schemaVersion;
    this.capabilities = [...status.capabilities];
    this.permissions = [...status.permissions];
    this.streamId = status.streamId;
    this.lastSeq = status.lastSeq;
    this.stale = status.stale;
    this.liveActionsEnabled = status.liveActionsEnabled;
    this.lastError = status.lastError;
    this.model = status.model ? deepClone(status.model) : null;
    // `connecting` starts a new session, so earlier commands lost their reply.
    if (['connecting', 'disconnected', 'offline'].includes(status.state)) {
      this.markPendingOpsInterrupted();
    }
  }

  getSnapshot(): CoreClientSnapshot {
    return {
      state: this.state,
      mode: this.mode,
      compatMode: this.compatMode,
      protocolVersion: this.protocolVersion,
      schemaVersion: this.schemaVersion,
      capabilities: [...this.capabilities],
      permissions: [...this.permissions],
      streamId: this.streamId,
      lastSeq: this.lastSeq,
      stale: this.stale,
      liveActionsEnabled: this.liveActionsEnabled,
      lastError: this.lastError,
      model: this.model ? deepClone(this.model) : null,
      modelSummary: summarizeModel(this.model),
      unsavedEdits: Array.from(this.unsavedEdits.values()).map((edit) => deepClone(edit)),
      pendingOps: Array.from(this.pendingOps.values()).map((op) => ({ ...op })),
      unresolvedOps: Array.from(this.pendingOps.values())
        .filter((op) => isUnresolved(op.status))
        .map((op) => ({ ...op })),
    };
  }

  /** Whether a command may be sent in the negotiated mode (mutating commands need `full`). */
  isCommandAllowed(msgType: AppToCoreMessage['msg_type']): boolean {
    return this.compatMode === 'full' || !MUTATING_COMMANDS.has(msgType);
  }

  private computeLiveActionsEnabled(): boolean {
    return (
      this.state === 'connected' &&
      this.compatMode === 'full' &&
      !this.stale &&
      this.mode !== 'offline' &&
      this.permissions.includes('mutate')
    );
  }

  private markPendingOpsInterrupted(): void {
    for (const op of this.pendingOps.values()) {
      if (op.status === 'pending') {
        op.status = 'unknown_after_disconnect';
      }
    }
  }

  private rejectSnapshot(reason: string): HandleSnapshotOutcome {
    this.lastError = reason;
    this.liveActionsEnabled = false;
    if (this.model !== null) {
      this.stale = true;
    }
    this.state = 'resynchronising';
    return { ok: false, reason };
  }

  private freezeAndResync(reason: string): HandleDeltaOutcome {
    this.stale = true;
    this.liveActionsEnabled = false;
    this.state = 'resynchronising';
    this.lastError = reason;
    return {
      result: 'resync_required',
      command: createRequestSnapshot(),
    };
  }
}
