// Lists the form's fields for Job Tracker and tags each with data-jobapp-key.
// Reads the page only; changes nothing but those data attributes.
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && (r.width > 0 || r.height > 0);
  };
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim().slice(0, 300);
  const NOISE = /^(attach|upload( file)?|browse|choose file|enter manually|dropbox|google drive|locate me)$/i;
  const LABELISH = 'label, legend, [class*="label" i], [class*="question-title" i], [class*="title" i], h3, h4';
  const usable = (t) => t && !NOISE.test(t);
  // The question text closest before el: earlier siblings first, then each parent's.
  const titleNear = (el) => {
    let node = el;
    for (let depth = 0; depth < 5 && node && node !== document.body; depth++) {
      for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling) {
        if (sib.matches('input, select, textarea, button')) break;
        const t = sib.matches(LABELISH) ? clean(sib.innerText)
          : clean([...sib.querySelectorAll(LABELISH)].filter((x) => !x.querySelector('input, select, textarea')).pop()?.innerText);
        if (usable(t)) return t;
        if (sib.querySelector('input, select, textarea')) break;
      }
      node = node.parentElement;
      if (node && node.tagName === 'FIELDSET') {
        const lg = clean(node.querySelector('legend')?.innerText); if (usable(lg)) return lg;
      }
    }
    return '';
  };
  const labelOf = (el) => {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && usable(clean(l.innerText))) return clean(l.innerText);
    }
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const t = clean(by.split(/\s+/).map((i) => document.getElementById(i)?.innerText || '').join(' '));
      if (t) return t;
    }
    const wrap = el.closest('label');
    if (wrap && usable(clean(wrap.innerText))) return clean(wrap.innerText);
    return clean(el.getAttribute('aria-label')) || titleNear(el) || clean(el.getAttribute('placeholder')) || clean(el.name);
  };
  const required = (el) => el.required || el.getAttribute('aria-required') === 'true' || /\*|✱/.test(labelOf(el));
  const out = [];
  let n = 0;
  const tag = (el) => { const k = 'f' + (n++); el.setAttribute('data-jobapp-key', k); return k; };
  // Sites re-draw parts of the form as it is filled, which drops data attributes; an id or
  // name survives that, so it is preferred.
  const sel = (el) => el.id ? `#${CSS.escape(el.id)}`
    : el.name ? `${el.tagName.toLowerCase()}[name="${CSS.escape(el.name)}"]` : '';
  const seenRadio = new Set();
  for (const el of document.querySelectorAll('input, select, textarea')) {
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search', 'password'].includes(type)) continue;
    if (el.name === 'g-recaptcha-response' || el.name === 'h-captcha-response') continue;
    // Hidden checkboxes back styled Yes/No buttons; only boxes a person can see are listed.
    if (type !== 'file' && type !== 'radio' && !visible(el)) continue;
    if (el.closest('[aria-hidden="true"]') && type !== 'file') continue;
    if (type === 'radio') {
      const group = el.name || el.id;
      if (seenRadio.has(group)) continue;
      seenRadio.add(group);
      const radios = [...document.querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`)];
      const key = tag(el);
      radios.forEach((r, i) => { r.setAttribute('data-jobapp-key', key); r.setAttribute('data-jobapp-opt', String(i)); });
      const fs = el.closest('fieldset');
      out.push({ key, selector: el.name ? `input[type=radio][name="${CSS.escape(el.name)}"]` : '', kind: 'radio', label: (fs && clean(fs.querySelector('legend')?.innerText)) || titleNear(el),
                 required: radios.some((r) => r.required), options: radios.map((r) => labelOf(r)) });
      continue;
    }
    if (el.getAttribute('role') === 'combobox' && el.tagName === 'INPUT') {
      out.push({ key: tag(el), selector: sel(el), kind: 'combobox', label: labelOf(el), required: required(el), options: [] });
      continue;
    }
    if (el.tagName === 'SELECT') {
      out.push({ key: tag(el), selector: sel(el), kind: 'select', label: labelOf(el), required: required(el),
                 options: [...el.options].map((o) => clean(o.text)).filter((t) => t && !/^(select|choose|--)/i.test(t)) });
      continue;
    }
    if (el.getAttribute('role') === 'combobox') continue;  // search boxes inside widgets
    const kind = el.tagName === 'TEXTAREA' ? 'textarea' : (['text', 'email', 'tel', 'url', 'number', 'file', 'checkbox'].includes(type) ? type : 'text');
    out.push({ key: tag(el), selector: sel(el), kind, label: labelOf(el), required: required(el), options: [] });
  }
  // Groups of plain buttons used as choices, e.g. Ashby's Yes / No.
  const groups = new Map();
  for (const b of document.querySelectorAll('button[type=button]')) {
    const t = clean(b.innerText);
    if (!/^(yes|no)$/i.test(t) || !visible(b)) continue;
    const parent = b.parentElement;
    if (!groups.has(parent)) groups.set(parent, []);
    groups.get(parent).push(b);
  }
  for (const [parent, buttons] of groups) {
    const key = tag(parent);
    buttons.forEach((b, i) => b.setAttribute('data-jobapp-opt', String(i)));
    out.push({ key, kind: 'buttons', label: titleNear(parent), required: /\*|✱/.test(titleNear(parent)),
               options: buttons.map((b) => clean(b.innerText)) });
  }
  return out;
}
