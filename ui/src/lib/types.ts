// shared shapes mirroring docs/API_CONTRACT.md (contract v1)
// keep these additive only, renames need a contract version bump

export interface ProviderStatus {
  name: string;
  alive: boolean;
}

export interface DoctorOk {
  ok: true;
  config: string;
  db: string;
  providers: ProviderStatus[];
  runtime: string | null;
  // which isolation runs commands: a container runtime, or the built-in WebAssembly sandbox (python only)
  sandbox?: { active: string | null; docker: string | null; wasi: boolean };
}

export interface InitOk {
  ok: true;
  config: string;
  db: string;
  tables: number;
}

export interface ExecutionEvent {
  id: string;
  task_id: string;
  node_id: string | null;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface EventsOk {
  ok: true;
  events: ExecutionEvent[];
}

export interface TaskSummary {
  id: string;
  title: string;
  status: string;
  branch_name: string;
  worktree_path: string | null;
  created_at: string | null;
  completed_at: string | null;
  reviewer_verdict: string | null;
  merged_at: string | null;
}

export interface TaskOk {
  ok: true;
  task: TaskSummary;
}

export interface FailureEnvelope {
  ok: false;
  error: string;
  [extra: string]: unknown;
}

export type DoctorResult = DoctorOk | FailureEnvelope;
export type InitResult = InitOk | FailureEnvelope;
export type EventsResult = EventsOk | FailureEnvelope;
export type TaskResult = TaskOk | FailureEnvelope;

export function isFailure(payload: { ok: boolean }): payload is FailureEnvelope {
  // single narrow point so screens never hand-roll the check
  return payload.ok === false;
}
