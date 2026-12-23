// Installed while Job Tracker fills a form. While it is on, nothing can submit the form:
// submit events, form.submit(), requestSubmit() and clicks on submit-like buttons are
// cancelled and counted. Turned off (window.__jobapp.on = false) before the user takes over.
(() => {
  if (window.__jobapp) { window.__jobapp.on = true; return; }
  const state = { on: true, blocked: [] };
  window.__jobapp = state;
  const SUBMITISH = /\b(submit|apply|send|finish|complete|confirm)\b/i;
  state.isSubmitish = (el) => {
    const b = el && el.closest && el.closest('button, input[type=submit], input[type=image], [role=button], a');
    if (!b) return false;
    const type = (b.getAttribute('type') || '').toLowerCase();
    const text = (b.innerText || b.value || b.getAttribute('aria-label') || '').trim();
    if (type === 'submit' || type === 'image') return true;
    if (b.tagName === 'BUTTON' && !b.hasAttribute('type') && b.form) return true;  // defaults to submit
    return SUBMITISH.test(text);
  };
  document.addEventListener('click', (e) => {
    if (state.on && state.isSubmitish(e.target)) {
      e.preventDefault(); e.stopImmediatePropagation(); state.blocked.push('click');
    }
  }, true);
  window.addEventListener('submit', (e) => {
    if (state.on) { e.preventDefault(); e.stopImmediatePropagation(); state.blocked.push('submit'); }
  }, true);
  for (const name of ['submit', 'requestSubmit']) {
    const original = HTMLFormElement.prototype[name];
    if (!original) continue;
    HTMLFormElement.prototype[name] = function (...args) {
      if (state.on) { state.blocked.push(name); return undefined; }
      return original.apply(this, args);
    };
  }
})();
