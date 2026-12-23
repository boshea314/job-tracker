// Why the user has to take over, if they must: sign-in, verification or a visible CAPTCHA.
() => {
  const visible = (el) => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 30 && r.height > 30; };
  const text = (document.body?.innerText || '').toLowerCase();
  const reasons = [];
  if ([...document.querySelectorAll('input[type=password]')].some(visible)) reasons.push('The page asks you to sign in or create an account.');
  else if (/(sign|log) in to (apply|continue)|create (an )?account to (apply|continue)/.test(text)) reasons.push('The page asks you to sign in or create an account.');
  if (/verification code|verify your (email|phone)|enter the code (we|sent)/.test(text)) reasons.push('The page asks for an email or phone verification code.');
  const challenge = [...document.querySelectorAll('iframe')].some((f) => visible(f) &&
    /recaptcha\/(api2|enterprise)\/bframe|hcaptcha\.com.*(challenge|checkbox)|challenges\.cloudflare\.com|recaptcha\/(api2|enterprise)\/anchor/.test(f.src) &&
    !/size=invisible/.test(f.src));
  if (challenge || /verify (that )?you are (a )?human|i.?m not a robot/.test(text)) reasons.push('The page shows a CAPTCHA.');
  return reasons;
}
