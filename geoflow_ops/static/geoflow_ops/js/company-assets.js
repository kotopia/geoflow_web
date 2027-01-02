(() => {
  'use strict';
  const root = document.getElementById('asset-register');
  const rows = [...root.querySelectorAll('tr[data-kind]')];
  const buttons = root.querySelectorAll('[data-filter]');
  const unit = document.getElementById('asset-unit');
  const status = document.getElementById('asset-status');
  const search = document.getElementById('asset-query');
  const add = document.getElementById('asset-add');
  const normalize = text => text.toLowerCase().replace(/\s/g, '');
  let filter = 'all';

  function render() {
    const counts = {all: 0, equipment: 0, vehicle: 0, due: 0};
    const query = normalize(search.value);
    for (const row of rows) {
      const data = row.dataset;
      const match = (!unit.value || data.unit === unit.value) &&
        (!status.value || data.status === status.value) && normalize(row.textContent).includes(query);
      if (match) {
        counts.all++;
        counts[data.kind]++;
        if (data.due === '1') counts.due++;
      }
      row.hidden = !match || !(filter === 'all' || data.kind === filter || (filter === 'due' && data.due === '1'));
    }
    for (const button of buttons) {
      const key = button.dataset.filter;
      const count = button.querySelector('strong');
      if (count) count.textContent = counts[key] + '대';
      button.classList.toggle(count ? 'border-primary' : 'active', key === filter);
      button.setAttribute('aria-pressed', String(key === filter));
    }
    document.getElementById('asset-count').textContent = '총 ' + counts[filter] + '대';
    document.getElementById('asset-empty').hidden = counts[filter] !== 0;
    if (add) {
      const path = unit.selectedOptions[0].dataset.url || '';
      add.href = path + '?section=assets&new=1&kind=' + (filter === 'vehicle' ? 'vehicle' : 'equipment');
    }
  }
  for (const row of rows) row.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.target === row) row.querySelector('a').click();
  });
  for (const row of rows) row.addEventListener('click', event => {
    if (!event.target.closest('a')) row.querySelector('a').click();
  });
  for (const button of buttons) button.addEventListener('click', () => {
    filter = button.dataset.filter;
    render();
  });
  for (const el of [unit, status, search]) el.addEventListener('input', render);
  document.getElementById('asset-reset').addEventListener('click', () => {
    filter = 'all';
    unit.value = status.value = search.value = '';
    render();
  });
  render();

  const dialog = document.getElementById('asset-dialog');
  if (!dialog) return;
  const kind = dialog.querySelector('[name=kind]');
  function changeKind() {
    const vehicle = kind.value === 'vehicle';
    for (const name of ['model', 'specification', 'grade', 'verified_on', 'verification_until',
                        'model_year', 'inspection_until', 'insurance_until']) {
      const field = dialog.querySelector('[data-field="' + name + '"]');
      field.hidden = vehicle !== ['model_year', 'inspection_until', 'insurance_until'].includes(name);
      field.querySelector('input').disabled = field.hidden;
    }
    dialog.querySelector('[data-field=name] span').textContent = vehicle ? '차량명' : '장비명';
    dialog.querySelector('[data-field=identifier] span').textContent = vehicle ? '차량번호' : '제조번호';
  }
  kind.addEventListener('change', changeKind);
  changeKind();
  dialog.addEventListener('cancel', () => dialog.querySelector('.btn-close').click());
  dialog.showModal();
})();
