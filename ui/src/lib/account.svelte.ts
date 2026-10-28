// who is signed in on the IsoCode service, next to the guest (which Login.svelte keeps; the core holds both tokens).
// only the public facts live here: login, role, whether the password is temporary. no password, no token.
// a saved session survives a restart: `start` asks the core (`account whoami`) once when the app opens

import { accountLogout, accountWhoami } from "./accountApi";
import type { AccountOk, PlainResult } from "./account";

type Status = "unknown" | "in" | "out";

class AccountStore {
  status = $state<Status>("unknown");
  login = $state("");
  role = $state("");
  // the password was set by an admin: the app must not let the person in before it is changed
  mustChange = $state(false);
  // true when the last whoami could not reach the service (the saved session may still be fine)
  offline = $state(false);

  get isAdmin(): boolean {
    return this.status === "in" && this.role === "admin";
  }

  private started: Promise<void> | null = null;

  // the first look at the saved session; later calls return the same promise
  start(root: string): Promise<void> {
    this.started ??= this.refresh(root);
    return this.started;
  }

  async refresh(root: string): Promise<void> {
    const result = await accountWhoami(root);
    if (result.ok) {
      this.set(result);
      this.offline = false;
      return;
    }
    // no session or an expired one is "signed out"; an unreachable service says nothing about the session
    this.offline = result.reason === "unreachable";
    if (!this.offline) this.clear();
    else if (this.status === "unknown") this.status = "out";
  }

  set(ok: AccountOk): void {
    this.status = "in";
    this.login = ok.login;
    this.role = ok.role;
    this.mustChange = ok.mustChange;
  }

  // the password was changed: the session stays, the restriction goes
  changed(): void {
    this.mustChange = false;
  }

  clear(): void {
    this.status = "out";
    this.login = "";
    this.role = "";
    this.mustChange = false;
  }

  // the core deletes the local session in every case, so the screen forgets it whatever the service said
  async signOut(root: string): Promise<PlainResult> {
    const result = await accountLogout(root);
    this.clear();
    return result;
  }
}

export const account = new AccountStore();
