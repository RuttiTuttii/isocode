// decides whether an Esc press stops the running turn. a palette, a popover or a dialog that took the key
// (defaultPrevented) or is open on the screen keeps it for itself
export interface EscapeInput {
  key: string;
  running: boolean;
  handled: boolean;
  modalOpen: boolean;
  composing: boolean;
}

export function escapeStopsTurn(input: EscapeInput): boolean {
  return input.key === "Escape" && input.running && !input.handled && !input.modalOpen && !input.composing;
}
