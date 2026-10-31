/* isocode admin page: plain DOM, no framework, no build step.
   security rules of this file: text from the server reaches the DOM only through textContent and text nodes,
   no html parsing sinks are used at all, requests go to the same origin and only to /v1/auth/* and /v1/admin/* */
(function () {
  'use strict';

  /* ==================== boot: theme and motion before the first paint ==================== */

  const params = new URLSearchParams(location.search);
  const MOCK = params.get('mock') === '1';
  const THEME_KEY = 'isocode.admin.theme';
  const SESSION_KEY = 'isocode.admin.session';
  const THEMES = ['light', 'dark', 'system'];
  const html = document.documentElement;

  function storedTheme() {
    try {
      const v = localStorage.getItem(THEME_KEY);
      return THEMES.includes(v) ? v : 'system';
    } catch (_) {
      return 'system';
    }
  }
  // ?theme= wins for this visit only, the stored choice changes only through the switch in the top bar
  const urlTheme = THEMES.includes(params.get('theme')) ? params.get('theme') : null;
  html.dataset.theme = urlTheme || storedTheme();
  const urlMotion = params.get('motion');
  if (['off', 'reduced', 'full'].includes(urlMotion)) html.dataset.motion = urlMotion;

  /* ==================== small helpers ==================== */

  // element factory. strings become text nodes, so server data can never turn into markup
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) setProps(el, props);
    add(el, kids);
    return el;
  }
  function setProps(el, props) {
    for (const k of Object.keys(props)) {
      const v = props[k];
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = String(v);
      else if (k === 'value') el.value = v;
      else if (k === 'on') for (const ev of Object.keys(v)) el.addEventListener(ev, v[ev]);
      else if (k === 'vars') for (const n of Object.keys(v)) el.style.setProperty(n, String(v[n]));
      else el.setAttribute(k, v === true ? '' : String(v));
    }
  }
  function add(el, kids) {
    for (const kid of kids) {
      if (kid == null || kid === false) continue;
      if (Array.isArray(kid)) add(el, kid);
      else if (kid instanceof Node) el.appendChild(kid);
      else el.appendChild(document.createTextNode(String(kid)));
    }
    return el;
  }
  function clear(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
    return el;
  }
  const $ = (sel, scope) => (scope || document).querySelector(sel);
  const sleep = (t) => new Promise((r) => setTimeout(r, t));
  const nextFrame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

  // motion tokens read at call time, so "?motion=off" and the system setting apply to JS animations too
  function cssVar(name) {
    return getComputedStyle(html).getPropertyValue(name).trim();
  }
  function ms(name) {
    const v = cssVar(name);
    if (v.endsWith('ms')) return parseFloat(v);
    if (v.endsWith('s')) return parseFloat(v) * 1000;
    return 0;
  }

  // waits for the element's own animation to end, with a timeout in case it never runs
  function animateOut(el, cls, durName) {
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        el.removeEventListener('animationend', onEnd);
        resolve();
      };
      const onEnd = (e) => { if (e.target === el) finish(); };
      el.addEventListener('animationend', onEnd);
      setTimeout(finish, ms(durName) + 80);
      el.classList.add(cls);
    });
  }

  // restart a one-shot class animation (shake, flash)
  function replay(el, cls) {
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
    el.addEventListener('animationend', function off(e) {
      if (e.target !== el) return;
      el.classList.remove(cls);
      el.removeEventListener('animationend', off);
    });
  }

  // FLIP: rows keep their place on screen while the list reorders, then glide to the new spot
  function flip(getItems, mutate) {
    const before = new Map();
    for (const el of getItems()) before.set(el, el.getBoundingClientRect().top);
    mutate();
    const d = ms('--dur-slow');
    if (d < 20) return;
    const easing = cssVar('--ease-out') || 'ease-out';
    for (const el of getItems()) {
      const top = before.get(el);
      if (top == null) continue;
      const dy = top - el.getBoundingClientRect().top;
      if (Math.abs(dy) < 1) continue;
      el.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: d, easing });
    }
  }

  // numbers count to their new value instead of being swapped
  function countTo(el, to) {
    const from = typeof el._value === 'number' ? el._value : 0;
    el._value = to;
    cancelAnimationFrame(el._raf);
    clearTimeout(el._settle);
    const d = ms('--dur-slower');
    if (from === to || d < 20 || document.hidden) {
      el.textContent = fmtNum(to);
      return;
    }
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, Math.max(0, (now - t0) / d));
      const e = 1 - Math.pow(1 - p, 3);
      el.textContent = fmtNum(Math.round(from + (to - from) * e));
      if (p < 1) el._raf = requestAnimationFrame(step);
    };
    el._raf = requestAnimationFrame(step);
    // frames do not run in a background tab: the final value lands anyway
    el._settle = setTimeout(() => { cancelAnimationFrame(el._raf); el.textContent = fmtNum(to); }, d + 120);
  }

  let announcer = null;
  function announce(text) {
    if (!announcer) return;
    announcer.textContent = '';
    setTimeout(() => { announcer.textContent = text; }, 40);
  }

  /* ==================== formatting ==================== */

  const NBSP = ' ';
  function fmtNum(n) {
    return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  }
  function plural(n, one, few, many) {
    const a = Math.abs(n) % 100;
    const b = a % 10;
    if (a > 10 && a < 20) return many;
    if (b === 1) return one;
    if (b >= 2 && b <= 4) return few;
    return many;
  }
  // the spec stores unix seconds; milliseconds are accepted too, just in case
  function toMs(ts) {
    const n = Number(ts) || 0;
    return n > 1e12 ? n : n * 1000;
  }
  const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const pad = (n) => String(n).padStart(2, '0');
  function fmtDate(ts) {
    const d = new Date(toMs(ts));
    return `${d.getDate()}${NBSP}${MONTHS[d.getMonth()]}${NBSP}${d.getFullYear()}`;
  }
  function fmtDateTime(ts) {
    const d = new Date(toMs(ts));
    return `${fmtDate(ts)}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  function fmtTime(ts) {
    const d = new Date(toMs(ts));
    const now = new Date();
    const same = d.toDateString() === now.toDateString();
    return same ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : `${d.getDate()}${NBSP}${MONTHS[d.getMonth()]}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  function relTime(ts) {
    const s = Math.max(0, Math.round((Date.now() - toMs(ts)) / 1000));
    if (s < 60) return 'только что';
    const m = Math.round(s / 60);
    if (m < 60) return `${m}${NBSP}мин назад`;
    const hrs = Math.round(m / 60);
    if (hrs < 24) return `${hrs}${NBSP}ч назад`;
    const days = Math.round(hrs / 24);
    if (days === 1) return 'вчера';
    if (days < 7) return `${days}${NBSP}${plural(days, 'день', 'дня', 'дней')} назад`;
    const d = new Date(toMs(ts));
    const thisYear = d.getFullYear() === new Date().getFullYear();
    return thisYear ? `${d.getDate()}${NBSP}${MONTHS[d.getMonth()]}` : fmtDate(ts);
  }

  /* ==================== icons: inline svg built from static shapes, never from data ==================== */

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const ICONS = {
    user: [['circle', { cx: 8, cy: 5.5, r: 2.5 }], ['path', { d: 'M3.2 13.5c.7-2.3 2.6-3.5 4.8-3.5s4.1 1.2 4.8 3.5' }]],
    users: [['circle', { cx: 6, cy: 5.5, r: 2.2 }], ['path', { d: 'M1.8 13c.6-2 2.2-3 4.2-3s3.6 1 4.2 3' }], ['path', { d: 'M10.5 3.6a2.2 2.2 0 0 1 0 4.1M12 10.2c1.1.4 1.9 1.4 2.2 2.8' }]],
    inbox: [['path', { d: 'M2.5 9.5 4.2 3.8c.1-.5.6-.8 1.1-.8h5.4c.5 0 1 .3 1.1.8l1.7 5.7v2.7c0 .6-.4 1-1 1h-9c-.6 0-1-.4-1-1z' }], ['path', { d: 'M2.5 9.5h3l.8 1.5h3.4l.8-1.5h3' }]],
    lock: [['rect', { x: 3.5, y: 7, width: 9, height: 6.5, rx: 1.5 }], ['path', { d: 'M5.5 7V5a2.5 2.5 0 0 1 5 0v2' }]],
    eye: [['path', { d: 'M1.8 8S4 3.8 8 3.8 14.2 8 14.2 8 12 12.2 8 12.2 1.8 8 1.8 8z' }], ['circle', { cx: 8, cy: 8, r: 1.9 }]],
    eyeOff: [['path', { d: 'M6.6 4C7 3.9 7.5 3.8 8 3.8c4 0 6.2 4.2 6.2 4.2s-.6 1.2-1.8 2.3M4.3 5.2C2.7 6.4 1.8 8 1.8 8S4 12.2 8 12.2c1.2 0 2.2-.4 3.1-.9' }], ['path', { d: 'M2.5 2.5l11 11' }], ['path', { d: 'M6.7 6.7a1.9 1.9 0 0 0 2.6 2.6' }]],
    sun: [['circle', { cx: 8, cy: 8, r: 2.6 }], ['path', { d: 'M8 1.8v1.4M8 12.8v1.4M1.8 8h1.4M12.8 8h1.4M3.6 3.6l1 1M11.4 11.4l1 1M3.6 12.4l1-1M11.4 4.6l1-1' }]],
    moon: [['path', { d: 'M13.2 9.6A5.5 5.5 0 0 1 6.4 2.8a5.5 5.5 0 1 0 6.8 6.8z' }]],
    monitor: [['rect', { x: 2, y: 3, width: 12, height: 8, rx: 1.3 }], ['path', { d: 'M6 13.5h4M8 11v2.5' }]],
    search: [['circle', { cx: 7, cy: 7, r: 4.2 }], ['path', { d: 'M10.2 10.2 13.5 13.5' }]],
    more: [['path', { d: 'M3.6 8h.01M8 8h.01M12.4 8h.01', 'stroke-width': 2.2 }]],
    chevronDown: [['path', { d: 'M4.5 6.5 8 10l3.5-3.5' }]],
    chevronLeft: [['path', { d: 'M9.5 4.5 6 8l3.5 3.5' }]],
    arrowUp: [['path', { d: 'M8 12.5v-9M4.5 7 8 3.5 11.5 7' }]],
    check: [['path', { d: 'M3.5 8.5 6.6 11.5 12.5 4.8', pathLength: 1 }]],
    x: [['path', { d: 'M4.5 4.5l7 7M11.5 4.5l-7 7' }]],
    alert: [['path', { d: 'M8 2.6 14 13H2z' }], ['path', { d: 'M8 6.6v3M8 11.4h.01' }]],
    info: [['circle', { cx: 8, cy: 8, r: 6 }], ['path', { d: 'M8 7.4v3.6M8 5.2h.01' }]],
    key: [['circle', { cx: 5.2, cy: 10.8, r: 2.5 }], ['path', { d: 'M7 9 12.8 3.2M10.6 5.4l1.6 1.6M11.8 4.2l1.4 1.4' }]],
    shield: [['path', { d: 'M8 1.8 13 3.6v4c0 3.1-2.1 5.6-5 6.6-2.9-1-5-3.5-5-6.6v-4z' }]],
    ban: [['circle', { cx: 8, cy: 8, r: 5.6 }], ['path', { d: 'M4 4l8 8' }]],
    unlock: [['rect', { x: 3.5, y: 7, width: 9, height: 6.5, rx: 1.5 }], ['path', { d: 'M5.5 7V5a2.5 2.5 0 0 1 4.8-1' }]],
    refresh: [['path', { d: 'M13 8a5 5 0 1 1-1.5-3.6' }], ['path', { d: 'M13 2.8v2.6h-2.6' }]],
    logout: [['path', { d: 'M6.5 13.5H4a1.5 1.5 0 0 1-1.5-1.5V4A1.5 1.5 0 0 1 4 2.5h2.5' }], ['path', { d: 'M10.5 11 13.5 8l-3-3M13.5 8H6.5' }]],
    bug: [['rect', { x: 5, y: 5, width: 6, height: 8, rx: 3 }], ['path', { d: 'M6 5a2 2 0 0 1 4 0M8 8v5M2.5 9h2.5M11 9h2.5M3 5.5l2 1M13 5.5l-2 1M3 13l2-1.5M13 13l-2-1.5' }]],
    question: [['circle', { cx: 8, cy: 8, r: 6 }], ['path', { d: 'M6.3 6.2A1.8 1.8 0 0 1 9.8 6.6c0 1.2-1.8 1.4-1.8 2.6M8 11.4h.01' }]],
    send: [['path', { d: 'M13.8 2.2 7 9M13.8 2.2 9.6 13.8 7 9 2.2 6.4z' }]],
    copy: [['rect', { x: 5.5, y: 5.5, width: 8, height: 8, rx: 1.5 }], ['path', { d: 'M10.5 5.5V4A1.5 1.5 0 0 0 9 2.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.5h1.5' }]],
    sort: [['path', { d: 'M3 4.5h10M4.5 8h7M6 11.5h4' }]],
    arrowRight: [['path', { d: 'M3.5 8h9M8.5 4l4 4-4 4' }]],
    reply: [['path', { d: 'M6.5 4 2.5 8l4 4' }], ['path', { d: 'M2.5 8H9a4.5 4.5 0 0 1 4.5 4.5' }]]
  };
  function icon(name, cls) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 16 16');
    svg.setAttribute('class', 'ic' + (cls ? ' ' + cls : ''));
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    for (const [tag, attrs] of ICONS[name] || []) {
      const node = document.createElementNS(SVG_NS, tag);
      for (const k of Object.keys(attrs)) node.setAttribute(k, String(attrs[k]));
      svg.appendChild(node);
    }
    return svg;
  }
  // a check mark drawn as a pen stroke (pathLength=1 + .m-ink)
  function inkCheck(cls) {
    const svg = icon('check', cls);
    svg.firstChild.setAttribute('class', 'm-ink');
    return svg;
  }
  // larger line drawings for empty and error states, 56px on a 24 grid
  function art(shapes) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    for (const [tag, attrs, ink] of shapes) {
      const node = document.createElementNS(SVG_NS, tag);
      for (const k of Object.keys(attrs)) node.setAttribute(k, String(attrs[k]));
      if (ink) node.setAttribute('class', 'ink m-ink');
      svg.appendChild(node);
    }
    return svg;
  }
  const ART = {
    empty: [['rect', { x: 4, y: 5, width: 16, height: 14, rx: 2 }], ['path', { d: 'M4 13h4.5l1 2h5l1-2H20' }], ['path', { d: 'M9 9.5h6', pathLength: 1 }, true]],
    search: [['circle', { cx: 10.5, cy: 10.5, r: 5.5 }], ['path', { d: 'M14.5 14.5 19.5 19.5', pathLength: 1 }, true]],
    offline: [['path', { d: 'M3.5 9.5a12 12 0 0 1 17 0M6.5 12.5a7.6 7.6 0 0 1 11 0M9.6 15.5a3.2 3.2 0 0 1 4.8 0' }], ['path', { d: 'M4 4l16 16', pathLength: 1 }, true]],
    lock: [['rect', { x: 5, y: 10.5, width: 14, height: 9.5, rx: 2 }], ['path', { d: 'M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5' }], ['path', { d: 'M12 14v2.5', pathLength: 1 }, true]],
    ticket: [['path', { d: 'M5 4.5h14v15H5z' }], ['path', { d: 'M8.5 9h7M8.5 12h7M8.5 15h4', pathLength: 1 }, true]],
    wait: [['circle', { cx: 12, cy: 12, r: 8 }], ['path', { d: 'M12 7.5V12l3 2', pathLength: 1 }, true]]
  };

  /* ==================== ui kit ==================== */

  // button with a label and a spinner that sits on top while loading, so the width does not jump
  function btn(label, opts) {
    const o = opts || {};
    const cls = ['btn', 'm-press', o.variant, o.size, o.wide && 'wide', o.cls].filter(Boolean).join(' ');
    const b = h('button', { type: o.type || 'button', class: cls, 'aria-label': o.aria, title: o.title },
      h('span', { class: 'btn-label' }, o.icon ? icon(o.icon) : null, label ? h('span', { class: 'btn-text', text: label }) : null),
      h('span', { class: 'btn-spin', 'aria-hidden': 'true' }, h('span', { class: 'spinner m-spin' })));
    if (o.onClick) b.addEventListener('click', o.onClick);
    return b;
  }
  function setLoading(b, on) {
    b.classList.toggle('is-loading', !!on);
    if (on) b.setAttribute('aria-busy', 'true');
    else b.removeAttribute('aria-busy');
  }
  function setBtnText(b, text) {
    const t = b.querySelector('.btn-text');
    if (t) t.textContent = text;
  }
  function iconBtn(name, label, onClick, cls) {
    const b = h('button', { type: 'button', class: 'icon-btn m-press' + (cls ? ' ' + cls : ''), 'aria-label': label, title: label }, icon(name));
    if (onClick) b.addEventListener('click', onClick);
    return b;
  }
  function chip(text, tone, iconName) {
    return h('span', { class: 'chip' + (tone ? ' ' + tone : '') }, iconName ? icon(iconName) : null, text);
  }
  function spinner() {
    return h('span', { class: 'spinner m-spin', 'aria-hidden': 'true' });
  }
  function collapse(content) {
    return h('div', { class: 'collapse' }, h('div', { class: 'collapse-in' }, content));
  }
  function notice(tone, text, extra) {
    return h('div', { class: 'notice ' + tone, role: tone === 'danger' ? 'alert' : 'status' },
      icon(tone === 'danger' || tone === 'warn' ? 'alert' : tone === 'ok' ? 'check' : 'info'),
      h('div', { class: 'notice-body' }, h('span', { class: 'notice-text', text })),
      extra || null);
  }

  // empty, error and denied states share one calm layout
  function stateView({ art: artName, title, text, action, tone }) {
    return h('div', { class: 'state' + (tone ? ' ' + tone : '') },
      h('div', { class: 'state-art' }, art(ART[artName] || ART.empty)),
      h('h3', { text: title }),
      text ? h('p', { text }) : null,
      action || null);
  }

  /* segmented control: radiogroup with a pill that travels on a spring.
     options [{value, label, icon, aria}], onPick(value) decides whether to call set() */
  function segmented({ options, value, onPick, label, cls, followFocus }) {
    const pill = h('span', { class: 'seg-pill', 'aria-hidden': 'true' });
    const el = h('div', { class: 'seg no-anim' + (cls ? ' ' + cls : ''), role: 'radiogroup', 'aria-label': label, vars: { '--n': options.length } }, pill);
    const buttons = options.map((opt, i) => {
      const b = h('button', {
        type: 'button', class: 'seg-opt', role: 'radio', 'aria-checked': 'false', tabindex: '-1',
        'aria-label': opt.aria, title: opt.aria
      }, opt.icon ? icon(opt.icon) : null, opt.label ? h('span', { text: opt.label }) : null);
      b.addEventListener('click', () => { if (!seg.disabled && opt.value !== seg.value) onPick(opt.value); });
      b.addEventListener('keydown', (e) => {
        const dir = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
        if (!dir) return;
        e.preventDefault();
        const next = buttons[(i + dir + buttons.length) % buttons.length];
        next.focus();
        if (followFocus && !seg.disabled) onPick(options[buttons.indexOf(next)].value);
      });
      el.appendChild(b);
      return b;
    });
    const seg = {
      el, value: undefined, disabled: false,
      set(v) {
        seg.value = v;
        const k = options.findIndex((o) => o.value === v);
        el.classList.toggle('is-none', k < 0);
        el.style.setProperty('--k', String(Math.max(0, k)));
        buttons.forEach((b, j) => {
          b.setAttribute('aria-checked', j === k ? 'true' : 'false');
          b.tabIndex = j === (k < 0 ? 0 : k) ? 0 : -1;
        });
      },
      setDisabled(on, why) {
        seg.disabled = !!on;
        el.classList.toggle('is-disabled', !!on);
        el.setAttribute('aria-disabled', on ? 'true' : 'false');
        buttons.forEach((b) => { b.disabled = !!on; });
        if (why) el.title = why;
        else el.removeAttribute('title');
      }
    };
    seg.set(value);
    requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove('no-anim')));
    return seg;
  }

  /* tabs with an ink line under the selected one. the line moves with translateX + scaleX, never width */
  function tabs({ items, value, onPick, label, cls }) {
    const ink = h('span', { class: 'tabs-ink no-anim', 'aria-hidden': 'true' });
    const el = h('div', { class: 'tabs' + (cls ? ' ' + cls : ''), role: 'tablist', 'aria-label': label });
    const map = new Map();
    items.forEach((it) => {
      const b = h('button', { type: 'button', class: 'tab m-press', role: 'tab', 'aria-selected': 'false', tabindex: '-1', id: it.id, 'aria-controls': it.controls },
        it.icon ? icon(it.icon) : null, h('span', { class: 'tab-text', text: it.label }), it.extra || null);
      b.addEventListener('click', () => onPick(it.value));
      b.addEventListener('keydown', (e) => {
        const keys = [...map.keys()];
        const i = keys.indexOf(it.value);
        const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
        if (!dir) return;
        e.preventDefault();
        const nv = keys[(i + dir + keys.length) % keys.length];
        map.get(nv).focus();
        onPick(nv);
      });
      map.set(it.value, b);
      el.appendChild(b);
    });
    el.appendChild(ink);
    const place = () => {
      const b = map.get(t.value);
      if (!b || !b.offsetWidth) return;
      ink.style.setProperty('--x', b.offsetLeft + 'px');
      ink.style.setProperty('--s', String(b.offsetWidth / 100));
    };
    // the selected tab can change width (a badge counts up), the line follows it
    const ro = new ResizeObserver(place);
    const t = {
      el, value,
      set(v) {
        t.value = v;
        for (const [key, b] of map) {
          b.setAttribute('aria-selected', key === v ? 'true' : 'false');
          b.tabIndex = key === v ? 0 : -1;
        }
        ro.disconnect();
        if (map.get(v)) ro.observe(map.get(v));
        place();
      },
      tab: (v) => map.get(v),
      place
    };
    t.set(value);
    requestAnimationFrame(() => { place(); requestAnimationFrame(() => ink.classList.remove('no-anim')); });
    return t;
  }

  function switchEl({ checked, label, onToggle }) {
    const s = h('button', { type: 'button', class: 'switch', role: 'switch', 'aria-checked': checked ? 'true' : 'false', 'aria-label': label });
    s.addEventListener('click', () => {
      const on = s.getAttribute('aria-checked') !== 'true';
      s.setAttribute('aria-checked', on ? 'true' : 'false');
      onToggle(on);
    });
    return s;
  }

  /* ==================== layers: popovers and sheets, Esc closes the top one ==================== */

  const layerStack = [];
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !layerStack.length) return;
    e.preventDefault();
    e.stopPropagation();
    layerStack[layerStack.length - 1].close();
  });
  const FOCUSABLE = 'button:not(:disabled), [href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), [tabindex]:not([tabindex="-1"])';

  let openPop = null;
  /* anchored popover. build(close) returns the content. grows from the anchor point */
  function popover(anchor, build, opts) {
    const o = opts || {};
    if (openPop) openPop.close(true);
    const el = h('div', { class: 'pop' + (o.cls ? ' ' + o.cls : ''), role: o.role || 'dialog', 'aria-label': o.label });
    let closed = false;
    const layer = {
      close(silent) {
        if (closed) return;
        closed = true;
        if (openPop === layer) openPop = null;
        const i = layerStack.indexOf(layer);
        if (i >= 0) layerStack.splice(i, 1);
        document.removeEventListener('pointerdown', onDown, true);
        window.removeEventListener('resize', onWin);
        document.removeEventListener('scroll', onWin, true);
        anchor.setAttribute('aria-expanded', 'false');
        const hadFocus = el.contains(document.activeElement) || document.activeElement === document.body;
        animateOut(el, 'closing', '--dur-fast').then(() => el.remove());
        if (!silent && hadFocus && anchor.isConnected) anchor.focus();
        if (o.onClose) o.onClose();
      }
    };
    add(el, [build(layer.close)]);
    $('#layers').appendChild(el);
    // placement: below the anchor, aligned to its start; flips up and to the end edge when it would not fit
    const r = anchor.getBoundingClientRect();
    const pw = el.offsetWidth;
    const ph = el.offsetHeight;
    const gap = 6;
    let left = o.align === 'end' ? r.right - pw : r.left;
    left = Math.max(8, Math.min(left, window.innerWidth - pw - 8));
    const below = r.bottom + gap + ph <= window.innerHeight - 8 || r.top - gap - ph < 8;
    const top = below ? r.bottom + gap : r.top - gap - ph;
    el.style.setProperty('left', left + 'px');
    el.style.setProperty('top', top + 'px');
    el.style.setProperty('--ox', Math.round(r.left + r.width / 2 - left) + 'px');
    el.style.setProperty('--oy', below ? '0px' : '100%');
    anchor.setAttribute('aria-expanded', 'true');
    const onDown = (e) => { if (!el.contains(e.target) && !anchor.contains(e.target)) layer.close(true); };
    const onWin = (e) => { if (!e || !e.target || !el.contains(e.target)) layer.close(true); };
    document.addEventListener('pointerdown', onDown, true);
    window.addEventListener('resize', onWin);
    document.addEventListener('scroll', onWin, true);
    el.addEventListener('focusout', (e) => {
      if (e.relatedTarget && !el.contains(e.relatedTarget) && e.relatedTarget !== anchor) layer.close(true);
    });
    layerStack.push(layer);
    openPop = layer;
    const first = o.focus ? el.querySelector(o.focus) : el.querySelector(FOCUSABLE);
    if (first) first.focus({ preventScroll: true });
    return layer;
  }

  /* confirm in a popover: resolves true only on the explicit action */
  function confirmPop(anchor, { title, text, action, danger }) {
    return new Promise((resolve) => {
      let result = false;
      popover(anchor, (close) => h('div', { class: 'pop-body' },
        h('div', { class: 'pop-title', text: title }),
        text ? h('div', { class: 'pop-text', text }) : null,
        h('div', { class: 'pop-actions' },
          btn('Отмена', { size: 'sm', variant: 'ghost', onClick: () => close() }),
          btn(action, { size: 'sm', variant: danger ? 'danger solid' : 'primary', cls: 'pop-ok', onClick: () => { result = true; close(); } }))),
      { role: 'alertdialog', label: title, focus: '.pop-ok', onClose: () => resolve(result) });
    });
  }

  /* menu in a popover: arrows move, Home and End jump, Enter and Space activate */
  function menu(anchor, items, opts) {
    const o = opts || {};
    return popover(anchor, (close) => {
      const list = h('div', { class: 'menu', role: 'menu', 'aria-label': o.label });
      for (const it of items) {
        if (it.sep) { list.appendChild(h('div', { class: 'menu-sep', role: 'separator' })); continue; }
        if (it.heading) { list.appendChild(h('div', { class: 'menu-label t-label', role: 'presentation', text: it.heading })); continue; }
        const role = it.checked != null ? 'menuitemradio' : 'menuitem';
        const b = h('button', {
          type: 'button', class: 'menu-item' + (it.danger ? ' danger' : ''), role, tabindex: '-1',
          'aria-checked': it.checked != null ? String(!!it.checked) : null, disabled: !!it.disabled, title: it.title
        },
        it.checked != null ? h('span', { class: 'menu-check' }, it.checked ? icon('check') : null) : it.icon ? icon(it.icon) : null,
        h('span', { text: it.label }),
        it.hint ? h('span', { class: 'menu-hint', text: it.hint }) : null);
        b.addEventListener('click', () => { close(); it.onSelect(); });
        list.appendChild(b);
      }
      list.addEventListener('keydown', (e) => {
        const all = [...list.querySelectorAll('.menu-item:not(:disabled)')];
        const i = all.indexOf(document.activeElement);
        let n = -1;
        if (e.key === 'ArrowDown') n = (i + 1) % all.length;
        else if (e.key === 'ArrowUp') n = (i - 1 + all.length) % all.length;
        else if (e.key === 'Home') n = 0;
        else if (e.key === 'End') n = all.length - 1;
        else if (e.key === 'Tab') { e.preventDefault(); close(); return; }
        if (n < 0 || !all.length) return;
        e.preventDefault();
        all[n].focus();
      });
      return list;
    }, { role: 'presentation', cls: 'pop-menu', align: o.align, focus: o.focus || '.menu-item:not(:disabled)' });
  }

  /* modal sheet. build({close}) returns [head, body, foot]; beforeClose() may veto by returning false */
  function sheet({ label, build, beforeClose, onClosing, onClose, cls }) {
    const prevFocus = document.activeElement;
    const app = $('#app');
    const titleId = 'sheet-' + Math.random().toString(36).slice(2, 8);
    const panel = h('div', { class: 'sheet' + (cls ? ' ' + cls : ''), role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId, 'aria-label': label ? null : 'Окно' });
    const scrim = h('div', { class: 'scrim' }, panel);
    let closed = false;
    const layer = {
      el: panel,
      titleId,
      close(force) {
        if (closed) return;
        if (!force && beforeClose && beforeClose() === false) return;
        closed = true;
        if (onClosing) onClosing();
        const i = layerStack.indexOf(layer);
        if (i >= 0) layerStack.splice(i, 1);
        if (!layerStack.some((l) => l.modal)) app.inert = false;
        animateOut(scrim, 'closing', '--dur-fast').then(() => {
          scrim.remove();
          if (onClose) onClose();
        });
        if (prevFocus && prevFocus.isConnected) prevFocus.focus({ preventScroll: true });
      },
      modal: true
    };
    const parts = build(layer).filter(Boolean);
    parts.forEach((p, i) => { p.style.setProperty('--i', String(i)); panel.appendChild(p); });
    scrim.addEventListener('pointerdown', (e) => { if (e.target === scrim) layer.close(); });
    // the page behind is inert, Tab stays in the sheet and wraps around
    panel.addEventListener('keydown', (e) => {
      if (e.key !== 'Tab') return;
      const f = [...panel.querySelectorAll(FOCUSABLE)].filter((x) => x.offsetParent !== null);
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
    if (openPop) openPop.close(true);
    $('#layers').appendChild(scrim);
    app.inert = true;
    layerStack.push(layer);
    const auto = panel.querySelector('[data-autofocus]') || panel.querySelector(FOCUSABLE);
    if (auto) auto.focus({ preventScroll: true });
    return layer;
  }

  /* ==================== api ==================== */

  class ApiError extends Error {
    constructor(status, code, data) {
      super(code);
      this.status = status;
      this.code = code;
      this.retryAfter = Math.max(0, Math.ceil(Number(data && data.retry_after) || 0));
      this.serverText = data && typeof data.error === 'string' ? data.error : '';
      this.handled = false;
    }
  }

  const session = {
    get() { try { return sessionStorage.getItem(SESSION_KEY) || ''; } catch (_) { return ''; } },
    set(v) { try { sessionStorage.setItem(SESSION_KEY, v); } catch (_) { /* private mode: the session lives until reload */ } },
    clear() { try { sessionStorage.removeItem(SESSION_KEY); } catch (_) { /* nothing stored */ } }
  };

  const TIMEOUT_MS = 15000;
  const ALLOWED = /^\/v1\/(auth|admin)\/[A-Za-z0-9_\-/?=&.%]*$/;

  /* the gateway sits behind a proxy prefix: the page lives at <base>/admin/, the api at <base>/v1/...
     base is cut from our own address; without an "/admin" tail (local http.server, mock) it is empty */
  function resolveApiBase() {
    const m = location.pathname.match(/^(.*)\/admin(?:\/(?:index\.html)?)?$/);
    // collapse leading slashes so "//host/admin/" can never turn into a protocol-relative url
    return m ? m[1].replace(/^\/+/, '/').replace(/\/+$/, '') : '';
  }
  const API_BASE = MOCK ? '' : resolveApiBase();
  function apiUrl(path) {
    const url = new URL(API_BASE + path, location.origin);
    if (url.origin !== location.origin) throw new ApiError(0, 'bad_request');
    return url.pathname + url.search;
  }

  async function netApi(method, path, body) {
    const url = apiUrl(path);
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
    const headers = { Accept: 'application/json' };
    const s = session.get();
    if (s) headers.Authorization = 'Bearer ' + s;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    try {
      let res;
      try {
        res = await fetch(url, {
          method, headers, body: body === undefined ? undefined : JSON.stringify(body),
          signal: ctl.signal, credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', mode: 'same-origin'
        });
      } catch (_) {
        throw new ApiError(0, ctl.signal.aborted ? 'timeout' : 'network');
      }
      let data = null;
      try { data = await res.json(); } catch (_) {
        if (ctl.signal.aborted) throw new ApiError(0, 'timeout');
        data = null;
      }
      if (!res.ok || (data && data.ok === false)) {
        const code = data && typeof data.code === 'string' ? data.code
          : res.status === 404 ? 'not_found' : res.status >= 500 ? 'server' : 'http_' + res.status;
        const err = new ApiError(res.status, code, data);
        if (!err.retryAfter) err.retryAfter = Math.max(0, Number(res.headers.get('Retry-After')) || 0);
        throw err;
      }
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  // global reactions: an expired session goes back to sign-in, a forced password change opens its screen
  const hooks = { unauthorized: null, mustChange: null };
  async function api(method, path, body) {
    if (!ALLOWED.test(path)) throw new ApiError(0, 'bad_request');
    try {
      return MOCK ? await mockApi(method, path, body) : await netApi(method, path, body);
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError(0, 'network');
      if (err.status === 401 && err.code !== 'invalid_credentials' && path !== '/v1/auth/logout' && hooks.unauthorized) {
        err.handled = true;
        hooks.unauthorized();
      } else if (err.code === 'must_change_password' && hooks.mustChange) {
        err.handled = true;
        hooks.mustChange();
      }
      throw err;
    }
  }

  // one place that turns a code into words. ctx gives action-specific wording for forbidden
  function errorText(err, ctx) {
    const c = err.code;
    if (c === 'network' || c === 'timeout') return 'Сервер не отвечает';
    if (c === 'invalid_credentials') return 'Неверный логин или пароль';
    if (c === 'locked') return `Слишком много попыток. Повтори через ${err.retryAfter || 60}${NBSP}с`;
    if (c === 'rate_limited') return 'Слишком часто. Подожди немного';
    if (c === 'forbidden') return (ctx && ctx.forbidden) || 'Нет прав на это действие';
    if (c === 'must_change_password') return 'Сначала смени пароль';
    if (c === 'unauthorized') return 'Сессия истекла. Войди снова';
    if (c === 'weak_password') return 'Пароль не подходит: от 10 до 128 символов, не совпадает с логином и не из списка частых';
    if (c === 'bad_login') return 'Логин в неверном формате';
    if (c === 'conflict') return (ctx && ctx.conflict) || 'Конфликт: данные уже изменились';
    if (c === 'not_found') return (ctx && ctx.notFound) || 'Не найдено';
    if (c === 'too_large') return 'Слишком большой запрос';
    if (c === 'bad_request') return 'Сервер не принял запрос. Проверь введённые данные';
    if (c === 'server') return `Сбой на сервере (код ${err.status}). Повтори позже`;
    return `Не получилось (код ${err.status || '?'}). Повтори позже`;
  }

  /* ==================== mock gateway: ?mock=1, never touches the network ==================== */

  const mock = { failNext: null, chaos: false, sessions: new Map(), dropped: new Set(), data: null, tries: 0 };

  function mockData() {
    if (mock.data) return mock.data;
    const now = Math.floor(Date.now() / 1000);
    const H = 3600;
    const D = 86400;
    let n = 0;
    const uid = () => (++n).toString(16).padStart(4, '0') + 'b7e1c0a94f2d8e6a5c3b1f0d9e8c7b6a'.slice(0, 28);
    const mk = (login, role, ageDays, extra) => Object.assign({ id: uid(), login, role, disabled: 0, must_change: 0, created_at: now - Math.round(ageDays * D) }, extra);
    const users = [
      mk('admin', 'admin', 412),
      mk('vera.ops', 'admin', 380),
      mk('fresh', 'admin', 2, { must_change: 1 }),
      mk('mira', 'user', 301),
      mk('konstantin.vladimirovich.rozhdestvenskiy', 'user', 260),
      mk('anna', 'user', 199),
      mk('dev-ilya', 'user', 154),
      mk('spam.bot.17', 'user', 120, { disabled: 1 }),
      mk('oleg_k', 'user', 96, { must_change: 1 }),
      mk('timur.s', 'user', 61),
      mk('lena.qa', 'user', 33),
      mk('pavel', 'user', 12),
      mk('sasha_b', 'user', 4, { disabled: 1, must_change: 1 }),
      mk('nikita.design', 'user', 0.3)
    ];
    const byLogin = (l) => users.find((u) => u.login === l);
    const meta = (v, p) => JSON.stringify({ version: v, platform: p });
    // [kind, status, login, title, body, contact, meta, age hours, updated hours ago, comments [admin?, body, hours ago]]
    const raw = [
      ['password_reset', 'open', 'oleg_k', 'Не могу войти после смены телефона', 'Сменил телефон, менеджер паролей не перенёсся. Логин oleg_k, аккаунт заводил в марте.', 'telegram @oleg_k_dev', '{}', 0.4, 0.4, []],
      ['bug', 'open', 'anna', 'Терминал зависает на длинном выводе cargo test', 'При выводе больше 5000 строк панель терминала перестаёт прокручиваться, приходится перезапускать задачу.\n\nШаги:\n1. cargo test --workspace\n2. дождаться вывода\n3. прокрутить вверх\n\nОжидаю: прокрутка работает. Получаю: окно замирает на 10–15 секунд.', '', meta('0.2.3', 'macOS 15.1 arm64'), 2, 1.5, [[0, 'Добавлю: на Linux то же самое.', 1.5]]],
      ['question', 'in_progress', 'dev-ilya', 'Можно ли подключить свой ollama и isocode одновременно?', 'Хочу, чтобы основной провайдер был isocode, а запасной локальный. В настройках вижу только один способ.', '', meta('0.2.3', 'Windows 11'), 5, 3, [[0, 'Или это только в платной версии?', 4.5], [1, 'Можно: «Модель», «Добавить провайдера», потом выбери его запасным у isocode. Платной версии нет.', 3]]],
      ['bug', 'open', '', '<img src=x onerror=alert(1)> в заголовке задачи ломает список', 'Если назвать задачу <script>alert("xss")</script>, то в боковой панели название обрезается странно. Проверьте экранирование.\n\n<b>жирный</b> & &amp; &lt;', '', meta('0.2.2', 'Linux x86_64'), 9, 9, []],
      ['password_reset', 'open', 'konstantin.vladimirovich.rozhdestvenskiy', 'Сброс пароля', 'Забыл пароль, логин очень длинный, вот он целиком: konstantin.vladimirovich.rozhdestvenskiy', 'почта k.rozhd@example.org, после 18:00', '{}', 14, 14, []],
      ['question', 'open', 'timur.s', 'Где лежат чаты на диске?', 'Хочу сделать бэкап. Нашёл .harness, но там много всего.', '', meta('0.2.3', 'macOS 14.6 x86_64'), 20, 20, []],
      ['bug', 'in_progress', 'lena.qa', 'Ревью показывает пустой diff для переименованных файлов', 'git mv src/a.rs src/b.rs, потом агент правит b.rs. В ревью файл есть, но diff пустой, кнопка «Влить» активна.', '', meta('0.2.3', 'Linux aarch64'), 26, 6, [[1, 'Воспроизвели, чиним в 0.2.4.', 6]]],
      ['password_reset', 'closed', 'mira', 'Сброс пароля', 'Пожалуйста, сбросьте пароль, логин mira.', 'telegram @mira_s', '{}', 30, 28, [[1, 'Связались в телеграме, пароль передан. Закрываю.', 28]]],
      ['bug', 'closed', 'pavel', 'Кнопка «Влить» не реагирует, если ветка уже удалена', 'Удалил ветку руками, потом нажал «Влить», ничего не произошло, ошибок нет.', '', meta('0.2.1', 'Windows 10'), 50, 40, [[1, 'Исправлено в 0.2.2: теперь показывается ошибка и предложение пересоздать ветку.', 41], [0, 'Подтверждаю, работает.', 40]]],
      ['question', 'closed', 'anna', 'Сколько токенов в гостевой квоте?', 'В интерфейсе написано «квота», но не сказано сколько.', '', meta('0.2.2', 'macOS 15.0 arm64'), 70, 69, [[1, '200 000 за всё время и 50 000 в сутки. После регистрации больше.', 69]]],
      ['password_reset', 'in_progress', 'ghost.user', 'Не помню пароль', 'Логин ghost.user, регистрировался на прошлой неделе с рабочего ноутбука.', 'signal +7 900 000-00-00', '{}', 75, 8, [[1, 'Такого логина у нас нет. Уточни, пожалуйста, как именно писал логин.', 8]]],
      ['bug', 'open', 'nikita.design', 'Очень длинный заголовок обращения, который проверяет, как список и деталь справляются с переносом и обрезкой текста на узких экранах', 'Тело тоже длинное. '.repeat(60).trim(), '', meta('0.2.3', 'macOS 15.1 arm64'), 3, 3, []],
      ['question', 'open', '', 'Будет ли версия для Linux arm?', 'Есть Raspberry Pi 5, хочу поставить туда.', '', meta('0.2.3', 'Linux aarch64'), 33, 33, []],
      ['bug', 'closed', 'dev-ilya', 'Падает при старте без интернета', 'Без сети приложение показывает белый экран.', '', meta('0.2.0', 'Linux x86_64'), 200, 180, [[1, 'Исправлено в 0.2.1, проверь, пожалуйста.', 182], [0, 'Да, теперь стартует.', 180]]],
      ['password_reset', 'closed', 'spam.bot.17', 'reset', 'reset password plz', 'spam@example.com', '{}', 240, 239, [[1, 'Аккаунт заблокирован за рассылку, сброса не будет.', 239]]],
      ['question', 'in_progress', 'vera.ops', 'Нужен экспорт списка пользователей', 'Для отчёта руководству нужен CSV с логинами и датами регистрации.', '', meta('0.2.3', 'Windows 11'), 100, 30, [[1, 'Поставили в план 0.3.', 30]]],
      ['bug', 'closed', 'timur.s', 'Опечатка в настройках песочницы', '«Изоляцыя» вместо «Изоляция».', '', meta('0.2.1', 'macOS 14.6 x86_64'), 300, 290, [[1, 'Спасибо, поправили.', 290]]],
      ['bug', 'open', 'lena.qa', 'Счётчик контекста показывает больше 100%', 'После сжатия кольцо показывает 104%, потом возвращается.', '', meta('0.2.3', 'Linux x86_64'), 47, 47, []],
      ['password_reset', 'open', 'sasha_b', 'Сброс пароля', 'Аккаунт sasha_b. Писал в поддержку раньше, ответа не было.', 'telegram @sasha_b', '{}', 6, 6, []],
      ['question', 'closed', '', 'Есть ли API?', 'Хочу запускать задачи из CI.', 'ci@example.net', '{}', 500, 480, [[1, 'Есть CLI harness, его можно звать из CI. HTTP API пока нет.', 480]]],
      ['bug', 'in_progress', 'anna', 'Тема «Как в системе» не переключается без перезапуска', 'Меняю тему в macOS, приложение остаётся светлым.', '', meta('0.2.3', 'macOS 15.1 arm64'), 120, 12, [[1, 'Видим, связано с WebView. Ищем обход.', 12]]],
      ['question', 'open', 'pavel', 'Как перенести проект на другой компьютер?', 'Скопировал папку, задачи не видны.', '', meta('0.2.3', 'Windows 11'), 1, 1, []],
      ['password_reset', 'closed', 'lena.qa', 'Сброс пароля', 'Логин lena.qa', 'внутренний чат, @lena', '{}', 600, 598, [[1, 'Пароль передан лично.', 598]]]
    ];
    const admin = byLogin('admin');
    let commentId = 0;
    const tickets = [];
    const comments = new Map();
    raw.forEach((r, i) => {
      const [kind, status, login, title, body, contact, metaStr, age, upd, coms] = r;
      const id = i + 1;
      const u = byLogin(login);
      const anonymous = kind === 'password_reset' || !login;
      tickets.push({
        id, kind, status, user_id: u && !anonymous ? u.id : '', login, title, body, contact, meta: metaStr,
        created_at: now - Math.round(age * H), updated_at: now - Math.round(upd * H), closed_by: status === 'closed' ? admin.id : ''
      });
      comments.set(id, coms.map(([isAdmin, text, ago]) => ({
        id: ++commentId, ticket_id: id, author: isAdmin ? admin.id : (u && !anonymous ? u.id : 'anonymous'), is_admin: isAdmin, body: text, created_at: now - Math.round(ago * H)
      })));
    });
    mock.data = { users, tickets, comments, nextComment: commentId };
    return mock.data;
  }

  function mockFail(status, code, extra) {
    throw new ApiError(status, code, Object.assign({ ok: false, error: code, code }, extra));
  }
  const clone = (x) => JSON.parse(JSON.stringify(x));

  async function mockApi(method, path, body) {
    const db = mockData();
    await sleep(300);
    // injected failures from the demo corner: one armed error, or one in three requests while "random" is on
    const isAuth = path.startsWith('/v1/auth/');
    let inject = mock.failNext;
    mock.failNext = null;
    if (!inject && mock.chaos && !isAuth && ++mock.tries % 3 === 0) inject = ['network', '403', '429', '500'][Math.floor(Math.random() * 4)];
    if (demoCorner) demoCorner.sync();
    if (inject === 'network') { await sleep(400); throw new ApiError(0, 'network'); }
    if (inject === '401') mockFail(401, 'unauthorized');
    if (inject === '403') mockFail(403, 'forbidden');
    if (inject === '429') mockFail(429, 'rate_limited');
    if (inject === '500') throw new ApiError(500, 'server');

    const now = Math.floor(Date.now() / 1000);
    const token = session.get();
    if (token.startsWith('isu_mock_') && !mock.sessions.has(token) && !mock.dropped.has(token)) {
      const u = db.users.find((x) => x.login === token.slice(token.indexOf('.') + 1));
      if (u) mock.sessions.set(token, u.id);
    }
    const me = db.users.find((u) => u.id === mock.sessions.get(token));
    const need = (admin) => {
      if (!me || me.disabled) mockFail(401, 'unauthorized');
      if (me.must_change && !/^\/v1\/auth\/(me|password|logout)$/.test(path)) mockFail(403, 'must_change_password');
      if (admin && me.role !== 'admin') mockFail(403, 'forbidden');
    };
    let m;

    if (method === 'POST' && path === '/v1/auth/login') {
      const login = String(body.login || '').normalize('NFKC').trim().toLowerCase();
      const password = String(body.password || '');
      if (login === 'offline') { await sleep(500); throw new ApiError(0, 'network'); }
      if (login === 'locked') mockFail(429, 'locked', { retry_after: 20 });
      if (login === 'limit') mockFail(429, 'rate_limited');
      const u = db.users.find((x) => x.login === login);
      if (!u || u.disabled || password.length < 10) mockFail(401, 'invalid_credentials');
      // the mock token carries the login, so a reload of the demo keeps the session like the real gateway would
      const s = 'isu_mock_' + Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('') + '.' + u.login;
      mock.sessions.set(s, u.id);
      return { ok: true, session: s, gateway_token: 'isc_mock', role: u.role, login: u.login, must_change_password: !!u.must_change };
    }
    if (method === 'POST' && path === '/v1/auth/logout') {
      mock.sessions.delete(token);
      mock.dropped.add(token);
      return { ok: true };
    }
    if (method === 'GET' && path === '/v1/auth/me') {
      need(false);
      return { ok: true, login: me.login, role: me.role, must_change_password: !!me.must_change, quota: {} };
    }
    if (method === 'POST' && path === '/v1/auth/password') {
      need(false);
      if (String(body.old || '').length < 10) mockFail(401, 'invalid_credentials');
      const nw = String(body.new || '');
      if (nw.length < 10 || nw.length > 128 || nw === me.login || ['password123', 'qwerty12345', '1234567890'].includes(nw)) mockFail(400, 'weak_password');
      me.must_change = 0;
      for (const [k, v] of mock.sessions) if (v === me.id && k !== token) { mock.sessions.delete(k); mock.dropped.add(k); }
      return { ok: true };
    }
    if (method === 'GET' && path === '/v1/admin/users') {
      need(true);
      return clone(db.users);
    }
    if ((m = path.match(/^\/v1\/admin\/users\/([^/]+)\/(role|disable|reset-password)$/)) && method === 'POST') {
      need(true);
      const u = db.users.find((x) => x.id === m[1]);
      if (!u) mockFail(404, 'not_found');
      if (m[2] === 'role') {
        if (!['user', 'admin'].includes(body.role)) mockFail(400, 'bad_request');
        if (body.role === 'user' && u.role === 'admin' && db.users.filter((x) => x.role === 'admin' && !x.disabled).length <= 1) mockFail(403, 'forbidden');
        u.role = body.role;
        return { ok: true };
      }
      if (m[2] === 'disable') {
        if (u.id === me.id && body.disabled) mockFail(403, 'forbidden');
        u.disabled = body.disabled ? 1 : 0;
        return { ok: true };
      }
      const abc = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
      const temp = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => abc[b % abc.length]).join('');
      u.must_change = 1;
      for (const [k, v] of mock.sessions) if (v === u.id) { mock.sessions.delete(k); mock.dropped.add(k); }
      return { ok: true, temp_password: temp };
    }
    if (method === 'GET' && path.startsWith('/v1/admin/tickets?')) {
      need(true);
      const q = new URLSearchParams(path.split('?')[1]);
      const status = q.get('status') || '';
      const kind = q.get('kind') || '';
      const limit = Number(q.get('limit') || 50);
      const offset = Number(q.get('offset') || 0);
      if (!Number.isInteger(limit) || limit < 1 || limit > 200 || !Number.isInteger(offset) || offset < 0) mockFail(400, 'bad_request');
      const byKind = db.tickets.filter((t) => !kind || t.kind === kind);
      const counts = { open: 0, in_progress: 0, closed: 0 };
      for (const t of byKind) counts[t.status]++;
      const list = byKind.filter((t) => !status || t.status === status).sort((a, b) => b.created_at - a.created_at || b.id - a.id);
      return { ok: true, tickets: clone(list.slice(offset, offset + limit)), counts };
    }
    if ((m = path.match(/^\/v1\/admin\/tickets\/(\d+)$/)) && method === 'GET') {
      need(true);
      const t = db.tickets.find((x) => x.id === Number(m[1]));
      if (!t) mockFail(404, 'not_found');
      return { ok: true, ticket: clone(t), comments: clone(db.comments.get(t.id) || []) };
    }
    if ((m = path.match(/^\/v1\/admin\/tickets\/(\d+)\/(status|comments)$/)) && method === 'POST') {
      need(true);
      const t = db.tickets.find((x) => x.id === Number(m[1]));
      if (!t) mockFail(404, 'not_found');
      if (m[2] === 'status') {
        if (!['open', 'in_progress', 'closed'].includes(body.status)) mockFail(400, 'bad_request');
        t.status = body.status;
        t.updated_at = now;
        t.closed_by = body.status === 'closed' ? me.id : '';
        return { ok: true };
      }
      const text = String(body.body || '');
      if (t.status === 'closed') mockFail(409, 'conflict');
      if (!text.trim() || text.length > 2000) mockFail(400, 'bad_request');
      const c = { id: ++db.nextComment, ticket_id: t.id, author: me.id, is_admin: 1, body: text, created_at: now };
      db.comments.get(t.id).push(c);
      t.updated_at = now;
      return { ok: true, comment: clone(c) };
    }
    mockFail(404, 'not_found');
  }

  /* demo corner: "демо-данные" label and the error injector */
  let demoCorner = null;
  function mountDemo() {
    const trigger = btn('ошибка', { size: 'sm', cls: 'demo-err', aria: 'Подставить ошибку в следующий запрос' });
    trigger.setAttribute('aria-haspopup', 'menu');
    const el = h('div', { class: 'demo', role: 'region', 'aria-label': 'Демо-режим' },
      h('span', { class: 't-label', text: 'демо-данные' }), trigger);
    const labels = { network: 'сеть', 401: '401', 403: '403', 429: '429', 500: '500' };
    demoCorner = {
      sync() {
        const armed = mock.failNext || mock.chaos;
        trigger.classList.toggle('armed', !!armed);
        setBtnText(trigger, mock.failNext ? 'ошибка · ' + labels[mock.failNext] : mock.chaos ? 'ошибка · случайно' : 'ошибка');
      }
    };
    trigger.addEventListener('click', () => {
      const arm = (v) => () => { mock.failNext = v; demoCorner.sync(); announce('Следующий запрос завершится ошибкой'); };
      menu(trigger, [
        { heading: 'Следующий запрос' },
        { label: 'Сервер не отвечает', checked: mock.failNext === 'network', onSelect: arm('network') },
        { label: 'Сессия истекла', hint: '401', checked: mock.failNext === '401', onSelect: arm('401') },
        { label: 'Нет прав', hint: '403', checked: mock.failNext === '403', onSelect: arm('403') },
        { label: 'Слишком часто', hint: '429', checked: mock.failNext === '429', onSelect: arm('429') },
        { label: 'Сбой сервера', hint: '500', checked: mock.failNext === '500', onSelect: arm('500') },
        { sep: true },
        { label: 'Каждый третий запрос', checked: mock.chaos, onSelect: () => { mock.chaos = !mock.chaos; mock.tries = 0; demoCorner.sync(); } },
        { label: 'Без ошибок', checked: !mock.failNext && !mock.chaos, onSelect: () => { mock.failNext = null; mock.chaos = false; demoCorner.sync(); } }
      ], { label: 'Ошибки демо-режима' });
    });
    document.body.appendChild(el);
  }

  /* ==================== app state and screens ==================== */

  const state = { me: null };
  let app = null;

  // swaps the whole screen: the old one fades and settles, the new one rises
  let screenEl = null;
  function showScreen(node) {
    const old = screenEl;
    screenEl = node;
    node.classList.add('screen');
    // the entrance class goes away when it ends: a held transform would trap position: fixed children
    const mount = () => { app.appendChild(node); replay(node, 'screen-in'); };
    if (old) {
      old.classList.add('screen-leaving');
      animateOut(old, 'screen-out', '--dur-fast').then(() => {
        old.remove();
        if (screenEl === node) mount();
      });
    } else {
      mount();
    }
  }

  function bootScreen() {
    return h('div', { class: 'boot', role: 'status', 'aria-label': 'Загрузка' }, spinner());
  }

  function main() {
    app = $('#app');
    announcer = $('#announcer');
    if (MOCK) mountDemo();
    screens.start();
  }

  const screens = {};

  /* ==================== sign-in ==================== */

  // brand mark: serif "isocode" and a slash drawn like a pen stroke
  function brandMark(cls) {
    const slash = document.createElementNS(SVG_NS, 'svg');
    slash.setAttribute('viewBox', '0 0 10 20');
    slash.setAttribute('class', 'mark-ink');
    slash.setAttribute('aria-hidden', 'true');
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', 'M8 2.5 2.5 17.5');
    p.setAttribute('pathLength', '1');
    p.setAttribute('class', 'm-ink');
    slash.appendChild(p);
    return h('span', { class: 'mark' + (cls ? ' ' + cls : ''), role: 'img', 'aria-label': 'isocode' }, h('span', { 'aria-hidden': 'true', text: 'isocode' }), slash);
  }

  function inputField({ label, name, type, autocomplete, iconName, placeholder, reveal, maxlength }) {
    const id = 'f-' + name;
    const input = h('input', {
      class: 'input', id, name, type: type || 'text', autocomplete, placeholder, maxlength,
      spellcheck: 'false', autocapitalize: 'none', required: true
    });
    const wrap = h('div', { class: 'input-wrap' }, iconName ? icon(iconName) : null, input);
    if (reveal) {
      const eye = iconBtn('eye', 'Показать пароль', null, 'eye');
      eye.setAttribute('aria-pressed', 'false');
      eye.setAttribute('aria-controls', id);
      eye.addEventListener('click', () => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        eye.setAttribute('aria-pressed', String(show));
        eye.setAttribute('aria-label', show ? 'Скрыть пароль' : 'Показать пароль');
        eye.title = eye.getAttribute('aria-label');
        eye.replaceChild(icon(show ? 'eyeOff' : 'eye'), eye.firstChild);
      });
      wrap.appendChild(eye);
    }
    return { el: h('div', { class: 'field' }, h('label', { for: id, text: label }), wrap), input };
  }

  /* a message slot that opens through grid rows and can be replaced in place */
  function messageSlot() {
    const inner = h('div', { class: 'msg-pad' });
    const el = collapse(inner);
    return {
      el,
      show(node) {
        clear(inner).appendChild(node);
        el.classList.add('open');
      },
      hide() { el.classList.remove('open'); }
    };
  }

  function authFrame(card, foot) {
    return h('main', { class: 'auth' },
      h('div', { class: 'auth-col' }, card,
        foot || null,
        MOCK ? h('p', { class: 'auth-demo' },
          'Демо: ', h('span', { class: 'mono', text: 'admin' }), ' и любой пароль от 10 символов. Сценарии: ',
          h('span', { class: 'mono', text: 'locked' }), ', ', h('span', { class: 'mono', text: 'limit' }), ', ',
          h('span', { class: 'mono', text: 'mira' }), ' (не админ), ', h('span', { class: 'mono', text: 'fresh' }), ' (смена пароля), ',
          h('span', { class: 'mono', text: 'offline' }), '.') : null));
  }

  /* opts.notice = {tone, text} for a message that waits on the form (session expired, no rights, password changed) */
  screens.login = function (opts) {
    const o = opts || {};
    document.title = 'Вход · isocode';
    const login = inputField({ label: 'Логин', name: 'login', autocomplete: 'username', iconName: 'user', placeholder: 'Логин администратора', maxlength: 64 });
    const pass = inputField({ label: 'Пароль', name: 'password', type: 'password', autocomplete: 'current-password', iconName: 'lock', placeholder: 'Пароль', reveal: true, maxlength: 128 });
    const submit = btn('Войти', { type: 'submit', variant: 'primary', wide: true, cls: 'auth-submit' });
    const msg = messageSlot();
    let countdown = 0;

    const form = h('form', { class: 'auth-form', method: 'post', novalidate: true, 'aria-label': 'Вход для администраторов' }, msg.el, login.el, pass.el, submit);
    const card = h('section', { class: 'auth-card', 'aria-labelledby': 'auth-title' },
      h('div', { class: 'auth-head' },
        brandMark('auth-mark'),
        h('h1', { id: 'auth-title', class: 'auth-title', text: 'Вход для администраторов' }),
        h('p', { class: 'auth-sub', text: 'Пользователи и обращения шлюза isocode' })),
      form);
    const foot = h('p', { class: 'auth-foot' }, icon('lock'), 'Сессия живёт только в этой вкладке и закрывается вместе с ней');

    const say = (tone, text, action) => msg.show(notice(tone, text, action));
    const fail = (text, action) => {
      say('danger', text, action);
      replay(card, 'm-shake');
    };
    const stopCountdown = () => { clearInterval(countdown); countdown = 0; submit.disabled = false; setBtnText(submit, 'Войти'); };
    const startCountdown = (secs) => {
      let left = Math.max(1, secs);
      submit.disabled = true;
      const tick = () => {
        if (screenEl !== frame) { clearInterval(countdown); return; }
        if (left <= 0) { stopCountdown(); msg.hide(); return; }
        const text = `Слишком много попыток. Повтори через ${left}${NBSP}с`;
        const t = msg.el.querySelector('.notice-text');
        if (t && msg.el.classList.contains('open')) t.textContent = text;
        else say('danger', text);
        setBtnText(submit, `Войти через ${left}${NBSP}с`);
        left--;
      };
      clearInterval(countdown);
      tick();
      countdown = setInterval(tick, 1000);
    };

    async function attempt() {
      const l = login.input.value.trim();
      const p = pass.input.value;
      login.input.removeAttribute('aria-invalid');
      pass.input.removeAttribute('aria-invalid');
      if (!l || !p) {
        const empty = !l ? login.input : pass.input;
        empty.setAttribute('aria-invalid', 'true');
        fail(!l ? 'Введи логин' : 'Введи пароль');
        empty.focus();
        return;
      }
      setLoading(submit, true);
      msg.hide();
      let res;
      try {
        res = await api('POST', '/v1/auth/login', { login: l, password: p });
      } catch (err) {
        setLoading(submit, false);
        if (err.code === 'locked') { startCountdown(err.retryAfter || 60); replay(card, 'm-shake'); return; }
        if (err.code === 'network' || err.code === 'timeout') {
          fail('Сервер не отвечает', btn('Повторить', { size: 'sm', onClick: attempt }));
          return;
        }
        if (err.code === 'invalid_credentials') {
          pass.input.value = '';
          pass.input.setAttribute('aria-invalid', 'true');
          pass.input.focus();
        }
        fail(errorText(err));
        return;
      }
      // the password leaves memory right away; the gateway token is not needed here and is not kept
      pass.input.value = '';
      session.set(res.session);
      if (res.must_change_password) { setLoading(submit, false); screens.changePassword(); return; }
      await enter({ fromLogin: { submit, fail } });
    }

    form.addEventListener('submit', (e) => { e.preventDefault(); if (!submit.disabled) attempt(); });
    const frame = authFrame(card, foot);
    showScreen(frame);
    if (o.notice) say(o.notice.tone, o.notice.text);
    if (o.lockedFor) startCountdown(o.lockedFor);
    requestAnimationFrame(() => login.input.focus());
  };

  /* forced password change: old, new, repeat, then sign in again */
  screens.changePassword = function () {
    document.title = 'Смена пароля · isocode';
    const oldF = inputField({ label: 'Текущий пароль', name: 'old', type: 'password', autocomplete: 'current-password', iconName: 'lock', placeholder: 'Временный или старый пароль', reveal: true, maxlength: 128 });
    const newF = inputField({ label: 'Новый пароль', name: 'new', type: 'password', autocomplete: 'new-password', iconName: 'key', placeholder: 'От 10 до 128 символов', reveal: true, maxlength: 128 });
    const repF = inputField({ label: 'Повтор', name: 'repeat', type: 'password', autocomplete: 'new-password', iconName: 'key', placeholder: 'Ещё раз новый пароль', reveal: true, maxlength: 128 });
    const submit = btn('Сменить пароль', { type: 'submit', variant: 'primary', wide: true });
    const leave = btn('Выйти', { variant: 'ghost', wide: true, onClick: () => logout() });
    const msg = messageSlot();
    const form = h('form', { class: 'auth-form', method: 'post', novalidate: true, 'aria-label': 'Смена пароля' }, msg.el, oldF.el, newF.el, repF.el, submit, leave);
    const card = h('section', { class: 'auth-card', 'aria-labelledby': 'auth-title' },
      h('div', { class: 'auth-head' },
        brandMark('auth-mark'),
        h('h1', { id: 'auth-title', class: 'auth-title', text: 'Смена пароля' }),
        h('p', { class: 'auth-sub', text: 'Пароль был сброшен. Придумай новый, потом войди с ним' })),
      form);
    const fail = (field, text) => {
      msg.show(notice('danger', text));
      replay(card, 'm-shake');
      if (field) { field.input.setAttribute('aria-invalid', 'true'); field.input.focus(); }
    };
    const wipe = () => { oldF.input.value = ''; newF.input.value = ''; repF.input.value = ''; };

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      [oldF, newF, repF].forEach((f) => f.input.removeAttribute('aria-invalid'));
      const oldV = oldF.input.value;
      const newV = newF.input.value;
      if (!oldV) return fail(oldF, 'Введи текущий пароль');
      if (newV.length < 10 || newV.length > 128) return fail(newF, 'Новый пароль: от 10 до 128 символов');
      if (newV !== repF.input.value) return fail(repF, 'Пароли не совпадают');
      if (newV === oldV) return fail(newF, 'Новый пароль совпадает с текущим');
      setLoading(submit, true);
      msg.hide();
      try {
        await api('POST', '/v1/auth/password', { old: oldV, new: newV });
      } catch (err) {
        setLoading(submit, false);
        if (err.handled) return;
        if (err.code === 'invalid_credentials') return fail(oldF, 'Текущий пароль не подходит');
        if (err.code === 'weak_password') return fail(newF, errorText(err));
        if (err.code === 'locked') { wipe(); session.clear(); screens.login({ lockedFor: err.retryAfter || 60 }); return; }
        return fail(null, errorText(err));
      }
      wipe();
      await logout({ tone: 'ok', text: 'Пароль изменён. Войди с новым паролем' });
    });
    showScreen(authFrame(card));
    requestAnimationFrame(() => oldF.input.focus());
  };

  /* after sign-in or on reload: who am I, and am I an admin */
  async function enter(opts) {
    const fromLogin = opts && opts.fromLogin;
    let me;
    try {
      me = await api('GET', '/v1/auth/me');
    } catch (err) {
      if (err.handled) return;
      if (fromLogin) {
        setLoading(fromLogin.submit, false);
        fromLogin.fail(errorText(err), err.code === 'network' || err.code === 'timeout' ? btn('Повторить', { size: 'sm', onClick: () => enter(opts) }) : null);
        return;
      }
      showScreen(h('main', { class: 'auth' }, stateView({
        art: 'offline', tone: 'danger', title: errorText(err), text: 'Сессия сохранена в этой вкладке, можно повторить.',
        action: h('div', { class: 'state-actions' }, btn('Повторить', { variant: 'primary', onClick: () => { showScreen(bootScreen()); enter(); } }), btn('Выйти', { variant: 'ghost', onClick: () => logout() }))
      })));
      return;
    }
    if (me.must_change_password) { screens.changePassword(); return; }
    if (me.role !== 'admin') {
      await logout({ tone: 'danger', text: 'У этой учётной записи нет прав администратора' });
      return;
    }
    state.me = { login: String(me.login || ''), role: me.role };
    screens.shell();
  }

  // closing the session on the server is best effort, locally it is always wiped
  async function logout(noticeSpec) {
    if (session.get()) {
      try { await api('POST', '/v1/auth/logout'); } catch (_) { /* the session is dropped locally anyway */ }
    }
    session.clear();
    resetData();
    screens.login(noticeSpec ? { notice: noticeSpec } : null);
  }

  let expiring = false;
  hooks.unauthorized = () => {
    if (expiring) return;
    expiring = true;
    session.clear();
    resetData();
    for (const l of [...layerStack]) l.close(true);
    screens.login({ notice: { tone: 'warn', text: 'Сессия истекла. Войди снова' } });
    setTimeout(() => { expiring = false; }, 500);
  };
  hooks.mustChange = () => {
    for (const l of [...layerStack]) l.close(true);
    screens.changePassword();
  };

  // forget everything the admin saw when the session ends
  function resetData() {
    state.me = null;
    if (screens.resetViews) screens.resetViews();
  }

  screens.start = async function () {
    // demo only: ?mock=1&as=<login> signs in right away, handy for screenshots of the inner screens
    const as = MOCK && params.get('as');
    if (as && !session.get()) {
      try {
        const res = await api('POST', '/v1/auth/login', { login: as, password: 'demo-password' });
        session.set(res.session);
      } catch (_) { /* falls through to the sign-in form */ }
    }
    if (!session.get()) { screens.login(); return; }
    showScreen(bootScreen());
    enter();
  };

  /* ==================== shell: top bar, views, hash routes ==================== */

  const VIEW_ORDER = ['users', 'tickets'];
  const VIEW_TITLES = { users: 'Пользователи', tickets: 'Обращения' };
  let shell = null;

  function themeSwitch() {
    const seg = segmented({
      label: 'Тема',
      cls: 'icons',
      followFocus: true,
      value: html.dataset.theme,
      options: [
        { value: 'light', icon: 'sun', aria: 'Светлая тема' },
        { value: 'dark', icon: 'moon', aria: 'Тёмная тема' },
        { value: 'system', icon: 'monitor', aria: 'Как в системе' }
      ],
      onPick(v) {
        // the switch is instant across the window, only the pill travels
        html.classList.add('no-fade');
        html.dataset.theme = v;
        seg.set(v);
        try { localStorage.setItem(THEME_KEY, v); } catch (_) { /* not stored, still applied */ }
        nextFrame().then(() => html.classList.remove('no-fade'));
      }
    });
    return seg.el;
  }

  screens.shell = function () {
    const badge = h('span', { class: 'badge num is-zero', 'aria-hidden': 'true' });
    const badgeSr = h('span', { class: 'sr' });
    const nav = tabs({
      label: 'Разделы',
      cls: 'topnav',
      value: null,
      items: [
        { value: 'users', label: 'Пользователи', icon: 'users', id: 'tab-users', controls: 'view-users' },
        { value: 'tickets', label: 'Обращения', icon: 'inbox', id: 'tab-tickets', controls: 'view-tickets', extra: [badge, badgeSr] }
      ],
      onPick: (v) => { if (location.hash.split('/')[1] !== v) location.hash = '#/' + v; }
    });
    const meLogin = state.me.login;
    const top = h('header', { class: 'topbar' },
      h('div', { class: 'topbar-in' },
        h('a', { class: 'topbar-brand', href: '#/users', 'aria-label': 'isocode, администрирование' }, brandMark('topbar-mark'), h('span', { class: 't-label', text: 'админ' })),
        nav.el,
        h('div', { class: 'topbar-end' },
          h('span', { class: 'me', title: meLogin }, h('span', { class: 'tile sm', 'aria-hidden': 'true', text: (meLogin[0] || '?').toUpperCase() }), h('span', { class: 'me-login', text: meLogin })),
          themeSwitch(),
          btn('Выйти', { variant: 'ghost', size: 'sm', icon: 'logout', onClick: () => logout() }))));
    const page = h('main', { class: 'page', id: 'main' });
    const root = h('div', { class: 'shell' }, top, page);

    shell = {
      root, page, nav, current: null, seq: 0, views: {},
      setOpen(n) {
        badge.classList.toggle('is-zero', !n);
        countTo(badge, n);
        badgeSr.textContent = n ? `, открытых ${n}` : '';
      }
    };
    shell.views.users = makeUsersView();
    shell.views.tickets = makeTicketsView();
    for (const name of VIEW_ORDER) {
      const v = shell.views[name];
      v.el.id = 'view-' + name;
      v.el.setAttribute('role', 'tabpanel');
      v.el.setAttribute('aria-labelledby', 'tab-' + name);
      v.el.hidden = true;
      page.appendChild(v.el);
    }
    showScreen(root);
    shell.views.users.load();
    shell.views.tickets.load();
    route();
  };

  // old view leaves to the side it came from, the new one arrives from the other side
  async function switchView(name) {
    if (!shell || shell.current === name) return;
    const seq = ++shell.seq;
    const prev = shell.current;
    shell.current = name;
    shell.nav.set(name);
    document.title = VIEW_TITLES[name] + ' · isocode';
    const dir = prev ? Math.sign(VIEW_ORDER.indexOf(name) - VIEW_ORDER.indexOf(prev)) : 0;
    if (prev) {
      const old = shell.views[prev].el;
      await animateOut(old, dir > 0 ? 'view-out-left' : 'view-out-right', '--dur-fast');
      old.classList.remove('view-out-left', 'view-out-right');
      if (seq !== shell.seq) return;
      old.hidden = true;
    }
    for (const n of VIEW_ORDER) if (n !== name) shell.views[n].el.hidden = true;
    const next = shell.views[name].el;
    next.classList.remove('view-in-left', 'view-in-right');
    next.hidden = false;
    if (dir) replay(next, dir > 0 ? 'view-in-right' : 'view-in-left');
    if (shell.views[name].shown) shell.views[name].shown();
  }

  function route() {
    if (!shell) return;
    const parts = location.hash.replace(/^#\/?/, '').split('/');
    const name = parts[0];
    if (!VIEW_ORDER.includes(name)) { history.replaceState(null, '', '#/users'); route(); return; }
    switchView(name);
    if (name === 'tickets') shell.views.tickets.routeTo(parts[1] && /^\d{1,12}$/.test(parts[1]) ? Number(parts[1]) : null);
  }
  window.addEventListener('hashchange', route);

  screens.resetViews = function () {
    if (shell && shell.views.tickets.dispose) shell.views.tickets.dispose();
    shell = null;
  };

  function viewHead(title, sub, actions) {
    return h('div', { class: 'view-head' },
      h('div', { class: 'view-titles' }, h('h1', { class: 't-heading', text: title }), sub),
      actions ? h('div', { class: 'view-actions' }, actions) : null);
  }

  // error states of a whole list: 403, 429, network and the rest, each with a way out
  function loadErrorState(err, retry) {
    if (err.code === 'forbidden') {
      return stateView({ art: 'lock', title: 'Нет прав администратора', text: 'Роль этой учётной записи изменилась. Войди под администратором.', action: btn('Выйти', { variant: 'primary', onClick: () => logout() }) });
    }
    const offline = err.code === 'network' || err.code === 'timeout';
    return stateView({
      art: offline ? 'offline' : 'empty', tone: 'danger', title: errorText(err),
      text: offline ? 'Проверь соединение, потом повтори.' : err.code === 'rate_limited' ? 'Шлюз ограничил частоту запросов.' : 'Список не загрузился.',
      action: btn('Повторить', { variant: 'primary', icon: 'refresh', onClick: retry })
    });
  }

  function setLoadingIcon(b, on) {
    b.disabled = !!on;
    b.classList.toggle('spinning', !!on);
  }

  /* ==================== users ==================== */

  const USERS_PAGE = 200;

  function normUser(u) {
    return {
      id: String(u.id || ''), login: String(u.login || ''), role: u.role === 'admin' ? 'admin' : 'user',
      disabled: u.disabled ? 1 : 0, must_change: u.must_change ? 1 : 0, created_at: Number(u.created_at) || 0
    };
  }

  function makeUsersView() {
    const v = {
      users: [], loaded: false, loading: false,
      query: '', sort: { key: 'login', dir: 1 }, limit: USERS_PAGE,
      rows: new Map()
    };
    const summary = h('p', { class: 'view-sub' });
    const reload = iconBtn('refresh', 'Обновить список', () => load(true));
    const search = h('input', { class: 'input sm', type: 'search', placeholder: 'Поиск по логину', 'aria-label': 'Поиск по логину', autocomplete: 'off', spellcheck: 'false', maxlength: 64 });
    const found = h('span', { class: 'found', role: 'status' });
    const sortBtns = {};
    const head = (key, label, cls) => {
      if (!key) return h('div', { class: 'th ' + cls, role: 'columnheader', text: label });
      const b = h('button', { type: 'button', class: 'th-sort m-press' }, h('span', { text: label }), icon('arrowUp', 'sort-arrow'));
      b.addEventListener('click', () => {
        v.sort = { key, dir: v.sort.key === key ? -v.sort.dir : key === 'created' ? -1 : 1 };
        syncSort();
        render();
      });
      sortBtns[key] = b;
      return h('div', { class: 'th ' + cls, role: 'columnheader' }, b);
    };
    const thead = h('div', { class: 'thead', role: 'rowgroup' },
      h('div', { class: 'tr-h', role: 'row' },
        head('login', 'Логин', 'c-user'), head(null, 'Роль', 'c-role'), head(null, 'Состояние', 'c-flags'), head('created', 'Создан', 'c-date'),
        h('div', { class: 'th c-act', role: 'columnheader' }, h('span', { class: 'sr', text: 'Действия' }))));
    const tbody = h('div', { class: 'tbody', role: 'rowgroup' });
    const more = btn('Показать ещё', { size: 'sm', onClick: () => { v.limit += USERS_PAGE; render(); } });
    const tfoot = h('div', { class: 'tfoot' }, more);
    const table = h('div', { class: 'table users-table', role: 'table', 'aria-label': 'Пользователи' }, thead, tbody, tfoot);
    const body = h('div', { class: 'view-body' });
    const toolbar = h('div', { class: 'toolbar' }, h('div', { class: 'input-wrap search' }, icon('search'), search), found);
    const refreshMsg = messageSlot();
    v.el = h('section', { class: 'view' }, viewHead('Пользователи', summary, reload), toolbar, refreshMsg.el, body);

    function syncSort() {
      for (const key of Object.keys(sortBtns)) {
        const th = sortBtns[key].parentElement;
        const on = v.sort.key === key;
        th.setAttribute('aria-sort', on ? (v.sort.dir > 0 ? 'ascending' : 'descending') : 'none');
        sortBtns[key].classList.toggle('on', on);
        sortBtns[key].classList.toggle('desc', on && v.sort.dir < 0);
      }
    }
    syncSort();

    let searchTimer = 0;
    search.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { v.query = search.value.trim().toLowerCase(); v.limit = USERS_PAGE; render(); }, 120);
    });
    search.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && search.value) { e.stopPropagation(); search.value = ''; v.query = ''; render(); }
    });

    const isMe = (u) => !!state.me && u.login === state.me.login;

    function setSummary() {
      clear(summary);
      if (!v.loaded) return;
      const total = v.users.length;
      const admins = v.users.filter((u) => u.role === 'admin').length;
      const off = v.users.filter((u) => u.disabled).length;
      const n = (x) => { const s = h('span', { class: 'num' }); countTo(s, x); return s; };
      add(summary, [n(total), ` ${plural(total, 'учётная запись', 'учётные записи', 'учётных записей')} · `, n(admins), ` ${plural(admins, 'администратор', 'администратора', 'администраторов')}`,
        off ? [' · ', n(off), ` ${plural(off, 'заблокирована', 'заблокированы', 'заблокировано')}`] : null]);
    }

    function visible() {
      const q = v.query;
      const list = v.users.filter((u) => !q || u.login.toLowerCase().includes(q));
      const { key, dir } = v.sort;
      list.sort((a, b) => (key === 'created' ? (a.created_at - b.created_at) : a.login.localeCompare(b.login, 'ru')) * dir || a.login.localeCompare(b.login));
      return list;
    }

    function skeleton() {
      const rows = [];
      for (let i = 0; i < 7; i++) {
        rows.push(h('div', { class: 'tr skel-row', 'aria-hidden': 'true' },
          h('div', { class: 'tr-main' },
            h('div', { class: 'td c-user' }, h('span', { class: 'skel tile m-shimmer' }), h('span', { class: 'skel m-shimmer ' + (i % 2 ? 'w40' : 'w60') })),
            h('div', { class: 'td c-role' }, h('span', { class: 'skel pill m-shimmer' })),
            h('div', { class: 'td c-flags' }, h('span', { class: 'skel m-shimmer w40' })),
            h('div', { class: 'td c-date' }, h('span', { class: 'skel m-shimmer w80' })),
            h('div', { class: 'td c-act' }))));
      }
      return h('div', { class: 'table users-table', role: 'status', 'aria-label': 'Загрузка списка' }, thead.cloneNode(true), h('div', { class: 'tbody' }, rows));
    }

    function render() {
      if (!v.loaded) return;
      const list = visible();
      const shown = list.slice(0, v.limit);
      found.textContent = v.query ? `найдено ${list.length} из ${v.users.length}` : '';
      if (!list.length) {
        clear(body).appendChild(v.users.length
          ? stateView({ art: 'search', title: 'Никого не нашлось', text: 'Логина с такой частью нет. Поиск идёт без учёта регистра.', action: btn('Сбросить поиск', { onClick: () => { search.value = ''; v.query = ''; render(); search.focus(); } }) })
          : stateView({ art: 'empty', title: 'Пользователей пока нет', text: 'Учётные записи появятся после регистрации в приложении.' }));
        return;
      }
      if (!body.contains(table)) clear(body).appendChild(table);
      let entering = 0;
      flip(() => [...tbody.children], () => {
        const keep = new Set(shown.map((u) => u.id));
        for (const el of [...tbody.children]) if (!keep.has(el.dataset.id)) el.remove();
        shown.forEach((u) => {
          let row = v.rows.get(u.id);
          if (!row) { row = makeRow(u); v.rows.set(u.id, row); }
          if (!row.el.isConnected) {
            row.el.classList.remove('row-enter');
            row.el.style.setProperty('--i', String(Math.min(entering++, 8)));
            void row.el.offsetWidth;
            row.el.classList.add('row-enter');
          }
          tbody.appendChild(row.el);
        });
      });
      tfoot.hidden = list.length <= shown.length;
      setBtnText(more, `Показать ещё ${Math.min(USERS_PAGE, list.length - shown.length)}`);
    }

    function makeRow(u) {
      const me = isMe(u);
      const tile = h('span', { class: 'tile', 'aria-hidden': 'true' });
      const loginEl = h('span', { class: 'login', title: u.login });
      const flags = h('div', { class: 'td c-flags', role: 'cell' });
      const date = h('div', { class: 'td c-date num', role: 'cell' });
      const fx = h('span', { class: 'row-fx', 'aria-hidden': 'true' });
      const moreBtn = iconBtn('more', 'Действия с ' + u.login);
      moreBtn.setAttribute('aria-haspopup', 'menu');
      const role = segmented({
        label: 'Роль ' + u.login,
        cls: 'role-seg',
        value: u.role,
        options: [{ value: 'user', label: 'Пользователь' }, { value: 'admin', label: 'Админ' }],
        onPick: (val) => changeRole(val)
      });
      const msgText = h('span', { class: 'notice-text' });
      const msg = collapse(h('div', { class: 'row-msg notice danger', role: 'alert' }, icon('alert'), h('div', { class: 'notice-body' }, msgText),
        iconBtn('x', 'Скрыть ошибку', () => msg.classList.remove('open'))));
      const main = h('div', { class: 'tr-main' },
        h('div', { class: 'td c-user', role: 'cell' }, tile, loginEl, me ? chip('это ты', 'accent') : null),
        h('div', { class: 'td c-role', role: 'cell' }, role.el),
        flags, date,
        h('div', { class: 'td c-act', role: 'cell' }, fx, moreBtn));
      const el = h('div', { class: 'tr', role: 'row', 'data-id': u.id }, h('div', { class: 'tr-in' }, main, msg));
      if (me) role.setDisabled(true, 'Это ты: свою роль менять нельзя');

      const row = {
        el, u,
        update(next) {
          row.u = next;
          tile.textContent = (next.login[0] || '?').toUpperCase();
          tile.classList.toggle('admin', next.role === 'admin');
          loginEl.textContent = next.login;
          loginEl.title = next.login;
          el.classList.toggle('is-disabled', !!next.disabled);
          role.set(next.role);
          clear(flags);
          if (next.disabled) flags.appendChild(chip('Заблокирован', 'danger', 'ban'));
          if (next.must_change) flags.appendChild(chip('Сменить пароль', 'warn', 'key'));
          if (!next.disabled && !next.must_change) flags.appendChild(h('span', { class: 'muted', text: 'активен' }));
          date.textContent = fmtDate(next.created_at);
          date.title = fmtDateTime(next.created_at);
        },
        busy(on) {
          el.classList.toggle('is-busy', on);
          el.setAttribute('aria-busy', on ? 'true' : 'false');
          moreBtn.disabled = on;
          if (!me) role.setDisabled(on);
          clear(fx);
          if (on) fx.appendChild(spinner());
        },
        ok() {
          msg.classList.remove('open');
          replay(main, 'flash-ok');
          clear(fx).appendChild(inkCheck('ok-check'));
          setTimeout(() => { if (!el.classList.contains('is-busy')) clear(fx); }, 1800);
        },
        fail(text) {
          msgText.textContent = text;
          msg.classList.add('open');
          replay(main, 'flash-err');
          replay(el, 'm-shake');
        }
      };
      row.update(u);

      async function changeRole(val) {
        if (me) return;
        const anchor = role.el.querySelectorAll('.seg-opt')[val === 'admin' ? 1 : 0];
        const yes = await confirmPop(anchor, val === 'admin'
          ? { title: `Сделать ${row.u.login} администратором?`, text: 'Получит доступ к этой панели, пользователям и всем обращениям.', action: 'Сделать админом' }
          : { title: `Понизить ${row.u.login} до пользователя?`, text: 'Его сессии закроются, доступ к панели пропадёт.', action: 'Понизить', danger: true });
        if (!yes) return;
        const ok = await act(row, 'role', { role: val }, { forbidden: val === 'user' ? 'Нельзя понизить последнего администратора' : 'Нет прав на смену роли' });
        if (ok) { row.u.role = val; done(row, val === 'admin' ? `${row.u.login} теперь администратор` : `${row.u.login} теперь пользователь`); }
      }

      moreBtn.addEventListener('click', () => {
        const self = me ? 'это ты' : null;
        menu(moreBtn, [
          row.u.disabled
            ? { label: 'Разблокировать', icon: 'unlock', disabled: !!self, hint: self, onSelect: () => toggleDisabled(false) }
            : { label: 'Заблокировать', icon: 'ban', danger: true, disabled: !!self, hint: self, onSelect: () => toggleDisabled(true) },
          { label: 'Сбросить пароль', icon: 'key', disabled: !!self, hint: self, onSelect: () => resetPassword(row, moreBtn) }
        ], { label: 'Действия с ' + row.u.login, align: 'end' });
      });

      async function toggleDisabled(on) {
        if (on) {
          const yes = await confirmPop(moreBtn, { title: `Заблокировать ${row.u.login}?`, text: 'Сессии закроются, шлюзовой токен отключится. Разблокировать можно в любой момент.', action: 'Заблокировать', danger: true });
          if (!yes) return;
        }
        const ok = await act(row, 'disable', { disabled: on }, { forbidden: on ? 'Нельзя заблокировать себя' : 'Нет прав на это действие' });
        if (ok) { row.u.disabled = on ? 1 : 0; done(row, on ? `${row.u.login} заблокирован` : `${row.u.login} разблокирован`); }
      }
      return row;
    }

    // one request for a row: spinner while it runs, a drawn check on success, a shake and a line on error
    async function act(row, kind, payload, ctx, hooks) {
      const busy = (on) => { row.busy(on); if (hooks && hooks.busy) hooks.busy(on); };
      busy(true);
      try {
        const res = await api('POST', `/v1/admin/users/${encodeURIComponent(row.u.id)}/${kind}`, payload);
        busy(false);
        return res || { ok: true };
      } catch (err) {
        busy(false);
        if (!err.handled) (hooks && hooks.fail ? hooks.fail : row.fail)(errorText(err, ctx));
        return null;
      }
    }
    function done(row, text) {
      row.update(row.u);
      row.ok();
      setSummary();
      announce(text);
    }

    // shared with tickets: confirm, reset, show the one-time password
    // hooks {busy, fail} let the ticket card show progress and errors in its own place
    async function resetPassword(row, anchor, hooks) {
      const yes = await confirmPop(anchor, { title: `Сбросить пароль ${row.u.login}?`, text: 'Все его сессии закроются. Временный пароль покажется один раз, при входе его придётся сменить.', action: 'Сбросить', danger: true });
      if (!yes) return false;
      const res = await act(row, 'reset-password', {}, { forbidden: 'Нет прав на сброс пароля', notFound: 'Пользователь не найден' }, hooks);
      if (!res) return false;
      const temp = typeof res.temp_password === 'string' ? res.temp_password : '';
      res.temp_password = '';
      row.u.must_change = 1;
      done(row, `Пароль ${row.u.login} сброшен`);
      tempPasswordSheet(row.u.login, temp);
      return true;
    }

    async function load(manual) {
      if (v.loading) return;
      v.loading = true;
      if (!v.loaded) clear(body).appendChild(skeleton());
      if (manual) setLoadingIcon(reload, true);
      try {
        const data = await api('GET', '/v1/admin/users');
        v.users = (Array.isArray(data) ? data : Array.isArray(data && data.users) ? data.users : []).map(normUser);
        v.loaded = true;
        refreshMsg.hide();
        // existing rows take the fresh values in place, a refresh keeps their places through FLIP
        for (const u of v.users) { const row = v.rows.get(u.id); if (row) row.update(u); }
        for (const id of [...v.rows.keys()]) if (!v.users.some((u) => u.id === id)) v.rows.delete(id);
        setSummary();
        render();
      } catch (err) {
        if (!err.handled) {
          if (v.loaded) {
            refreshMsg.show(notice('danger', 'Список не обновился: ' + errorText(err), btn('Повторить', { size: 'sm', onClick: () => load(true) })));
            replay(reload, 'm-shake');
          }
          else clear(body).appendChild(loadErrorState(err, () => load()));
        }
      } finally {
        v.loading = false;
        setLoadingIcon(reload, false);
      }
    }

    v.load = load;
    v.ensure = async () => { if (!v.loaded) await load(); return v.loaded; };
    v.rowFor = (login) => {
      const u = v.users.find((x) => x.login === login);
      if (!u) return null;
      if (!v.rows.has(u.id)) v.rows.set(u.id, makeRow(u));
      return v.rows.get(u.id);
    };
    v.isMe = isMe;
    v.resetPassword = resetPassword;
    v.shown = () => { if (v.loaded) render(); };
    return v;
  }

  /* one-time password sheet: groups of four, copy, everything is wiped on close */
  function tempPasswordSheet(login, password) {
    let secret = password;
    let copied = false;
    const groups = h('div', { class: 'temp-pass mono', role: 'group', 'aria-label': 'Временный пароль' });
    (secret.match(/.{1,4}/g) || []).forEach((g, i) => groups.appendChild(h('span', { class: 'temp-group m-pop', vars: { '--i': i + 3 } }, g)));
    const copyBtn = btn('Копировать', { icon: 'copy', cls: 'copy-btn' });
    const confirmBox = collapse(h('div', { class: 'notice danger temp-confirm', role: 'alert' }, icon('alert'),
      h('div', { class: 'notice-body' }, h('span', { class: 'notice-text', text: 'Пароль не скопирован, второй раз его не показать.' })),
      btn('Закрыть всё равно', { size: 'sm', variant: 'danger solid', onClick: () => layer.close(true) })));
    let resetTimer = 0;
    copyBtn.addEventListener('click', async () => {
      if (!secret) return;
      const ok = await copyText(secret, groups);
      if (!ok) { announce('Не получилось скопировать, выдели пароль вручную'); return; }
      copied = true;
      confirmBox.classList.remove('open');
      copyBtn.classList.add('is-copied');
      const label = copyBtn.querySelector('.btn-label');
      label.replaceChild(inkCheck(), label.firstChild);
      setBtnText(copyBtn, 'Скопировано');
      announce('Пароль скопирован');
      clearTimeout(resetTimer);
      resetTimer = setTimeout(() => {
        if (!copyBtn.isConnected) return;
        copyBtn.classList.remove('is-copied');
        label.replaceChild(icon('copy'), label.firstChild);
        setBtnText(copyBtn, 'Копировать');
      }, 1800);
    });
    const layer = sheet({
      cls: 'temp-sheet',
      build: (l) => [
        h('div', { class: 'sheet-head' },
          h('h2', { id: l.titleId }, 'Временный пароль для ', h('span', { class: 'mono sheet-login', text: login })),
          h('p', { text: 'Передай его только этому человеку' })),
        h('div', { class: 'sheet-body' },
          h('div', { class: 'temp-box' }, groups, copyBtn),
          notice('warn', 'Показан один раз и нигде не сохраняется. Передай его человеку сам, не через систему. Пользователь сменит его при входе.'),
          confirmBox),
        h('div', { class: 'sheet-foot' }, btn('Закрыть', { variant: 'primary', onClick: () => l.close(), cls: 'close-btn' }))
      ],
      beforeClose() {
        if (copied) return true;
        confirmBox.classList.add('open');
        replay(confirmBox, 'm-shake');
        const b = confirmBox.querySelector('.btn');
        if (b) b.focus();
        return false;
      },
      // the password leaves the DOM and memory the moment the sheet starts closing
      onClosing() {
        clearTimeout(resetTimer);
        clear(groups);
        secret = '';
      }
    });
    const closeBtn = layer.el.querySelector('.close-btn');
    if (closeBtn) closeBtn.focus({ preventScroll: true });
  }

  // clipboard api first; the fallback selects the text and asks the browser to copy it
  async function copyText(text, node) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      try {
        const r = document.createRange();
        r.selectNodeContents(node);
        const sel = getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
        const ok = document.execCommand('copy');
        sel.removeAllRanges();
        return ok;
      } catch (__) {
        return false;
      }
    }
  }

  /* ==================== tickets: list ==================== */

  const TICKET_PAGE = (MOCK && Number(params.get('limit'))) || 50;
  const STATUS = {
    open: { label: 'Открыто', tab: 'Открытые', tone: 'accent' },
    in_progress: { label: 'В работе', tab: 'В работе', tone: 'info' },
    closed: { label: 'Закрыто', tab: 'Закрытые', tone: '' }
  };
  const KIND = {
    bug: { label: 'баг', icon: 'bug', tone: 'danger' },
    question: { label: 'вопрос', icon: 'question', tone: 'info' },
    password_reset: { label: 'сброс пароля', icon: 'key', tone: 'warn' }
  };
  const SORTS = [
    { value: 'new', label: 'Сначала новые' },
    { value: 'old', label: 'Сначала старые' },
    { value: 'updated', label: 'По обновлению' }
  ];

  function normTicket(t) {
    const kind = KIND[t.kind] ? t.kind : 'question';
    const status = STATUS[t.status] ? t.status : 'open';
    return {
      id: Number(t.id) || 0, kind, status,
      user_id: String(t.user_id || ''), login: String(t.login || ''),
      title: String(t.title || ''), body: String(t.body || ''), contact: String(t.contact || ''),
      meta: t.meta, created_at: Number(t.created_at) || 0, updated_at: Number(t.updated_at || t.created_at) || 0,
      closed_by: String(t.closed_by || '')
    };
  }
  function kindChip(kind) {
    const k = KIND[kind];
    return chip(k.label, k.tone, k.icon);
  }
  function statusDot(status) {
    return h('span', { class: 'sdot s-' + status + (status === 'in_progress' ? ' m-live' : ''), 'aria-hidden': 'true' });
  }

  function makeTicketsView() {
    const v = {
      items: [], counts: { open: 0, in_progress: 0, closed: 0 }, loaded: false, loading: false,
      status: 'open', kind: 'all', sort: 'new', offset: 0, hasMore: false, seq: 0,
      selected: null, rows: new Map()
    };

    // header and the status distribution bar
    const sub = h('p', { class: 'view-sub' });
    const reload = iconBtn('refresh', 'Обновить обращения', () => load({ keep: true }));
    const bar = h('div', { class: 'dist', 'aria-hidden': 'true' },
      ...['open', 'in_progress', 'closed'].map((s, i) => h('span', { class: 'dist-seg s-' + s, vars: { '--i': i } })));

    // status tabs with counts that count up
    const countEls = {};
    const tabItems = ['open', 'in_progress', 'closed', 'all'].map((s) => {
      countEls[s] = h('span', { class: 'tab-count num' });
      return { value: s, label: s === 'all' ? 'Все' : STATUS[s].tab, extra: countEls[s], id: 'st-' + s, controls: 'tk-list' };
    });
    const statusTabs = tabs({ label: 'Статус', cls: 'tk-tabs', value: v.status, items: tabItems, onPick: (s) => { if (s !== v.status) { v.status = s; statusTabs.set(s); load(); } } });

    // kind filter: a row of pill radios
    const kindOpts = [{ value: 'all', label: 'Все типы' }, { value: 'bug', label: 'Баги', icon: 'bug' }, { value: 'question', label: 'Вопросы', icon: 'question' }, { value: 'password_reset', label: 'Сброс пароля', icon: 'key' }];
    const kindGroup = h('div', { class: 'kind-chips', role: 'radiogroup', 'aria-label': 'Тип обращения' });
    const kindBtns = kindOpts.map((o, i) => {
      const b = h('button', { type: 'button', class: 'fchip m-press', role: 'radio', 'aria-checked': String(o.value === v.kind), tabindex: o.value === v.kind ? '0' : '-1' },
        o.icon ? icon(o.icon) : null, h('span', { text: o.label }));
      b.addEventListener('click', () => pickKind(o.value));
      b.addEventListener('keydown', (e) => {
        const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
        if (!dir) return;
        e.preventDefault();
        const n = (i + dir + kindOpts.length) % kindOpts.length;
        kindBtns[n].focus();
        pickKind(kindOpts[n].value);
      });
      kindGroup.appendChild(b);
      return b;
    });
    function pickKind(k) {
      if (k === v.kind) return;
      v.kind = k;
      kindBtns.forEach((b, j) => {
        const on = kindOpts[j].value === k;
        b.setAttribute('aria-checked', String(on));
        b.tabIndex = on ? 0 : -1;
      });
      load();
    }

    // sort menu
    const sortBtn = h('button', { type: 'button', class: 'pill-btn m-press', 'aria-haspopup': 'menu' }, icon('sort'), h('span', { class: 'sort-label' }), icon('chevronDown', 'chev'));
    const syncSortLabel = () => {
      const s = SORTS.find((x) => x.value === v.sort);
      sortBtn.querySelector('.sort-label').textContent = s.label;
      sortBtn.setAttribute('aria-label', 'Сортировка: ' + s.label.toLowerCase());
    };
    syncSortLabel();
    sortBtn.addEventListener('click', () => {
      menu(sortBtn, [{ heading: 'Сортировка' }].concat(SORTS.map((s) => ({
        label: s.label, checked: v.sort === s.value,
        onSelect: () => { v.sort = s.value; syncSortLabel(); render({ reorder: true }); }
      }))), { label: 'Сортировка', align: 'end' });
    });

    const list = h('div', { class: 'tk-list', id: 'tk-list', role: 'list', 'aria-label': 'Обращения' });
    const listBody = h('div', { class: 'tk-list-body' });
    const progress = h('div', { class: 'tk-progress', 'aria-hidden': 'true' });
    const moreBtn = btn('Показать ещё', { size: 'sm', onClick: () => load({ more: true }) });
    const moreRow = h('div', { class: 'tk-more' }, moreBtn);
    const listErr = messageSlot();
    const listPane = h('div', { class: 'tk-list-pane' },
      h('div', { class: 'tk-list-head' }, statusTabs.el, bar,
        h('div', { class: 'tk-filters' }, kindGroup)),
      progress, listErr.el, listBody);
    const detailPane = h('div', { class: 'tk-detail-pane', 'aria-live': 'off' });
    const split = h('div', { class: 'tk-split' }, listPane, detailPane);
    v.el = h('section', { class: 'view tickets-view' }, viewHead('Обращения', sub, [sortBtn, reload]), split);

    // arrows walk the list, Enter follows the link
    list.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const items = [...list.querySelectorAll('.tk-item')];
      const i = items.indexOf(document.activeElement);
      if (i < 0) return;
      e.preventDefault();
      const n = items[Math.max(0, Math.min(items.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))];
      n.focus();
    });

    function setCounts(c, animate) {
      v.counts = { open: Number(c.open) || 0, in_progress: Number(c.in_progress) || 0, closed: Number(c.closed) || 0 };
      const all = v.counts.open + v.counts.in_progress + v.counts.closed;
      for (const s of ['open', 'in_progress', 'closed']) countTo(countEls[s], v.counts[s]);
      countTo(countEls.all, all);
      clear(sub);
      const n = (x) => { const e = h('span', { class: 'num' }); countTo(e, x); return e; };
      add(sub, [n(v.counts.open), ` ${plural(v.counts.open, 'открытое', 'открытых', 'открытых')} · `, n(v.counts.in_progress), ' в работе · ', n(all), ` ${plural(all, 'обращение', 'обращения', 'обращений')} всего`,
        v.kind !== 'all' ? ` (${KIND[v.kind].label})` : null]);
      // segments grow left to right as one bar: each one is scaled from its own left edge
      [...bar.children].forEach((seg, i) => {
        const s = ['open', 'in_progress', 'closed'][i];
        seg.style.setProperty('--w', String(all ? v.counts[s] / all : 0));
        if (animate) { seg.classList.remove('m-draw'); void seg.offsetWidth; seg.classList.add('m-draw'); }
      });
      if (v.kind === 'all' && shell) shell.setOpen(v.counts.open);
    }

    function sorted() {
      const a = v.items.slice();
      if (v.sort === 'old') a.sort((x, y) => x.created_at - y.created_at || x.id - y.id);
      else if (v.sort === 'updated') a.sort((x, y) => y.updated_at - x.updated_at || y.id - x.id);
      else a.sort((x, y) => y.created_at - x.created_at || y.id - x.id);
      return a;
    }

    function makeRow(t) {
      const time = h('span', { class: 'tk-time' });
      const titleEl = h('span', { class: 'tk-title' });
      const who = h('span', { class: 'tk-who' });
      const dotSlot = h('span', { class: 'tk-dot' });
      const kindSlot = h('span', { class: 'tk-kind' });
      const a = h('a', { class: 'tk-item', href: '#/tickets/' + t.id, 'data-id': String(t.id) },
        h('span', { class: 'tk-row1' }, dotSlot, h('span', { class: 'tk-id mono', text: '#' + t.id }), kindSlot, time),
        titleEl, who);
      const wrap = h('div', { class: 'tk-wrap', role: 'listitem', 'data-id': String(t.id) }, h('div', { class: 'tk-wrap-in' }, a));
      const row = {
        el: wrap, a, t,
        update(n) {
          row.t = n;
          clear(dotSlot).appendChild(statusDot(n.status));
          clear(kindSlot).appendChild(kindChip(n.kind));
          titleEl.textContent = n.title || 'Без заголовка';
          titleEl.title = n.title;
          clear(who).appendChild(n.login ? h('span', { class: 'mono', text: n.login }) : h('span', { class: 'muted', text: 'аноним' }));
          if (n.kind === 'password_reset' && n.login) who.appendChild(h('span', { class: 'muted', text: ' · без входа' }));
          row.tick();
          a.setAttribute('aria-label', `#${n.id}, ${KIND[n.kind].label}, ${STATUS[n.status].label.toLowerCase()}: ${n.title}`);
        },
        tick() {
          const ts = v.sort === 'updated' ? row.t.updated_at : row.t.created_at;
          time.textContent = relTime(ts);
          time.title = (v.sort === 'updated' ? 'Обновлено ' : 'Создано ') + fmtDateTime(ts);
        },
        select(on) {
          if (on) a.setAttribute('aria-current', 'true');
          else a.removeAttribute('aria-current');
        }
      };
      row.update(t);
      return row;
    }

    function listSkeleton() {
      const box = h('div', { class: 'tk-list', role: 'status', 'aria-label': 'Загрузка обращений' });
      for (let i = 0; i < 6; i++) {
        box.appendChild(h('div', { class: 'tk-item skel-item', 'aria-hidden': 'true' },
          h('span', { class: 'tk-row1' }, h('span', { class: 'skel m-shimmer w25' }), h('span', { class: 'skel pill m-shimmer' })),
          h('span', { class: 'skel m-shimmer ' + (i % 2 ? 'w80' : 'w60') }),
          h('span', { class: 'skel m-shimmer w25' })));
      }
      return box;
    }

    function render(opts) {
      const o = opts || {};
      const items = sorted();
      if (!items.length) {
        const filtered = v.status !== 'all' || v.kind !== 'all';
        clear(listBody).appendChild(stateView({
          art: 'ticket',
          title: v.status === 'open' && v.kind === 'all' ? 'Открытых обращений нет' : 'Здесь пусто',
          text: filtered ? 'С такими фильтрами обращений нет.' : 'Обращения появятся, когда люди напишут из приложения.',
          action: filtered ? btn('Показать все', { onClick: () => { v.status = 'all'; statusTabs.set('all'); if (v.kind === 'all') load(); else pickKind('all'); } }) : null
        }));
        moreRow.hidden = true;
        return;
      }
      if (!listBody.contains(list)) clear(listBody).append(list, moreRow);
      let entering = 0;
      const mutate = () => {
        const keep = new Set(items.map((t) => String(t.id)));
        for (const el of [...list.children]) if (!keep.has(el.dataset.id) && !el.classList.contains('leaving')) el.remove();
        items.forEach((t) => {
          let row = v.rows.get(t.id);
          if (!row) { row = makeRow(t); v.rows.set(t.id, row); }
          row.select(v.selected === t.id);
          if (!row.el.isConnected) {
            row.el.classList.remove('row-enter');
            row.el.style.setProperty('--i', String(Math.min(entering++, 8)));
            void row.el.offsetWidth;
            row.el.classList.add('row-enter');
          }
          list.appendChild(row.el);
        });
      };
      if (o.reorder) flip(() => [...list.children], mutate);
      else mutate();
      moreRow.hidden = !v.hasMore;
    }

    // a list request; filters replace the list, "more" appends, keep refreshes in place
    async function load(opts) {
      const o = opts || {};
      const seq = ++v.seq;
      const offset = o.more ? v.items.length : 0;
      const q = new URLSearchParams();
      if (v.status !== 'all') q.set('status', v.status);
      if (v.kind !== 'all') q.set('kind', v.kind);
      q.set('limit', String(TICKET_PAGE));
      q.set('offset', String(offset));
      v.loading = true;
      listErr.hide();
      if (o.more) setLoading(moreBtn, true);
      else if (!v.loaded) clear(listBody).appendChild(listSkeleton());
      else { listPane.classList.add('is-loading'); if (o.keep) setLoadingIcon(reload, true); }
      try {
        const data = await api('GET', '/v1/admin/tickets?' + q.toString());
        if (seq !== v.seq) return;
        const got = (Array.isArray(data && data.tickets) ? data.tickets : Array.isArray(data && data.items) ? data.items : Array.isArray(data) ? data : []).map(normTicket);
        const first = !v.loaded;
        v.loaded = true;
        if (o.more) {
          const seen = new Set(v.items.map((t) => t.id));
          v.items = v.items.concat(got.filter((t) => !seen.has(t.id)));
        } else {
          if (!o.keep) { for (const el of [...list.children]) el.remove(); v.rows.clear(); }
          v.items = got;
        }
        for (const t of got) { const r = v.rows.get(t.id); if (r) r.update(t); }
        v.hasMore = typeof data.total === 'number' ? v.items.length < data.total : got.length === TICKET_PAGE;
        if (data && data.counts) setCounts(data.counts, first || !o.more);
        render();
      } catch (err) {
        if (seq !== v.seq || err.handled) return;
        if (!v.loaded) clear(listBody).appendChild(loadErrorState(err, () => load()));
        else listErr.show(notice('danger', (o.more ? 'Не догрузилось: ' : 'Список не обновился: ') + errorText(err), btn('Повторить', { size: 'sm', onClick: () => load(o) })));
      } finally {
        if (seq === v.seq) {
          v.loading = false;
          setLoading(moreBtn, false);
          listPane.classList.remove('is-loading');
          setLoadingIcon(reload, false);
        }
      }
    }

    // a ticket changed in the detail: update its row, move counts, drop it if the filter no longer fits
    function applyChange(t, prevStatus) {
      const i = v.items.findIndex((x) => x.id === t.id);
      if (prevStatus && prevStatus !== t.status) {
        const c = Object.assign({}, v.counts);
        c[prevStatus] = Math.max(0, c[prevStatus] - 1);
        c[t.status] += 1;
        setCounts(c, false);
      }
      if (i < 0) return;
      v.items[i] = t;
      const row = v.rows.get(t.id);
      if (row) { row.update(t); replay(row.a, 'flash-ok'); }
      if (v.status !== 'all' && t.status !== v.status) {
        v.items.splice(i, 1);
        if (row) {
          // the row folds its height away and fades, neighbours close the gap
          row.el.classList.add('leaving');
          animateOut(row.el, 'tk-leave', '--dur-base').then(() => {
            row.el.remove();
            row.el.classList.remove('leaving', 'tk-leave');
            v.rows.delete(t.id);
            if (!v.items.length) render();
          });
        }
      } else if (v.sort === 'updated') {
        render({ reorder: true });
      }
    }

    function select(id) {
      v.selected = id;
      for (const [rid, row] of v.rows) row.select(rid === id);
      split.classList.toggle('has-detail', id != null);
    }

    const detail = makeTicketDetail({
      pane: detailPane,
      onChange: applyChange,
      close: () => { location.hash = '#/tickets'; },
      focusRow: (id) => { const r = v.rows.get(id); if (r && r.a.isConnected) r.a.focus({ preventScroll: false }); }
    });

    // relative times stay fresh while the page is open
    const ticker = setInterval(() => { for (const r of v.rows.values()) if (r.el.isConnected) r.tick(); }, 60000);

    v.load = () => load();
    v.routeTo = (id) => {
      const prev = v.selected;
      select(id);
      if (id == null) { detail.close(prev); return; }
      if (id !== prev || !detail.isOpen()) detail.open(id);
      const r = v.rows.get(id);
      if (r && r.el.isConnected) r.a.scrollIntoView({ block: 'nearest' });
    };
    v.dispose = () => clearInterval(ticker);
    return v;
  }

  /* ==================== tickets: detail ==================== */

  const REPLY_MAX = 2000;
  const META_LABELS = { version: 'Версия', platform: 'Платформа' };

  // meta arrives as a json string per the spec, an object is accepted too; anything else is ignored
  function parseMeta(m) {
    if (m && typeof m === 'object' && !Array.isArray(m)) return m;
    try {
      const o = JSON.parse(String(m || '{}'));
      return o && typeof o === 'object' && !Array.isArray(o) ? o : {};
    } catch (_) {
      return {};
    }
  }
  function normComment(c) {
    return { id: Number(c.id) || 0, author: String(c.author || ''), is_admin: !!c.is_admin, body: String(c.body || ''), created_at: Number(c.created_at) || 0 };
  }

  function makeTicketDetail({ pane, onChange, close, focusRow }) {
    let current = null;
    let seq = 0;
    let panel = null;
    const drafts = new Map();

    function emptyPanel() {
      return h('div', { class: 'tk-panel tk-empty' }, stateView({ art: 'ticket', title: 'Выбери обращение', text: 'Слева список. Стрелки двигают выбор, Enter открывает.' }));
    }
    // the detail slides in from the right, a refresh of the same ticket only fades
    function swap(node, cls) {
      if (panel) panel.remove();
      panel = node;
      node.classList.add(cls || 'tk-panel-in');
      pane.appendChild(node);
    }
    swap(emptyPanel(), 'tk-panel-fade');

    function skeletonPanel() {
      return h('div', { class: 'tk-panel', role: 'status', 'aria-label': 'Загрузка обращения' },
        h('div', { class: 'tk-d-head' },
          h('div', { class: 'tk-d-top' }, h('span', { class: 'skel m-shimmer w25' }), h('span', { class: 'skel pill m-shimmer' })),
          h('span', { class: 'skel m-shimmer w80 skel-title' }),
          h('span', { class: 'skel m-shimmer w40' })),
        h('div', { class: 'tk-d-section' }, h('span', { class: 'skel m-shimmer w80' }), h('span', { class: 'skel m-shimmer w60' }), h('span', { class: 'skel m-shimmer w80' })));
    }

    async function open(id) {
      current = id;
      const s = ++seq;
      swap(skeletonPanel());
      let data;
      try {
        data = await api('GET', `/v1/admin/tickets/${encodeURIComponent(String(id))}`);
      } catch (err) {
        if (s !== seq || err.handled) return;
        swap(h('div', { class: 'tk-panel' }, err.code === 'not_found'
          ? stateView({ art: 'search', title: `Обращения #${id} нет`, text: 'Его могли удалить, или ссылка с ошибкой.', action: btn('К списку', { icon: 'chevronLeft', onClick: close }) })
          : loadErrorState(err, () => open(id))), 'tk-panel-fade');
        return;
      }
      if (s !== seq) return;
      const raw = data && (data.ticket || data);
      const comments = (Array.isArray(data && data.comments) ? data.comments : Array.isArray(raw && raw.comments) ? raw.comments : []).map(normComment);
      swap(renderTicket(normTicket(raw || {}), comments), 'tk-panel-fade');
    }

    function authorName(c, t) {
      if (!c.is_admin) return t.login || 'аноним';
      const users = shell && shell.views.users.users;
      const u = users && users.find((x) => x.id === c.author);
      return u ? u.login : 'администратор';
    }

    function renderTicket(t, comments) {
      const titleId = 'tk-title-' + t.id;
      const p = h('article', { class: 'tk-panel', 'aria-labelledby': titleId });

      // head: number, kind, status, title, who and when
      const statusChipSlot = h('span');
      const setStatusChip = () => clear(statusChipSlot).appendChild(chip(STATUS[t.status].label, STATUS[t.status].tone || 'dashed'));
      setStatusChip();
      const updatedEl = h('span', { class: 'num' });
      const setUpdated = () => { updatedEl.textContent = 'обновлено ' + relTime(t.updated_at); updatedEl.title = fmtDateTime(t.updated_at); };
      setUpdated();
      const head = h('header', { class: 'tk-d-head' },
        h('div', { class: 'tk-d-top' },
          h('span', { class: 'tk-id mono', text: '#' + t.id }), kindChip(t.kind), statusChipSlot,
          iconBtn('x', 'Закрыть обращение', close, 'tk-close')),
        h('h2', { id: titleId, class: 'tk-d-title', text: t.title || 'Без заголовка' }),
        h('div', { class: 'tk-d-meta' },
          h('span', { class: 'tk-person' }, h('span', { class: 'tile sm', 'aria-hidden': 'true', text: ((t.login || '?')[0]).toUpperCase() }),
            t.login ? h('span', { class: 'mono', text: t.login, title: t.login }) : h('span', { class: 'muted', text: 'аноним' })),
          h('span', { class: 'num', title: fmtDateTime(t.created_at), text: 'создано ' + relTime(t.created_at) }),
          updatedEl));

      // status as a segmented control
      const statusMsg = messageSlot();
      const statusFx = h('span', { class: 'row-fx', 'aria-hidden': 'true' });
      const seg = segmented({
        label: 'Статус обращения', cls: 'md status-seg', value: t.status,
        options: [{ value: 'open', label: 'Открыто' }, { value: 'in_progress', label: 'В работе' }, { value: 'closed', label: 'Закрыто' }],
        onPick: (val) => setStatus(val)
      });
      const statusRow = h('div', { class: 'tk-d-section tk-status' },
        h('div', { class: 'tk-status-row' }, h('span', { class: 't-label', text: 'Статус' }), seg.el, statusFx), statusMsg.el);

      async function setStatus(val, fromBtn) {
        const prev = t.status;
        seg.setDisabled(true);
        clear(statusFx).appendChild(spinner());
        statusMsg.hide();
        if (fromBtn) setLoading(fromBtn, true);
        try {
          await api('POST', `/v1/admin/tickets/${t.id}/status`, { status: val });
        } catch (err) {
          seg.setDisabled(false);
          clear(statusFx);
          if (fromBtn) setLoading(fromBtn, false);
          if (err.handled) return;
          statusMsg.show(notice('danger', errorText(err, { notFound: 'Обращение не найдено' })));
          replay(seg.el, 'm-shake');
          return;
        }
        if (fromBtn) setLoading(fromBtn, false);
        seg.setDisabled(false);
        t.status = val;
        t.updated_at = Math.floor(Date.now() / 1000);
        seg.set(val);
        setStatusChip();
        setUpdated();
        clear(statusFx).appendChild(inkCheck('ok-check'));
        setTimeout(() => clear(statusFx), 1800);
        syncReply();
        onChange(Object.assign({}, t), prev);
        announce(`Статус #${t.id}: ${STATUS[val].label.toLowerCase()}`);
      }

      // password reset request: identity check first, then the same reset flow as in the users table
      let resetCard = null;
      if (t.kind === 'password_reset') {
        const resetMsg = messageSlot();
        const facts = h('dl', { class: 'facts' },
          h('dt', { text: 'Логин' }), h('dd', { class: 'mono', text: t.login || 'не указан', title: t.login }),
          h('dt', { text: 'Связь' }), h('dd', { text: t.contact || 'не указана' }));
        const resetBtn = t.login ? btn(null, { variant: 'accent', icon: 'key', cls: 'reset-btn' }) : null;
        if (resetBtn) {
          const label = resetBtn.querySelector('.btn-label');
          label.appendChild(h('span', { class: 'btn-text reset-text' }, 'Сбросить пароль для ', h('span', { class: 'mono', text: t.login })));
          resetBtn.setAttribute('aria-label', 'Сбросить пароль для ' + t.login);
          resetBtn.addEventListener('click', async () => {
            resetMsg.hide();
            const users = shell && shell.views.users;
            if (!users) return;
            setLoading(resetBtn, true);
            const ready = await users.ensure();
            setLoading(resetBtn, false);
            if (!ready) { resetMsg.show(notice('danger', 'Список пользователей не загрузился. Повтори позже')); return; }
            const row = users.rowFor(t.login);
            if (!row) { resetMsg.show(notice('warn', `Пользователя ${t.login} нет. Ответь человеку через контакт и закрой обращение.`)); replay(resetCard, 'm-shake'); return; }
            if (users.isMe(row.u)) { resetMsg.show(notice('warn', 'Это твоя учётная запись: смени пароль сам')); return; }
            const done = await users.resetPassword(row, resetBtn, {
              busy: (on) => setLoading(resetBtn, on),
              fail: (text) => { resetMsg.show(notice('danger', text)); replay(resetCard, 'm-shake'); }
            });
            if (done && t.status !== 'closed') {
              resetMsg.show(notice('ok', 'Пароль сброшен. Передашь его, закрой обращение.', btn('Закрыть обращение', { size: 'sm', onClick: (e) => setStatus('closed', e.currentTarget) })));
            }
          });
        }
        resetCard = h('div', { class: 'reset-card' },
          h('div', { class: 'reset-head' }, h('span', { class: 'reset-ic' }, icon('shield')),
            h('div', { class: 'reset-copy' },
              h('strong', { text: t.user_id ? 'Запрос из учётной записи' : 'Анонимный запрос' }),
              h('span', { text: t.login ? 'Проверь личность вне системы, потом сбрось пароль' : 'Логин не указан. Уточни его через контакт' }))),
          facts, resetBtn, resetMsg.el);
      }

      // what the person sent: contact, app version, platform, then the text itself
      const meta = parseMeta(t.meta);
      const info = h('dl', { class: 'facts' });
      if (t.contact && t.kind !== 'password_reset') add(info, [h('dt', { text: 'Связь' }), h('dd', { text: t.contact })]);
      Object.keys(meta).slice(0, 8).forEach((k) => {
        const val = meta[k];
        const text = typeof val === 'string' || typeof val === 'number' || typeof val === 'boolean' ? String(val) : JSON.stringify(val);
        add(info, [h('dt', { text: META_LABELS[k] || k }), h('dd', { class: 'mono', text: text.slice(0, 200) })]);
      });
      const bodyBlock = h('div', { class: 'tk-d-section' },
        info.childNodes.length ? info : null,
        h('div', { class: 'tk-text', text: t.body || 'Текста нет' }));

      // the conversation
      const count = h('span', { class: 'num' });
      const thread = h('ol', { class: 'thread', 'aria-label': 'Переписка' });
      const threadEmpty = h('p', { class: 'thread-empty muted', text: 'Ответов пока нет' });
      const bubble = (c, fresh) => h('li', { class: 'bubble ' + (c.is_admin ? 'from-admin' : 'from-user') + (fresh ? ' m-rise flash-new' : '') },
        h('div', { class: 'bubble-head' }, h('span', { class: 'bubble-who', text: authorName(c, t) }), h('time', { class: 'num', title: fmtDateTime(c.created_at), text: fmtTime(c.created_at) })),
        h('div', { class: 'bubble-body', text: c.body }));
      comments.forEach((c, i) => { const b = bubble(c); b.classList.add('m-rise'); b.style.setProperty('--i', String(Math.min(i, 8))); thread.appendChild(b); });
      const syncCount = () => {
        countTo(count, thread.children.length);
        threadEmpty.hidden = thread.children.length > 0;
      };
      syncCount();
      const threadBlock = h('section', { class: 'tk-d-section', 'aria-label': 'Переписка' },
        h('h3', { class: 't-label thread-label' }, 'Переписка · ', count), thread, threadEmpty);

      // reply box, or a plaque when the ticket is closed
      const replySlot = h('div', { class: 'reply-slot' });
      const ta = h('textarea', { class: 'input reply-ta', rows: 3, maxlength: REPLY_MAX, placeholder: 'Ответ человеку. Его увидит автор обращения', 'aria-label': 'Ответ', id: 'reply-' + t.id });
      ta.value = drafts.get(t.id) || '';
      const counter = h('span', { class: 'reply-count num', 'aria-live': 'polite' });
      const send = btn('Отправить', { type: 'submit', variant: 'primary', size: 'sm', icon: 'send' });
      const replyMsg = messageSlot();
      const form = h('form', { class: 'reply', method: 'post', novalidate: true, 'aria-label': 'Ответ на обращение' },
        replyMsg.el, ta,
        h('div', { class: 'reply-foot' }, counter, h('span', { class: 'reply-hint', text: 'Ctrl+Enter' }), send));
      const syncCounter = () => {
        const n = ta.value.length;
        counter.textContent = `${fmtNum(n)} / ${fmtNum(REPLY_MAX)}`;
        counter.classList.toggle('warn', n > REPLY_MAX * 0.9);
        send.disabled = !ta.value.trim();
      };
      syncCounter();
      ta.addEventListener('input', () => { drafts.set(t.id, ta.value); syncCounter(); });
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (!send.disabled) form.requestSubmit(); }
      });
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = ta.value;
        if (!text.trim() || send.classList.contains('is-loading')) return;
        setLoading(send, true);
        replyMsg.hide();
        let res;
        try {
          res = await api('POST', `/v1/admin/tickets/${t.id}/comments`, { body: text });
        } catch (err) {
          setLoading(send, false);
          if (err.handled) return;
          if (err.code === 'conflict') {
            // the gateway says it is closed: show it as closed, the draft stays for later
            const prev = t.status;
            t.status = 'closed';
            seg.set('closed');
            setStatusChip();
            syncReply();
            onChange(Object.assign({}, t), prev);
            replay(replySlot, 'm-shake');
            return;
          }
          replyMsg.show(notice('danger', errorText(err, { notFound: 'Обращение не найдено' })));
          replay(form, 'm-shake');
          return;
        }
        setLoading(send, false);
        const now = Math.floor(Date.now() / 1000);
        const c = res && res.comment ? normComment(res.comment) : { id: 0, author: '', is_admin: true, body: text, created_at: now };
        thread.appendChild(bubble(c, true));
        syncCount();
        ta.value = '';
        drafts.delete(t.id);
        syncCounter();
        t.updated_at = now;
        setUpdated();
        onChange(Object.assign({}, t), null);
        announce('Ответ отправлен');
        ta.focus();
      });
      const plaque = h('div', { class: 'closed-plaque' }, icon('lock'),
        h('span', { text: 'Обращение закрыто, ответить нельзя' }),
        btn('Открыть снова', { size: 'sm', onClick: (e) => setStatus('open', e.currentTarget) }));
      function syncReply() {
        const node = t.status === 'closed' ? plaque : form;
        if (replySlot.firstChild === node) return;
        clear(replySlot).appendChild(node);
        node.classList.remove('m-fade');
        void node.offsetWidth;
        node.classList.add('m-fade');
      }
      syncReply();

      add(p, [head, statusRow, resetCard, bodyBlock, threadBlock, h('div', { class: 'tk-d-section tk-reply' }, replySlot)]);
      [...p.children].forEach((c, i) => c.style.setProperty('--i', String(Math.min(i, 8))));

      // Esc closes the detail unless a draft is being typed
      p.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !layerStack.length && e.target !== ta) { e.preventDefault(); close(); }
      });
      return p;
    }

    return {
      open,
      isOpen: () => current != null,
      close(prevId) {
        if (current == null) return;
        current = null;
        seq++;
        swap(emptyPanel(), 'tk-panel-fade');
        if (prevId != null) focusRow(prevId);
      }
    };
  }

  document.addEventListener('DOMContentLoaded', main);
})();
