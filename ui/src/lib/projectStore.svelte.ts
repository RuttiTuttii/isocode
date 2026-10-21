// the one place that knows which project is open. everything that talks to the core about a project (the chat run,
// merge, search keys) takes its root from `projects.root`; nothing else remembers a folder.
// the core keeps the list (`harness project`), this window remembers which one was open last in localStorage
// (the core's own "last opened" order is the fallback), and the workspace is remounted when the open project changes.

import { inTauri } from "./env";
import { pickInitial, type Project, type ProjectFailure } from "./projects";
import { runProjectForget, runProjectList, runProjectOpen, runProjectProbe, runProjectRelocate } from "./projectsApi";
import { previewFinished } from "./preview";
import { loadSetup } from "./setup";

const LAST_KEY = "isocode.project";
const MIGRATED_KEY = "isocode.projects.migrated";

function read(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    // blocked storage: the core's last opened project decides
    return "";
  }
}

function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // the choice just does not outlive the window
  }
}

class ProjectStore {
  list = $state<Project[]>([]);
  currentId = $state("");
  status = $state<"loading" | "ready" | "error">("loading");
  error = $state("");
  warning = $state("");
  gitFound = $state(true);
  home = $state("");
  projectsDir = $state("");
  // the core's own folder: first-run model and guest token live there, no project involved
  userRoot = $state("");
  ready: Promise<void>;

  constructor() {
    this.ready = this.load();
  }

  get current(): Project | undefined {
    return this.list.find((p) => p.id === this.currentId);
  }

  // the folder every core call of the workspace works in; empty when there is no usable project
  get root(): string {
    const p = this.current;
    return p && p.available ? p.path : "";
  }

  async load(): Promise<void> {
    this.status = "loading";
    const result = await runProjectList();
    if (!result.ok) {
      this.status = "error";
      this.error = result.error;
      return;
    }
    this.gitFound = result.gitFound;
    this.home = result.home;
    this.projectsDir = result.projectsDir;
    this.userRoot = result.userRoot;
    this.warning = result.warning;
    this.list = result.projects;
    if (result.projects.length === 0) await this.adoptLegacy();
    // a browser preview of a state (#/?projects=...) shows that state, not what an earlier visit remembered
    this.currentId = pickInitial(this.list, previewFinished() ? "" : read(LAST_KEY), result.lastId);
    if (this.currentId) write(LAST_KEY, this.currentId);
    this.status = "ready";
    this.error = "";
  }

  // before projects existed the wizard asked for one folder; a person who finished that setup keeps that folder as a project
  private async adoptLegacy(): Promise<void> {
    if (!inTauri() || read(MIGRATED_KEY)) return;
    write(MIGRATED_KEY, "1");
    const saved = loadSetup();
    if (!saved.done || !saved.root || saved.root === ".") return;
    const probe = await runProjectProbe(saved.root);
    // only a folder that already is a repository: opening must never turn a random folder into one by itself
    if (!probe.ok || probe.state !== "repo") return;
    const opened = await runProjectOpen({ path: saved.root });
    if (opened.ok) this.list = [opened.project];
  }

  private put(project: Project): void {
    const at = this.list.findIndex((p) => p.id === project.id);
    if (at >= 0) this.list[at] = project;
    else this.list.unshift(project);
  }

  private remember(id: string): void {
    this.currentId = id;
    write(LAST_KEY, id);
  }

  // switching: the core notes the time, a folder that vanished turns the project into the "not found" state
  async select(id: string): Promise<void> {
    const project = this.list.find((p) => p.id === id);
    if (!project) return;
    this.remember(id);
    const result = await runProjectOpen({ id });
    if (result.ok) this.put(result.project);
    else if (result.code === "missing") project.available = false;
  }

  // a project the core has just created or opened becomes the open one
  adopt(project: Project): void {
    this.put(project);
    this.remember(project.id);
  }

  async forget(id: string): Promise<Project | null> {
    const project = this.list.find((p) => p.id === id);
    if (!project) return null;
    const result = await runProjectForget(id);
    if (!result.ok) return null;
    this.list = this.list.filter((p) => p.id !== id);
    if (this.currentId === id) {
      const next = this.list.find((p) => p.available) ?? this.list[0];
      if (next) await this.select(next.id);
      else {
        this.currentId = "";
        write(LAST_KEY, "");
      }
    }
    return project;
  }

  // undo of forget: the folder is still there, so it is simply opened again under its old name
  async restore(project: Project): Promise<boolean> {
    const result = await runProjectOpen({ path: project.path, name: project.name });
    if (!result.ok) return false;
    this.adopt(result.project);
    return true;
  }

  async relocate(id: string, path: string): Promise<ProjectFailure | null> {
    const result = await runProjectRelocate(id, path);
    if (!result.ok) return result;
    this.list = this.list.filter((p) => p.id !== id);
    this.adopt(result.project);
    return null;
  }
}

export const projects = new ProjectStore();

// what is on screen around the projects: the switcher, the dialog, the toast. one place so the keys,
// the empty state and the sidebar open the same dialog
class ProjectUi {
  dialog = $state(false);
  // the button that opened the dialog gets the focus back
  returnTo: HTMLElement | null = null;
  switcher = $state(false);
  toast = $state<{ id: number; text: string; undo?: () => void } | null>(null);
  private timer: ReturnType<typeof setTimeout> | undefined;
  private seq = 0;

  // "folder": the dialog opens with the folder field in front, for "Открыть папку…"
  dialogMode = $state<"new" | "folder">("new");

  openDialog(trigger?: Element | null, mode: "new" | "folder" = "new"): void {
    this.returnTo = trigger instanceof HTMLElement ? trigger : document.activeElement instanceof HTMLElement ? document.activeElement : null;
    this.switcher = false;
    this.dialogMode = mode;
    this.dialog = true;
  }

  closeDialog(): void {
    this.dialog = false;
  }

  showToast(text: string, undo?: () => void): void {
    clearTimeout(this.timer);
    this.toast = { id: ++this.seq, text, undo };
    this.timer = setTimeout(() => (this.toast = null), 6000);
  }

  hideToast(): void {
    clearTimeout(this.timer);
    this.toast = null;
  }
}

export const projectUi = new ProjectUi();
