// the model state of the session: the lists the picker and the providers screen draw, and the choice per project.
// the lists are fetched once per session and kept (the refresh button asks again); the choice lives in localStorage under the
// project root. keys never pass through here: this store only ever sees names, models and the core's answers.

import { modelsList, providerList } from "./modelsApi";
import {
  loadSelection, providerState, resolveSelection, runSelection, saveSelection,
  type ModelEntry, type ProviderModels, type ProviderRow, type ProviderState, type Selection,
} from "./models";
import type { Store } from "./settings";

function storage(): Store | null {
  try {
    return localStorage;
  } catch {
    // reading it can throw in some webviews: the choice then just does not outlive the window
    return null;
  }
}

type Phase = "idle" | "loading" | "ready" | "error";

class ModelStore {
  root = "";
  // models list (what the picker draws)
  status = $state<Phase>("idle");
  error = $state("");
  providers = $state<ProviderModels[]>([]);
  // provider list (the saved config: what the providers screen draws, and whether anything is active)
  rowsStatus = $state<Phase>("idle");
  rowsError = $state("");
  rows = $state<ProviderRow[]>([]);
  selection = $state<Selection | null>(null);
  // set when the saved choice no longer exists and another was taken
  notice = $state("");
  // providers whose list is being asked for again
  retrying = $state<string[]>([]);

  private saved: Selection | null = null;
  private ticket = 0;
  private rowsTicket = 0;
  private loading: Promise<void> | null = null;
  private rowsLoading: Promise<void> | null = null;

  // the folder whose config the lists come from. a different folder starts from scratch
  use(root: string): void {
    if (root === this.root) return;
    this.ticket++;
    this.rowsTicket++;
    this.root = root;
    this.status = "idle";
    this.rowsStatus = "idle";
    this.providers = [];
    this.rows = [];
    this.error = "";
    this.rowsError = "";
    this.notice = "";
    this.retrying = [];
    this.loading = null;
    this.rowsLoading = null;
    this.saved = loadSelection(storage(), root);
    this.selection = this.saved;
  }

  // null until the saved config has been read: not knowing is not the same as having no provider
  get hasActive(): boolean | null {
    return this.rowsStatus === "ready" ? this.rows.some((r) => r.active) : null;
  }

  get loadingList(): boolean {
    return this.status === "loading";
  }

  // the choice as the chip shows it: the saved or resolved one, else the primary provider's default from the saved config,
  // so the chip is not empty while the network lists are still on their way
  get effective(): Selection | null {
    return this.selection ?? (this.rowsStatus === "ready" ? runSelection(null, this.rows) : null);
  }

  // the entry of the chosen model, when the lists know it
  get current(): { provider: ProviderModels; model: ModelEntry | null } | null {
    const sel = this.effective;
    const provider = sel && this.providers.find((p) => p.name === sel.provider);
    return provider && sel ? { provider, model: provider.models.find((m) => m.id === sel.model) ?? null } : null;
  }

  get currentWindow(): number | null {
    return this.current?.model?.window ?? null;
  }

  get currentMultiplier(): number | null {
    return this.current?.model?.costMultiplier ?? null;
  }

  // how much to trust the chosen model's provider: shown as a dot on the chip when it is not "live"
  get currentState(): ProviderState | null {
    const c = this.current;
    return c ? providerState(c.provider) : null;
  }

  // once per session: a second call returns the same answer
  ensure(): Promise<void> {
    if (this.status === "idle") return this.refresh();
    return this.loading ?? Promise.resolve();
  }

  refresh(): Promise<void> {
    const mine = ++this.ticket;
    // no project folder, no config to ask: an empty answer, and "has an active provider" stays unknown
    if (!this.root) {
      this.status = "ready";
      this.rowsStatus = "error";
      this.rowsError = "Проект не открыт";
      return (this.loading = Promise.resolve());
    }
    this.status = "loading";
    this.error = "";
    const rows = this.loadRows();
    this.loading = (async () => {
      const result = await modelsList(this.root);
      // the saved config is quick: whoever awaits the refresh finds both the lists and the rows in place
      await rows;
      if (mine !== this.ticket) return;
      if (!result.ok) {
        this.status = "error";
        this.error = result.error;
        return;
      }
      this.providers = result.providers;
      this.status = "ready";
      this.reconcile();
    })();
    return this.loading;
  }

  // a refresh that resolves as soon as the saved config is read, without waiting for the network lists
  reload(): Promise<void> {
    void this.refresh();
    return this.rowsLoading ?? Promise.resolve();
  }

  // the saved config alone, quick and local: enough to know what is active and to start a run
  loadRows(): Promise<void> {
    const mine = ++this.rowsTicket;
    this.rowsStatus = "loading";
    this.rowsLoading = (async () => {
      const result = await providerList(this.root);
      if (mine !== this.rowsTicket) return;
      if (!result.ok) {
        this.rowsStatus = "error";
        this.rowsError = result.error;
        return;
      }
      this.rows = result.providers;
      this.rowsStatus = "ready";
      this.rowsError = "";
    })();
    return this.rowsLoading;
  }

  // one provider's list again, the others stay as they are
  async retry(name: string): Promise<void> {
    if (this.retrying.includes(name)) return;
    this.retrying = [...this.retrying, name];
    const mine = this.ticket;
    const result = await modelsList(this.root, name);
    this.retrying = this.retrying.filter((n) => n !== name);
    if (mine !== this.ticket) return;
    const at = this.providers.findIndex((p) => p.name === name);
    const fresh: ProviderModels | undefined = result.ok
      ? result.providers[0]
      : at >= 0 ? { ...this.providers[at]!, source: "none", reachable: false, reason: result.reason, error: result.error, models: [] } : undefined;
    if (!fresh) return;
    if (at >= 0) this.providers[at] = fresh;
    else this.providers.push(fresh);
    this.reconcile();
  }

  select(provider: string, model: string): void {
    this.saved = this.selection = { provider, model };
    this.notice = "";
    saveSelection(storage(), this.root, this.saved);
  }

  dismissNotice(): void {
    this.notice = "";
  }

  // the saved choice against the lists that arrived: kept, or replaced by the default with a notice. a plain default
  // is not saved, so a later change of the primary provider still moves it
  private reconcile(): void {
    const r = resolveSelection(this.saved, this.providers);
    this.selection = r.selection;
    if (!r.notice) return;
    this.notice = r.notice;
    this.saved = r.selection;
    if (r.selection) saveSelection(storage(), this.root, r.selection);
  }

  // what a run starts with. waits for the saved config only, never for the (slow) network lists;
  // activeCount null means the config could not be read, which is not a reason to go offline
  async runChoice(): Promise<{ activeCount: number | null; provider: string; model: string }> {
    void this.ensure();
    await this.rowsLoading;
    if (this.rowsStatus !== "ready") return { activeCount: null, provider: "", model: "" };
    const pick = runSelection(this.selection, this.rows);
    return { activeCount: this.rows.filter((r) => r.active).length, provider: pick?.provider ?? "", model: pick?.model ?? "" };
  }
}

export const modelStore = new ModelStore();
