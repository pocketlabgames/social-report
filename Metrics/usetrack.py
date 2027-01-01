"""Guy, Jan 1 2027 ("track which sections I review most so you can ... make suggestions on improvements"): time on each section, taps and
where a visit ends go to their own Google Analytics property, "Social Report visits" (never the game's). Only section and button names are
sent, never the report's numbers. Claude's own checks are left out: the mute script every session runs on a page (it replaces
HTMLMediaElement.play), ?claude in the address, or an automated browser. Read it with tools/report-use.py."""
MID = "G-V20EQEL9MC"

JS = r"""<script>(() => {
 const MID = '__MID__', T0 = Date.now(), Q = []; let on = false, off = false, last = Date.now(), sec = 'Top card', acc = {};
 const mine = () => navigator.webdriver || /[?&]claude/.test(location.search) || !/\[native code\]/.test(Function.prototype.toString.call(HTMLMediaElement.prototype.play));
 const stop = () => { off = true; Q.length = 0; acc = {}; if (window.__lv0 !== undefined) { try { __lv0 === null ? localStorage.removeItem('bl_lastview') : localStorage.setItem('bl_lastview', __lv0); } catch (e) {} } };   // a check by Claude doesn't count as "since you last looked" either
 window.dataLayer = window.dataLayer || []; const gt = function () { dataLayer.push(arguments); };
 const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 60), own = h => clean([...h.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ')) || clean(h.textContent);
 const heads = () => [...document.querySelectorAll('main h2.sh, main h2.ph, main h3.sh3, #g h3')].filter(h => h.offsetHeight);
 const pop = () => [...document.querySelectorAll('.cmo')].find(o => !o.hidden);
 const where = () => { const p = pop(); if (p) { const h = p.querySelector('h2'); return 'Pop-up: ' + (h ? own(h).replace(/\d[\d,]*/g, '').trim() : p.id); }
  const d = document.querySelector('.day'), line = Math.max(d ? d.getBoundingClientRect().bottom : 0, 0) + innerHeight * .25; let s = 'Top card';
  if (scrollY < 40) return s; for (const h of heads()) { if (h.getBoundingClientRect().top <= line) s = own(h); else break; } return s; };
 const add = (n, p) => { if (!off) Q.push([n, p]); };
 const time = () => { for (const s in acc) if (acc[s] >= 2) { add('section_time', {section: s, seconds: acc[s]}); delete acc[s]; } };
 const send = () => { if (off) return; if (mine()) return stop(); if (!on) { on = true; gt('js', new Date(T0)); gt('config', MID, {allow_google_signals: false, allow_ad_personalization_signals: false}); }
  Q.splice(0).forEach(([n, p]) => gt('event', n, p)); };
 const s = document.createElement('script'); s.async = true; s.src = 'https://www.googletagmanager.com/gtag/js?id=' + MID; if (!mine()) document.head.appendChild(s);
 ['scroll', 'pointerdown', 'pointermove', 'keydown', 'touchstart'].forEach(e => addEventListener(e, () => { last = Date.now(); }, {passive: true, capture: true}));
 setInterval(() => { if (off || document.hidden || Date.now() - last > 60000) return; sec = where(); acc[sec] = (acc[sec] || 0) + 1; }, 1000);   // reading time: page on screen and used in the last minute
 setInterval(() => { if (off || Date.now() - T0 < 14000) return; time(); send(); }, 15000);
 const item = t => { const g = t.closest('.gt'); if (g) return 'Card: ' + clean((g.querySelector('span') || {}).textContent);
  const d = t.closest('.dayt'); if (d) return 'Top card: ' + clean((d.querySelector('.nf') || {}).textContent); const j = t.closest('a.jump'); if (j) return 'Jump: ' + clean((j.querySelector('.nf') || j).textContent);
  const b = t.closest('button'); if (b) return 'Button: ' + clean((b.getAttribute('aria-label') || b.textContent).replace(/\d[\d,.]*/g, '#')); if (t.closest('.rng, .rng-l')) return 'Date slider';
  if (t.closest('canvas, svg')) return 'Chart'; if (t.closest('a')) return 'Link'; const r = t.closest('summary'); if (r) return 'Open: ' + clean(r.textContent); return ''; };
 document.addEventListener('click', e => { if (!e.isTrusted || !e.target.closest) return; const i = item(e.target); if (i) add('report_tap', {section: where(), tap_item: i}); }, true);
 document.addEventListener('change', e => { const x = e.target; if (e.isTrusted && x.tagName === 'SELECT') add('report_tap', {section: where(), tap_item: 'Menu: ' + clean(x.getAttribute('aria-label')) + ' = ' + clean((x.options[x.selectedIndex] || {}).text)}); }, true);
 let left = 0; document.addEventListener('visibilitychange', () => { if (!document.hidden) { last = Date.now(); return; } if (off || Date.now() - left < 1000) return; left = Date.now(); time(); add('report_leave', {section: sec}); send(); });
})();</script>"""


def html(site):
    return JS.replace("__MID__", MID) if site else ""
