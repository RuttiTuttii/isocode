"""Render docs/design/board.html: the design system on one page, straight from ui/src/styles/tokens.css.

    python scripts/design_board.py

Light and dark are drawn side by side with literal colours (the dark theme is scoped to :root, so it cannot be
shown next to light with the real stylesheet). Regenerate after touching tokens.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "ui/src/styles/tokens.css").read_text(encoding="utf-8")


def block(selector: str) -> dict[str, str]:
    match = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.DOTALL)
    assert match, selector
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", match.group(1)))


light = block(":root")
dark = {**light, **block(':root[data-theme="dark"]')}

GROUPS = [
    ("поверхности", ["bg", "surface", "surface-raised", "surface-sunken"]),
    ("линии и фокус", ["border", "border-strong", "focus"]),
    ("текст", ["text", "text-muted", "text-faint", "text-inverse"]),
    ("акцент, розовый", ["accent", "accent-strong", "accent-text", "accent-soft"]),
    ("статус", ["success", "warning", "danger", "info", "success-soft", "warning-soft", "danger-soft", "info-soft"]),
    ("метки агента", ["mark-accent", "mark-ok", "mark-warn", "mark-err", "mark-info"]),
    ("терминал", ["term-bg", "term-bar", "term-fg", "term-dim", "term-prompt", "term-ok", "term-err", "term-warn"]),
    ("diff", ["diff-add", "diff-add-bg", "diff-del", "diff-del-bg"]),
]


def ink(hex_color: str) -> str:
    # readable label colour on a swatch
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "#fff"
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return "#1d1a17" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#f4efe8"


def panel(name: str, tokens: dict[str, str]) -> str:
    out = [f'<section class="panel" style="background:{tokens["bg"]};color:{tokens["text"]}">']
    out.append(f'<h2 style="font-family:{html.escape(light["font-display"])}">{name}</h2>')
    for title, keys in GROUPS:
        out.append(f'<h3 style="color:{tokens["text-muted"]}">{title}</h3><div class="sw">')
        for key in keys:
            value = tokens[key]
            if not value.startswith("#"):
                continue
            border = tokens["border"]
            out.append(
                f'<div class="chip" style="background:{value};color:{ink(value)};border-color:{border}">'
                f"<b>{key}</b><span>{value}</span></div>"
            )
        out.append("</div>")
    out.append(
        f'<div class="spec" style="background:{tokens["surface-raised"]};border-color:{tokens["border"]};'
        f'box-shadow:{tokens["shadow-2"]}">'
        f'<p style="font:400 40px/1 {light["font-display"]};letter-spacing:-0.045em;margin:0">Настроим рабочее место</p>'
        f'<p style="color:{tokens["text-muted"]};margin:10px 0 14px;font:14px/1.55 {light["font-sans"]}">'
        "Display: Iowan Old Style / Palatino. Рабочий текст: системный sans.</p>"
        f'<button style="background:{tokens["text"]};color:{tokens["text-inverse"]};border:0;border-radius:6px;'
        f'height:36px;padding:0 20px;font:500 13px {light["font-sans"]}">Начать</button> '
        f'<span style="color:{tokens["accent-text"]};font:13px {light["font-sans"]}">акцент для ссылок</span></div>'
    )
    out.append("</section>")
    return "".join(out)


motion = [("--dur-instant", "80ms"), ("--dur-fast", "140ms"), ("--dur-base", "240ms"), ("--dur-slow", "420ms"), ("--dur-slower", "700ms"), ("--stagger", "45ms")]
page = f"""<!doctype html><html lang="ru"><meta charset="utf-8"><title>IsoCode design board</title>
<style>
body{{min-width:1240px;margin:0;background:#e9e3da;font:13px/1.5 {light["font-sans"]};color:#25211d}}
header{{padding:28px 36px 8px}}header h1{{margin:0;font:400 34px/1 {light["font-display"]};letter-spacing:-0.045em}}
header p{{margin:8px 0 0;color:#6b625a;max-width:820px}}
.themes{{display:grid;grid-template-columns:1fr 1fr;gap:0}}
.panel{{padding:28px 36px 36px}}
.panel h2{{margin:0 0 6px;font-weight:400;font-size:26px;letter-spacing:-0.03em}}
.panel h3{{margin:20px 0 8px;font:500 10px/1 sans-serif;letter-spacing:.08em;text-transform:uppercase}}
.sw{{display:flex;flex-wrap:wrap;gap:8px}}
.chip{{width:132px;height:62px;padding:8px 9px;border:1px solid;border-radius:10px;display:flex;flex-direction:column;justify-content:space-between;box-sizing:border-box}}
.chip b{{font:600 11px/1.1 sans-serif}}.chip span{{font:10px ui-monospace,monospace;opacity:.85}}
.spec{{margin-top:22px;padding:22px 24px;border:1px solid;border-radius:16px}}
.info{{padding:26px 36px 40px;display:grid;grid-template-columns:repeat(3,1fr);gap:30px;background:#faf7f2;border-top:1px solid #d9d0c6}}
.info h3{{margin:0 0 10px;font:500 10px/1 sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#6b625a}}
.info table{{border-collapse:collapse;width:100%}}.info td{{padding:3px 0;border-bottom:1px solid #ebe5dc;font:12px ui-monospace,monospace}}
.info td:last-child{{text-align:right;color:#6b625a}}.info ul{{margin:0;padding-left:16px}}.info li{{margin:3px 0}}
code{{font:11.5px ui-monospace,monospace;background:#ebe5dc;padding:1px 5px;border-radius:3px}}
</style>
<header><h1>IsoCode — дизайн-система в одном листе</h1>
<p>Бумажный, тёплый, спокойный. Один акцентный розовый (<code>#bd9291</code> светлая, <code>#c9a09e</code> тёмная), засечки для бренда и заголовков,
системный sans для работы, тёмная тема — тёплый уголь, а не сине-чёрный. Источник: <code>ui/src/styles/tokens.css</code>.</p></header>
<div class="themes">{panel("Светлая", light)}{panel("Тёмная", dark)}</div>
<div class="info">
<div><h3>Движение</h3><table>{"".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in motion)}
<tr><td>--ease-standard</td><td>cubic-bezier(.2,0,0,1)</td></tr><tr><td>--ease-out</td><td>cubic-bezier(.16,1,.3,1)</td></tr>
<tr><td>--ease-spring</td><td>linear() пружина</td></tr></table>
<p style="color:#6b625a">Классы: <code>m-fade</code> <code>m-rise</code> <code>m-scale</code> <code>m-pop</code> <code>m-slide-*</code> <code>m-draw</code> <code>m-caret</code> <code>m-press</code>.
Всё схлопывается при <code>prefers-reduced-motion</code> и <code>data-motion="off"</code>.</p></div>
<div><h3>Шрифты и размеры</h3><table>
<tr><td>--font-display</td><td>Iowan Old Style, Palatino, Georgia</td></tr><tr><td>--font-sans</td><td>system-ui stack</td></tr><tr><td>--font-mono</td><td>SF Mono, Menlo</td></tr>
<tr><td>--fs-display</td><td>3.25 – 6.5rem</td></tr><tr><td>--fs-3xl</td><td>2.25 – 3.5rem</td></tr><tr><td>--fs-xl</td><td>1.375rem</td></tr><tr><td>--fs-md</td><td>0.9375rem</td></tr><tr><td>--fs-2xs</td><td>0.6875rem</td></tr>
<tr><td>--tracking-display</td><td>-0.045em</td></tr></table>
<p style="color:#6b625a">Только системные шрифты: приложение работает офлайн. Каллиграфия: рисовать SVG-штрихами (<code>stroke-dasharray</code> + <code>m-draw</code>), не подключать веб-шрифты.</p></div>
<div><h3>С чем работать</h3><ul>
<li><code>ui/src/components/Onboarding.svelte</code>: логика уже работает, нужен дизайн</li>
<li><code>ui/src/lib/setup.ts</code>: шаги, пресеты провайдеров, сохранение</li>
<li><code>ui/src/components/ui/*</code>: AgentMark (слэш), MarkTile, Toggle, Odometer…</li>
<li><code>ui/src/styles/*</code>: tokens, motion, type, marks</li>
<li><code>ui/src/components/DesignSystem.svelte</code>: живой референс, <code>#/design</code> в dev</li>
<li>Оболочка: Tauri 2, сайдкар <code>binaries/harness</code></li></ul></div>
</div></html>"""
out = ROOT / "docs/design/board.html"
out.write_text(page, encoding="utf-8")
print(f"wrote {out} ({len(page) // 1024} KiB)")
