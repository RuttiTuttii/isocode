// markdown of the answers: `npm run test:events` (node strips the types)
import assert from "node:assert/strict";
import { test } from "node:test";
import { linkTarget, renderMarkdown } from "../src/lib/markdown.ts";

test("headings, lists, emphasis and tables become html", () => {
  const html = renderMarkdown("## План\n\n- **один**\n- *два*\n\n| a | b |\n|---|---|\n| 1 | 2 |\n");
  assert.match(html, /<h2>План<\/h2>/);
  assert.match(html, /<li><strong>один<\/strong><\/li>/);
  assert.match(html, /<em>два<\/em>/);
  assert.match(html, /<div class="md-table"><table>/);
  assert.match(html, /<td>1<\/td>/);
});

test("fenced code is highlighted and labelled, inline code stays inline", () => {
  const html = renderMarkdown("смотри `x = 1`\n\n```python\ndef f():\n    return 1\n```\n");
  assert.match(html, /<code>x = 1<\/code>/);
  assert.match(html, /<div class="md-code-head"><span>python<\/span>/);
  assert.match(html, /<span class="hljs-keyword">def<\/span>/);
  assert.match(html, /data-copy/);
});

test("an unknown language is escaped plain text, an unclosed fence while streaming is still code", () => {
  const unknown = renderMarkdown("```brainfuck\n<b>+</b>\n```");
  assert.match(unknown, /&lt;b&gt;\+&lt;\/b&gt;/);
  const open = renderMarkdown("готово:\n```bash\nnpm test");
  assert.match(open, /<pre><code class="hljs">npm <span class="hljs-built_in">test<\/span>|<pre><code class="hljs">npm test/);
});

test("raw html is escaped, never rendered", () => {
  const html = renderMarkdown('<script>alert(1)</script>\n\nтекст <img src=x onerror="alert(1)"> и <b>жирный</b>');
  assert.doesNotMatch(html, /<script|<img|<b>/i);
  assert.match(html, /&lt;script&gt;/);
});

test("dangerous links lose their href, images are never loaded", () => {
  const html = renderMarkdown("[a](javascript:alert(1)) [b](data:text/html,x) [c](//evil.example) ![pix](https://t.example/p.png)");
  assert.doesNotMatch(html, /javascript:|data:text|<img/i);
  assert.doesNotMatch(html, /href="\/\/evil/);
  assert.match(html, /картинка: pix/);
  assert.match(html, /data-ext="https:\/\/t.example\/p.png"/);
});

test("external links and file links are told apart", () => {
  const html = renderMarkdown("[доки](https://example.com/a?b=1&c=2) и [код](./src/main.py) и https://auto.example");
  assert.match(html, /data-ext="https:\/\/example.com\/a\?b=1&amp;c=2"/);
  assert.match(html, /class="md-file" data-file="src\/main.py"/);
  assert.match(html, /data-ext="https:\/\/auto.example"/);
  assert.deepEqual(linkTarget("docs/%D0%B0.md"), { kind: "file", path: "docs/а.md" });
  assert.deepEqual(linkTarget("#top"), { kind: "none" });
  assert.deepEqual(linkTarget("file:///etc/passwd"), { kind: "none" });
});

test("single newlines are line breaks, empty text is empty html", () => {
  assert.match(renderMarkdown("раз\nдва"), /раз<br>два/);
  assert.equal(renderMarkdown(""), "");
});
