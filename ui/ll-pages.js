// LeonidaLabsSE 0.69 (owner: "lets clean up the UI from the start page all the way through to the end page ... skip
// the edit one"): the start pages to Send back, PS5 and Xbox, in the drafts' layout. Nothing here draws a control of
// its own: after each drawing the page's own elements are moved into place (a main column and a side column, with
// Previous / Next at the bottom), so every button keeps exactly what it did. The top bar keeps the logo and the two
// credit links on every page (owner: "these need to be visible on every page"); Colours, Display, Language, the
// version, What's new, Switch console and Credits go in a ⋯ menu. The Edit page is never touched.
// Based on Save Garage by NotHGM (GNU GPL v3; see LICENSE); LeonidaLabsSE features by Boyley1996.
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const PS_STEPS = ['connect', 'signin', 'pair', 'download', 'edit', 'send'];

  // ---- the top bar, once: one row with the logo, the credits, Find, Help, Discord, Support, ⋯ and Quit, then the
  // steps and the status chips under it
  function mast() {
    const m = $('#mast');
    if (!m || m.dataset.llp) return;
    const links = $('.nav-links', m), bottom = $('.nav-bottom', m), top = $('.nav-top', m);
    if (!links || !bottom || !top) return;
    m.dataset.llp = '1';
    document.body.classList.add('llp-on');
    const more = document.createElement('details');
    more.className = 'llp-more';
    more.innerHTML = `<summary class="mast-pill" aria-label="More: Colours, Display, Language, What’s new, Switch console, Credits">⋯</summary><div class="llp-pop" role="group"></div>`;
    const pop = $('.llp-pop', more);
    // Colours, Display, Language (the same elements, moved)
    for (const el of [$('#cv-pill'), $('#ap-pill'), $('.nav-prefs .lang', m)]) if (el) pop.append(el);
    const sw = document.createElement('button');
    sw.type = 'button'; sw.className = 'mast-pill llp-switch'; sw.dataset.sgpmChoice = 'reset';
    sw.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-console"/></svg><span>Switch console</span>'; sw.title = 'Switch console (PS5 / Xbox)';
    const cr = document.createElement('button');
    cr.type = 'button'; cr.className = 'mast-pill'; cr.dataset.act = 'go'; cr.dataset.view = 'credits';
    cr.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-info"/></svg><span>Credits</span>';
    pop.append(cr);
    const ver = document.createElement('div');
    ver.className = 'llp-ver';
    for (const el of [$('#version', m), $('#foot-qr', m)]) if (el) ver.append(el);
    pop.append(ver);
    links.append(sw);      // 0.69-1 (owner: "this should be near the top not hidden"): Switch console in the bar
    links.append(more);
    // What's new is made later, beside #version (app.js), so it lands in the menu by itself; the update pill and Quit
    // stay in the bar, on the right
    for (const el of [$('#update-pill', m), $('#quit', m), $('#update', m)]) if (el) links.append(el);
    // the steps under the logo row, beside the status chips
    const route = $('#route', m);
    if (route) bottom.prepend(route);
    top.append(links);
    for (const el of [$('.nav-prefs', m), $('.nav-foot', m)]) if (el && !el.children.length) el.hidden = true;
    document.addEventListener('click', e => { if (more.open && !more.contains(e.target)) more.open = false; });
    const syncSwitch = () => { sw.hidden = !window.SGPlatformChoice?.isSupported?.(); };
    syncSwitch(); setInterval(syncSwitch, 2000);
  }

  // ---- the page: main column, side column, Previous / Next
  function card(title, els, cls = '') {
    const c = document.createElement('section');
    c.className = 'llp-card ' + cls;
    c.innerHTML = `<h2 class="llp-h">${title}</h2>`;
    for (const el of els) c.append(el);
    return c;
  }
  const has = (sel, txt) => el => el.matches(sel) && (!txt || txt.test(el.querySelector('summary')?.textContent || el.textContent || ''));

  // which elements go to the side, page by page, as [title, [elements]]; whatever isn't listed stays in the main column
  function sideFor(view, main, xb) {
    const out = [];
    const take = (title, els, cls) => {
      els = els.filter(Boolean);
      if (!els.length) return;
      // a card that shows its options straight away: a closed fold hides what's in it, so it's opened
      if (cls === 'llp-open') for (const el of els) if (el.matches('details')) el.open = true;
      out.push(card(title, els, cls));
    };
    const advIn = root => $$(':scope > details.adv', root || main);
    if (xb) {
      if (view === 'connect') take('Other ways in', [$('.sgxb-page > div.row:has([data-act="vodka-pick"])', main), $('.sgxb-page > details.other-save', main)]);
      if (view === 'operations') {
        const row = $('.st3-head .row:has([data-xbox-action="backup"])', main), path = $('.sgxb-path', main);
        take('Backups and folders', [row, path]);
      }
      if (view === 'send') {
        const row = $('.sgxb-send .row', main);
        const extra = row ? $$('[data-xbox-action="restore"], [data-xbox-action="kept-open"], [data-xbox-go="platform"]', row) : [];
        if (extra.length) { const box = document.createElement('div'); box.className = 'llp-btns'; box.append(...extra); take('If something goes wrong', [box]); }
      }
      return out;
    }
    const body = $('.st3-body', main) || $('.stack', main);
    if (view === 'connect') {
      take('Other ways in', [$('.sgpm-return-row', main), $('.st3-head .st3-got', main), $('.st3-other', main)]);
      take('What you can change', [$(':scope > details.caps', main)]);
    }
    if (view === 'signin') {
      const det = body ? advIn(body) : [];
      for (const d of det) take(d.querySelector('summary')?.textContent.trim() || 'Options', [d], 'llp-open');
      const kept = body ? $$(':scope > details', body).find(d => /sign-in is kept/i.test(d.querySelector('summary')?.textContent || '')) : null;
      take('Where your sign-in is kept', [kept], 'llp-open');
    }
    if (view === 'pair') {
      const forget = $('[data-act="pair-forget"]', main);
      take('Already paired', [forget]);
      take('Stuck?', [...(body ? $$(':scope > .st3-trap', body) : []), $('.st3-head .st3-guide', main)]);
      take('Advanced options', body ? advIn(body) : [], 'llp-open');
    }
    if (view === 'download') {
      take('How unlocking works', [$('.st3-head > p.note', main)]);
      take('Other ways in', [$('.st3-head .st3-got', main), body && $(':scope > .st3-other', body)]);
      take('Advanced options', [...(body ? advIn(body) : []), $('.st3-head .st3-guide', main)], 'llp-open');
    }
    if (view === 'send') {
      // the undo and restore buttons that stand on their own (not the ones inside the steps they belong to)
      const loose = body ? $$('[data-act="restore"], [data-act="stash-originals"]', body).filter(b => !b.closest('details, ol, .callout')) : [];
      const wont = body ? $$('details', body).filter(d => /won.t load/i.test(d.querySelector('summary')?.textContent || '')) : [];
      const dl = body && $$('[data-act="go"][data-view="download"]', body).filter(b => !b.classList.contains('primary') && !b.closest('details, ol, .callout'));
      const box = document.createElement('div'); box.className = 'llp-btns'; box.append(...loose, ...(dl || []));
      take('If something goes wrong', [...wont, box.children.length ? box : null]);
    }
    return out;
  }

  // Previous / Next at the bottom: the Xbox flow's own nav (moved), or for the PS5 the steps' own buttons, clicked
  function navFor(view, main, xb) {
    if (xb) {
      const nav = $('.vcf-nav', main);
      if (!nav) return null;
      nav.classList.add('llp-nav');
      const b = $$('button', nav);
      if (b[0]) b[0].innerHTML = '← ' + b[0].textContent.trim();
      if (b[2] && view === 'send') b[2].remove();
      else if (b[2]) { b[2].innerHTML = b[2].textContent.trim() + ' →'; b[2].classList.add('primary'); b[2].classList.remove('quiet'); }
      return nav;
    }
    const i = PS_STEPS.indexOf(view);
    if (i < 0) return null;
    const steps = $$('#route .step');
    const mk = (j, next) => {
      const s = steps[j];
      if (!s) return '<span></span>';
      const name = s.textContent.replace(/^\s*\d+\s*/, '').trim();
      return `<button type="button" class="btn ${next ? 'primary' : 'quiet'}" data-llp-step="${j}" ${s.disabled ? 'disabled' : ''}>${next ? `Next: ${name} →` : `← ${name}`}</button>`;
    };
    const nav = document.createElement('nav');
    nav.className = 'llp-nav'; nav.setAttribute('aria-label', 'Previous and next step');
    nav.innerHTML = (i > 0 ? mk(i - 1, false) : '<span></span>') + (i < PS_STEPS.length - 1 ? mk(i + 1, true) : '<span></span>');
    return nav;
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-llp-step]');
    if (!b || b.disabled) return;
    $$('#route .step')[+b.dataset.llpStep]?.click();
    window.scrollTo(0, 0);
  });

  function tidy(view) {
    mast();
    const main = $('#main');
    document.body.classList.toggle('llp-page', !!view && view !== 'edit');
    if (!main || !view || view === 'edit' || ['help', 'credits', 'usage', 'discord'].includes(view)) return;
    if ($(':scope > .llp', main) || $(':scope > .sgxb-page > .llp', main)) return;      // this drawing is done already
    const xbRoot = $(':scope > .sgxb-page', main), xb = !!xbRoot;
    if ($(':scope > .sgpm', main) || (xb && $('[data-sgpm-screen]', main))) { document.body.classList.add('llp-choose'); return; }
    document.body.classList.remove('llp-choose');
    const root = xbRoot || main;
    const side = sideFor(view, main, xb);
    const nav = navFor(view, main, xb);
    // Xbox: the account and download line stays at the top of the page as a chip line; the Save Garage links move
    // to the footer (they're there on every page now)
    let acct = null, swTop = null;
    if (xb) {
      const top = $(':scope > .vcf-top', root);
      acct = top && $('.vcx-save', top);
      if (acct) acct.classList.add('llp-acct');
      swTop = $$('.vcf-nav button', top || root).find(b => /switch console/i.test(b.textContent)) || null;
      if (swTop) { swTop.classList.add('llp-sw-top'); swTop.innerHTML = '⇄ Switch console (PS5 / Xbox)'; }
      $('.vcx-logo', top || root)?.remove();
      top?.remove();
    }
    // the big panels behind the side's buttons (Open a save on this computer, VODKA) open full width, under the main column
    const wide = [];
    for (const c of side) for (const d of $$('details.other-save', c)) if (d.querySelector('.local-picker, .vodka-panel, .local-file')) { d.classList.add('llp-wide-fold'); wide.push(d); }
    const wrap = document.createElement('div');
    wrap.className = 'llp' + (side.length ? '' : ' llp-one');
    const col = document.createElement('div'); col.className = 'llp-main';
    const sc = document.createElement('aside'); sc.className = 'llp-side'; sc.setAttribute('aria-label', 'More on this page');
    // the Save Garage note at the end of Send back stays under the main column, as now
    const tail = $$(':scope > .vcx-send-sg', main);
    // 0.69-1 (owner: "move the next and back button and switch console to the top"): one row at the top of the page:
    // Previous, the Xbox account, Switch console, Next
    const topRow = document.createElement('div'); topRow.className = 'llp-toprow';
    const navBtns = nav ? $$('button', nav) : [];
    const prev = navBtns.find(b => /←|previous/i.test(b.textContent) || (b.dataset.llpStep && !b.classList.contains('primary')));
    const next = navBtns.find(b => /→/.test(b.textContent) && b !== prev);
    const mid = document.createElement('div'); mid.className = 'llp-toprow-mid';
    if (acct) mid.append(acct);
    if (!swTop && window.SGPlatformChoice?.isSupported?.()) {
      swTop = document.createElement('button'); swTop.type = 'button'; swTop.className = 'btn llp-sw-top'; swTop.dataset.sgpmChoice = 'reset'; swTop.textContent = '⇄ Switch console (PS5 / Xbox)';
    }
    if (swTop) mid.append(swTop);
    topRow.append(prev || document.createElement('span'), mid, next || document.createElement('span'));
    col.append(topRow);
    for (const el of [...root.children]) if (!tail.includes(el)) col.append(el);
    for (const c of side) sc.append(c);
    wrap.append(col);
    if (side.length) wrap.append(sc);
    root.append(wrap);
    for (const d of wide) col.append(d);
    for (const t of tail) col.append(t);
    // Xbox step 4's new name (owner: the drafts' "Choose a save")
    if (xb && view === 'operations') { const h = $('.st3-head h1', root); if (h && h.textContent.trim() === 'Operations') h.textContent = 'Choose a save'; }
  }
  window.LLPages = {tidy};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mast); else mast();
})();
