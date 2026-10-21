// state switcher for the mockups. hash format: #<state>[,dark][,still][,clean]
// each page defines window.MOCK_STATES = [{ id, label }] and optionally window.onMockState(id).
// elements with data-show="a b" are visible only in those states.
(() => {
  const root = document.documentElement;
  const S = window.MOCK_STATES;
  const opts = { state: S[0].id, dark: false, still: false, clean: false };

  const bar = document.createElement('nav');
  bar.className = 'mock-bar';
  bar.setAttribute('aria-label', 'состояния макета');
  bar.innerHTML =
    `<b>${document.title}</b><div class="mock-states">` +
    S.map((s) => `<a href="#${s.id}" data-id="${s.id}">${s.label}</a>`).join('') +
    `</div><div class="mock-toggles"><button type="button" data-t="dark">тёмная тема</button>` +
    `<button type="button" data-t="still">без анимаций</button>${window.MOCK_EXTRA || ''}</div>`;
  document.body.prepend(bar);

  function read() {
    const p = decodeURIComponent(location.hash.slice(1)).split(',').filter(Boolean);
    opts.state = p.find((x) => S.some((s) => s.id === x)) || S[0].id;
    opts.dark = p.includes('dark');
    opts.still = p.includes('still');
    opts.clean = p.includes('clean');
  }
  function write() {
    const p = [opts.state];
    if (opts.dark) p.push('dark');
    if (opts.still) p.push('still');
    if (opts.clean) p.push('clean');
    history.replaceState(null, '', '#' + p.join(','));
    render();
  }
  function render() {
    root.dataset.theme = opts.dark ? 'dark' : 'light';
    if (opts.still) root.dataset.motion = 'off';
    else delete root.dataset.motion;
    root.classList.toggle('clean', opts.clean);
    root.dataset.state = opts.state;
    bar.querySelectorAll('.mock-states a').forEach((a) => a.setAttribute('aria-current', String(a.dataset.id === opts.state)));
    bar.querySelector('[data-t="dark"]').setAttribute('aria-pressed', String(opts.dark));
    bar.querySelector('[data-t="still"]').setAttribute('aria-pressed', String(opts.still));
    document.querySelectorAll('[data-show]').forEach((el) => {
      el.toggleAttribute("hidden", !el.dataset.show.split(" ").includes(opts.state));
    });
    if (window.onMockState) window.onMockState(opts.state);
  }

  bar.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-id]');
    if (a) { e.preventDefault(); opts.state = a.dataset.id; write(); return; }
    const t = e.target.closest('button[data-t]');
    if (t) { opts[t.dataset.t] = !opts[t.dataset.t]; write(); }
  });
  window.addEventListener('hashchange', () => { read(); render(); });
  window.mockGo = (id) => { opts.state = id; write(); };
  root.classList.add('boot');
  read();
  render();
  setTimeout(() => root.classList.remove('boot'), 120);
})();
