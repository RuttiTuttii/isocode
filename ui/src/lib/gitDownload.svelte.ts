// the portable git download as one shared state: the "new project" dialog starts it, anything else that wants the same
// button reads the same progress. the download itself is `runGitInstall` (core: `harness git install`)

import { runGitInstall } from "./api";
import type { GitProgress } from "./gitfix";
import { projects } from "./projectStore.svelte";
import { noteToolInstalled } from "./projectsApi";

class GitDownload {
  phase = $state<"idle" | "running" | "failed" | "done">("idle");
  progress = $state<GitProgress | null>(null);
  error = $state("");
  version = $state("");

  async start(): Promise<void> {
    if (this.phase === "running") return;
    this.phase = "running";
    this.error = "";
    this.progress = null;
    const result = await runGitInstall((p) => (this.progress = p));
    if (!result.ok) {
      this.error = result.error;
      this.phase = "failed";
      return;
    }
    this.version = result.version || result.path;
    await noteToolInstalled();
    projects.gitFound = true;
    this.phase = "done";
  }
}

export const gitDownload = new GitDownload();
