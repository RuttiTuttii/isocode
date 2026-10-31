<script lang="ts">
  // a stand-in composer card shaped like the real one, to show where the new pieces go: file chips above the
  // textarea, palettes above the card ("/" and "@" in the text open them), the mode switch in the left group
  import { untrack } from "svelte";
  import type { MentionItem, RunMode, SlashItem } from "../../../lib/uiTypes";
  import FileChips from "../../chat/composer/FileChips.svelte";
  import MentionPicker from "../../chat/composer/MentionPicker.svelte";
  import ModeSwitch from "../../chat/composer/ModeSwitch.svelte";
  import SlashPalette from "../../chat/composer/SlashPalette.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";

  let { st }: { st: F.DemoState } = $props();
  const s0 = untrack(() => st);

  let text = $state(s0 === "other" ? "/sk" : "");
  let mode = $state<RunMode>(s0 === "other" ? "direct" : "strict");
  let files = $state<string[]>(
    s0 === "empty" ? [] : s0 === "long" ? ["src/auth/session.py", F.LONG_PATH, "tests/", "docs/CONTEXT.md", "README.md"] : ["src/auth/session.py", "tests/test_auth.py"]
  );
  let card: HTMLDivElement | null = $state(null);
  let area: HTMLTextAreaElement | undefined = $state();
  let caret = $state(0);
  let dismissed = $state(false);

  // the token right before the caret decides which palette is open
  const token = $derived.by(() => {
    const m = /(^|\s)([/@])([^\s]*)$/.exec(text.slice(0, caret));
    return m ? { sign: m[2] as "/" | "@", query: m[3] ?? "", at: caret - (m[3]?.length ?? 0) - 1 } : null;
  });
  const slashOpen = $derived(!dismissed && token?.sign === "/");
  const atOpen = $derived(!dismissed && token?.sign === "@");

  let slash: SlashPalette | undefined = $state();
  let picker: MentionPicker | undefined = $state();

  function replaceToken(value: string) {
    if (!token) return;
    text = `${text.slice(0, token.at)}${value} ${text.slice(caret)}`;
    caret = token.at + value.length + 1;
    queueMicrotask(() => area?.setSelectionRange(caret, caret));
  }

  function keys(e: KeyboardEvent, log: (n: string, ...a: unknown[]) => void) {
    if (slash?.key(e) || picker?.key(e)) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      log("send", text);
    }
  }
</script>

<div class="list">
  <Frame title="Поле ввода" note="набери / или @; стрелки, Enter, Tab, Esc" kind="composer">
    {#snippet children(log)}
      <div class="wrapcard">
        <div bind:this={card} class="card">
          <FileChips paths={files} onremove={(p) => { log("onremove", p); files = files.filter((x) => x !== p); }} />
          <textarea
            bind:this={area}
            bind:value={text}
            rows="2"
            placeholder="Опишите задачу или задайте вопрос"
            aria-label="Сообщение"
            aria-controls={slashOpen ? "slash-palette" : atOpen ? "mention-picker" : undefined}
            aria-activedescendant={slashOpen ? slash?.activeId() : atOpen ? picker?.activeId() : undefined}
            oninput={(e) => { caret = e.currentTarget.selectionStart; dismissed = false; }}
            onclick={(e) => (caret = e.currentTarget.selectionStart)}
            onkeyup={(e) => { if (e.key.startsWith("Arrow") && !slashOpen && !atOpen) caret = e.currentTarget.selectionStart; }}
            onkeydown={(e) => keys(e, log)}
          ></textarea>
          <div class="bar">
            <span class="fake">isocode · <b>isocode-auto</b> <Icon name="chevron-down" size={12} /></span>
            <ModeSwitch {mode} onchange={(m) => { log("onchange", m); mode = m; }} />
            <span class="fake x-muted">рассуждение · средний</span>
            <span class="sp"></span>
            <span class="ring" aria-hidden="true"></span><span class="fake x-muted">13%</span>
            <span class="send" aria-hidden="true"><Icon name="send" size={14} /></span>
          </div>
        </div>
        <SlashPalette
          bind:this={slash}
          items={F.SLASH}
          query={token?.query ?? ""}
          open={slashOpen}
          anchor={card}
          onpick={(it) => { log("onpick", it.kind, it.name); replaceToken(it.kind === "skill" ? `/skill:${it.name}` : `/${it.name}`); }}
          onclose={() => (dismissed = true)}
        />
        <MentionPicker
          bind:this={picker}
          items={F.MENTIONS}
          query={token?.query ?? ""}
          open={atOpen}
          anchor={card}
          onpick={(it) => { log("onpick", it.path); replaceToken(`@${it.path}`); if (it.kind === "file" && !files.includes(it.path)) files = [...files, it.path]; }}
          onclose={() => (dismissed = true)}
        />
      </div>
    {/snippet}
  </Frame>
</div>

<style>
  .list { display: flex; flex-direction: column; gap: var(--space-6); max-width: 980px; }
  .wrapcard { max-width: 760px; margin: 0 auto; }
  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-3) var(--space-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-raised);
    box-shadow: var(--shadow-1);
  }
  textarea {
    border: 0;
    outline: none;
    resize: none;
    background: transparent;
    color: var(--text);
    font: 400 var(--fs-md) / var(--lh-body) var(--font-sans);
    padding: var(--space-1) var(--space-2);
  }
  textarea:focus-visible { box-shadow: none; }
  .bar { display: flex; align-items: center; gap: var(--space-3); }
  .fake { display: inline-flex; align-items: center; gap: 4px; height: 26px; padding: 0 10px; border: 1px solid var(--border); border-radius: var(--radius-pill); font-size: var(--fs-xs); color: var(--text-muted); }
  .fake b { color: var(--text); font-weight: 500; }
  .x-muted { border: 0; padding: 0; }
  .sp { flex: 1; }
  .ring { width: 18px; height: 18px; border: 2px solid var(--border); border-top-color: var(--mark-accent); border-radius: 50%; }
  .send { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: var(--mark-accent); color: var(--text-inverse); }
</style>
