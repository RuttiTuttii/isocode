// the errors of one page of the card: which row shows which message, and the lock that counts down.
// a message in a field fades after 3 s (AuthField does that); a lock or a form-wide message stays until it ends or the next try

import { errorView, nextErrorId, secondsLeft, type AccountFailure, type ErrorContext, type ErrorField, type FieldError } from "./account";

export class FormErrors {
  fields = $state<Partial<Record<ErrorField, FieldError>>>({});
  // the other fields of the form show a red border too (a wrong login or password is not told apart)
  all = $state(false);
  // seconds of the running lock or wait, 0 when there is none
  left = $state(0);

  private failure: AccountFailure | null = null;
  private context: ErrorContext = "login";
  private until = 0;
  private ticker: ReturnType<typeof setInterval> | undefined;
  private fade: ReturnType<typeof setTimeout> | undefined;

  // the answer of the service: the text, the row, and the countdown when there is one
  show(failure: AccountFailure, context: ErrorContext): void {
    this.clear();
    this.failure = failure;
    this.context = context;
    const view = errorView(failure, context);
    if (view.countdown) {
      this.until = Date.now() + (failure.retryAfter ?? 0) * 1000;
      this.left = secondsLeft(this.until, Date.now());
      this.ticker = setInterval(() => this.tick(), 1000);
    }
    this.all = view.all;
    if (view.all && !view.countdown) this.fade = setTimeout(() => (this.all = false), 3000);
    // the form-wide line has no 3 s fade: it is the only place that says what went wrong
    this.fields = { [view.field]: { id: nextErrorId(), text: view.text, sticky: view.countdown || view.field === "form" } };
  }

  // a rule broken before anything was sent. several rows can speak at once
  raise(field: ErrorField, text: string): void {
    this.fields = { ...this.fields, [field]: { id: nextErrorId(), text } };
  }

  private tick(): void {
    this.left = secondsLeft(this.until, Date.now());
    if (this.left <= 0 || !this.failure) {
      this.clear();
      return;
    }
    const view = errorView(this.failure, this.context, this.left);
    // the same id: the text counts down, the field does not shake again
    this.fields = { [view.field]: { id: this.fields[view.field]?.id ?? nextErrorId(), text: view.text, sticky: true } };
  }

  clear(): void {
    clearInterval(this.ticker);
    clearTimeout(this.fade);
    this.fields = {};
    this.all = false;
    this.left = 0;
  }
}
