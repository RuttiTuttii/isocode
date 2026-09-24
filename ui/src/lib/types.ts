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
}

export interface InitOk {
  ok: true;
  config: string;
  db: string;
  tables: number;
}

export interface FailureEnvelope {
  ok: false;
  error: string;
  [extra: string]: unknown;
}

export type DoctorResult = DoctorOk | FailureEnvelope;
export type InitResult = InitOk | FailureEnvelope;

export function isFailure(payload: { ok: boolean }): payload is FailureEnvelope {
  // single narrow point so screens never hand-roll the check
  return payload.ok === false;
}
