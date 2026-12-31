// LeonidaLabsSE DEBUG LOG (temporary, for bug testing; take out before a public release). Sends the page's own events to
// the app (POST /api/vcse/clientlog), which writes them to Desktop\LeonidaLabsSE logs\debug-<date>.log: page errors,
// failed promises, which button was pressed (its data-act name and its data-k / data-who / data-tab only, never what was
// typed into a box), the step and tab shown, and the messages the page shows (toasts). Nothing typed, no file contents.
'use strict';
(() => {
  const Q = [], push = (k, m) => { Q.push({k, m: String(m).slice(0, 1500)}); if (Q.length > 200) Q.splice(0, Q.length - 200); };
  window.LLDBG = push;
  const flush = () => {
    if (!Q.length) return;
    const lines = Q.splice(0, 50);
    try { fetch('/api/vcse/clientlog', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({lines}), keepalive: true}).catch(() => {}); } catch { /* ignore */ }
  };
  setInterval(flush, 1500);
  addEventListener('pagehide', flush);
  addEventListener('error', e => push('error', `${e.message} @ ${String(e.filename || '').split('/').pop()}:${e.lineno}:${e.colno}`));
  addEventListener('unhandledrejection', e => push('reject', e.reason && (e.reason.code || e.reason.message) ? `${e.reason.code || ''} ${e.reason.message || ''} ${e.reason.detail || ''}` : String(e.reason)));
  document.addEventListener('click', e => {
    const b = e.target.closest?.('[data-act], button, a[href]');
    if (!b) return;
    const d = b.dataset || {}, bits = ['act', 'k', 'who', 'tab', 'id', 'src', 'h', 'part'].filter(x => d[x]).map(x => `${x}=${String(d[x]).slice(0, 40)}`);
    const label = (b.getAttribute('aria-label') || b.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    push('click', `${bits.join(' ') || b.tagName.toLowerCase()} "${label}"`);
  }, true);
  let last = '';
  setInterval(() => {
    const step = document.querySelector('.steps [aria-current], [aria-current="step"]')?.textContent?.trim() || '';
    const now = `${location.hash} ${step}`.trim();
    if (now !== last) { last = now; push('route', now); }
  }, 1000);
  push('start', `page loaded ${navigator.userAgent.replace(/\s+/g, ' ').slice(0, 160)}`);
})();
