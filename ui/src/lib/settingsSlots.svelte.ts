// the connection point of the «Проекты» section. the project registry (list of recent projects, default folder for new ones,
// "Забыть") is built separately: it calls registerProjectsSection(Component) once at startup and the settings screen mounts it
// in place of the empty state. nothing in the core is touched from here.
import type { Component } from "svelte";

export interface ProjectsSectionProps {
  // the section reports a failed save here (text of the core verbatim, null when fine): the contents list then marks it with a warning
  onerror?: (text: string | null) => void;
}

export const settingsSlots = $state<{ projects: Component<ProjectsSectionProps> | null }>({ projects: null });

export function registerProjectsSection(component: Component<ProjectsSectionProps> | null): void {
  settingsSlots.projects = component;
}
