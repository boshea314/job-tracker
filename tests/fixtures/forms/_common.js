// Test pages only. Any submit sets window.SUBMITTED so tests can prove nothing submitted.
window.SUBMITTED = false;
document.addEventListener('submit', () => { window.SUBMITTED = true; });
document.addEventListener('click', (e) => {
  const b = e.target.closest('button, input[type=submit]');
  if (b && (b.type === 'submit' || /submit/i.test(b.innerText))) window.SUBMITTED = true;
});
// A small searchable dropdown like Greenhouse's: input[role=combobox] + [role=option] list.
function combobox(input, options) {
  const list = document.createElement('div');
  list.setAttribute('role', 'listbox');
  list.style.display = 'none';
  input.parentElement.appendChild(list);
  const show = () => {
    const q = input.value.toLowerCase();
    list.innerHTML = '';
    for (const o of options.filter((o) => o.toLowerCase().includes(q))) {
      const d = document.createElement('div');
      d.setAttribute('role', 'option');
      d.textContent = o;
      d.addEventListener('click', () => {
        input.parentElement.querySelector('.single-value').textContent = o;
        input.value = '';
        list.style.display = 'none';
      });
      list.appendChild(d);
    }
    list.style.display = 'block';
  };
  input.addEventListener('click', show);
  input.addEventListener('input', show);
  input.addEventListener('keydown', (e) => { if (e.key === 'Escape') list.style.display = 'none'; });
}
