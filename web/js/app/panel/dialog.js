const $ = (id) => document.getElementById(id);

let bound = false;

export function ask({ title, message = '', confirm = 'Aceptar', danger = false, input = null }) {
  const dialog = $('dialog');
  const field = $('dialog-field');
  const entry = $('dialog-input');
  if (!bound) {
    $('dialog-cancel').addEventListener('click', () => dialog.close('cancel'));
    bound = true;
  }
  $('dialog-title').textContent = title;
  $('dialog-message').textContent = message;
  $('dialog-confirm').textContent = confirm;
  dialog.classList.toggle('danger', danger);
  field.hidden = !input;
  entry.required = Boolean(input);
  if (input) {
    $('dialog-label').textContent = input.label;
    entry.value = input.value || '';
  }
  dialog.returnValue = '';
  dialog.showModal();
  (input ? entry : $('dialog-confirm')).focus();
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => {
      const ok = dialog.returnValue === 'ok';
      if (!input) resolve(ok);
      else resolve(ok && entry.value.trim() ? entry.value.trim() : null);
    }, { once: true });
  });
}
