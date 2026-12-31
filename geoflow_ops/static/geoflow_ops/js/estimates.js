(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const money = value => value.toLocaleString('ko-KR') + '원';
  document.querySelectorAll('form[data-estimate]').forEach(form => {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;
      const submit = form.querySelector('button:not([type=button])');
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        const response = await fetch(location.pathname, {
          method: 'POST', body: new FormData(form), redirect: 'error'
        });
        if (response.status === 403) {
          window.alert('권한이나 로그인 상태를 확인하세요.');
          return;
        }
        const result = await response.json();
        if (response.ok && result.url) {
          location.assign(result.url);
        } else {
          window.alert(result.error || '저장할 수 없습니다.');
        }
      } catch {
        window.alert('저장 결과를 확인할 수 없습니다. 목록에서 먼저 확인하세요.');
      } finally {
        submit.disabled = false;
      }
    });
  });

  document.querySelectorAll('input[name=docs]').forEach(box => {
    const body = box.closest('div').querySelector('textarea');
    function toggle() {
      body.hidden = !box.checked;
      body.required = box.checked;
    }
    box.addEventListener('change', toggle);
    toggle();
  });

  const transfer = byId('transfer');
  if (transfer) {
    const {source, amount} = transfer.elements;
    const rate = byId('rate');
    const basis = () => Number(source.selectedOptions[0].dataset.total);
    function gap() {
      byId('gap').textContent = '기준 금액 대비 ' + money(Number(amount.value) - basis());
    }
    source.addEventListener('change', () => {
      rate.value = 100;
      amount.value = basis();
      gap();
    });
    rate.addEventListener('input', () => {
      amount.value = Math.floor(basis() * Number(rate.value) / 100);
      gap();
    });
    amount.addEventListener('input', () => {
      rate.value = (Number(amount.value) * 100 / basis()).toFixed(4);
      gap();
    });
    gap();
  }

  const sheet = byId('sheet');
  if (!sheet) return;
  const items = byId('items');
  function calculate() {
    let sub = 0;
    for (const row of items.rows) {
      const qty = Math.round(Number(row.querySelector('[name=qty]').value) * 1000);
      const price = Number(row.querySelector('[name=price]').value);
      const amount = Number.isSafeInteger(qty) && Number.isSafeInteger(price)
        ? Number(BigInt(qty) * BigInt(price) / BigInt(1000)) : 0;
      row.cells[4].textContent = amount.toLocaleString('ko-KR');
      sub += amount;
    }
    const vat = sheet.elements.vat.value;
    const tax = vat === 'add' ? Math.floor(sub / 10) : vat === 'in' ? sub - Math.floor((10 * sub + 5) / 11) : 0;
    const total = sub + (vat === 'add' ? tax : 0) + Number(sheet.elements.adjustment.value);
    byId('subtotal').textContent = money(sub);
    byId('tax').textContent = money(tax);
    byId('sum').textContent = money(total);
    const delta = byId('delta');
    if (delta) delta.textContent = '직전 확정본 대비 ' + money(total - Number(delta.dataset.before));
  }

  function add(values = {}) {
    if (items.rows.length >= 200) return;
    const row = items.insertRow();
    for (const [name, label] of Object.entries({item:'항목', unit:'단위', qty:'수량', price:'단가'})) {
      const input = document.createElement('input');
      input.className = 'form-control form-control-sm';
      input.name = name;
      input.required = true;
      input.setAttribute('aria-label', label);
      if (name === 'qty' || name === 'price') {
        input.type = 'number';
        input.min = name === 'qty' ? '0.001' : '0';
        input.step = name === 'qty' ? '0.001' : '1';
        input.classList.add('amount');
      }
      input.value = values[name] ?? (name === 'qty' ? 1 : '');
      row.insertCell().append(input);
    }
    row.insertCell().className = 'amount';
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn btn-sm btn-light';
    remove.textContent = '×';
    remove.setAttribute('aria-label','항목 삭제');
    remove.onclick = () => {
      row.remove();
      if (!items.rows.length) add();
      calculate();
    };
    row.insertCell().append(remove);
  }
  const initial = JSON.parse(byId('initial-rows').textContent);
  (initial || [{}]).forEach(add);
  byId('add-row').onclick = () => { add(); calculate(); };
  sheet.addEventListener('input', calculate);
  calculate();
})();
