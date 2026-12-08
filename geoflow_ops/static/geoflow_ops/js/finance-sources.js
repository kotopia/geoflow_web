(() => {
  const filters = document.getElementById('source-filters');
  const {year, month, direction} = filters.elements;
  const submit = () => filters.requestSubmit();
  filters.addEventListener('change', event => {
    if (event.target.matches('select')) submit();
  });
  for (const button of filters.querySelectorAll('[data-direction]')) {
    button.classList.toggle('active', direction.value === button.dataset.direction);
    button.onclick = () => { direction.value = button.dataset.direction; submit(); };
  }
  for (const button of filters.querySelectorAll('[data-unit]')) {
    button.onclick = () => {
      month.value = button.dataset.unit === 'year' ? '' : month.value || String(new Date().getMonth()+1);
      submit();
    };
  }
  for (const button of filters.querySelectorAll('[data-step]')) {
    button.onclick = () => {
      const step = Number(button.dataset.step);
      const next = new Date(Number(year.value), month.value ? Number(month.value)-1+step : 12*step, 1);
      const y = next.getFullYear();
      if (y < 1000 || y > 9999) return;
      if (![...year.options].some(o => Number(o.value) === y)) year.add(new Option(y+'년', y));
      year.value = String(y);
      if (month.value) month.value = String(next.getMonth()+1);
      submit();
    };
  }
  document.getElementById('source-size').onchange = e => {
    const url = new URL(location.href);
    url.searchParams.set('size', e.target.value);
    url.searchParams.delete('page');
    location.assign(url);
  };

  const dialog = document.getElementById('source-detail');
  const find = selector => dialog.querySelector(selector);
  const panel = find('[data-reconcile]');
  const tools = find('[data-tools]');
  const list = find('dl');
  let generation = 0, changed = false;
  dialog.onclose = () => { generation++; if (changed) location.reload(); };
  dialog.querySelectorAll('[data-close]').forEach(b => b.onclick = () => dialog.close());
  function action(label, callback, style = 'outline-secondary') {
    const button = document.createElement('button');
    button.className = 'btn btn-sm btn-'+style;
    button.textContent = label;
    button.onclick = callback;
    tools.append(button);
  }
  function pair(key, value) {
    const dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.className = 'col-3 text-muted'; dd.className = 'col-9 text-break';
    dt.textContent = key; dd.textContent = value || '—';
    list.append(dt, dd);
  }
  function showFlow(incoming, invoice) {
    const flow = find('[data-flow]');
    flow.replaceChildren();
    [incoming?'청구':'지급','세금계산서',incoming?'입금':'출금'].forEach((label,i) => {
      if (i) flow.append('→');
      const step = document.createElement('b');
      step.textContent = label;
      if (i === (invoice ? 1 : 2)) step.className = 'current';
      flow.append(step);
    });
  }
  function detail(row) {
    generation++;
    const d = row.dataset, invoice = d.sourceRow === 'invoice', incoming = d.in === '1';
    const source = row.querySelector('[data-source-actions]');
    dialog.classList.remove('linking');
    find('#source-title').textContent = invoice ? '세금계산서 상세' : '입출금 상세';
    find('[data-name]').hidden = find('[data-amount]').hidden = false;
    find('[data-name]').textContent = d.name;
    const amount = find('[data-amount]');
    amount.textContent = d.amount+'원';
    amount.className = 'ms-auto h3 mb-0 '+(incoming ? 'text-primary' : 'text-danger');
    showFlow(incoming, invoice);
    panel.hidden = true; list.hidden = false;
    list.replaceChildren(); tools.replaceChildren();
    const heads = row.closest('table').tHead.rows[0].cells;
    for (const cell of row.cells) {
      if (cell.querySelector('[type=checkbox]')) continue;
      pair(heads[cell.cellIndex].textContent, cell.querySelector('textarea')?.value ?? cell.innerText.trim());
    }
    if (invoice) pair('메모', d.note);
    if (d.raw) pair('발급 원문', d.raw);
    for (const el of source.querySelectorAll('button,a')) {
      if (el === source.querySelector('a')) continue;
      action(el.textContent.trim(), () => {
        if (el.hasAttribute('data-fin-edit')) dialog.close();
        el.click();
      }, el.classList.contains('btn-outline-danger')?'outline-danger':'outline-secondary');
    }
    action('추천/연결', () => reconcile(row, source.querySelector('a').href), 'primary');
    if (!dialog.open) dialog.showModal();
  }

  async function reconcile(row, href) {
    const token = ++generation;
    const url = new URL(href);
    url.searchParams.set('popup','1');
    dialog.classList.add('linking');
    find('#source-title').textContent = '추천/연결';
    list.hidden = true; panel.hidden = false; panel.textContent = '연결 내역을 불러오는 중입니다.';
    tools.replaceChildren();
    if (row) action('상세로', () => detail(row));
    try {
      const response = await fetch(url);
      if (!response.ok || response.redirected) throw Error();
      const body = await response.text();
      if (token !== generation) return;
      const fragment = document.createElement('template');
      fragment.innerHTML = body;
      const form = fragment.content.querySelector('#allocation-form');
      if (!form) throw Error();
      panel.replaceChildren(fragment.content);
      panel.querySelector('[data-list-return]').remove();
      panel.querySelectorAll('a').forEach(a => {
        a.onclick = e => { e.preventDefault(); reconcile(row, a.href); };
      });
      const nested = row && form.dataset.kind !== row.dataset.sourceRow;
      showFlow(form.dataset.target === 'claim', form.dataset.kind === 'invoice');
      find('[data-name]').hidden = find('[data-amount]').hidden = Boolean(nested || !row);
      if (nested) action('입출금 연결로', () => reconcile(row, row.querySelector('[data-source-actions] a').href));
      form.querySelector('#find-target').oninput = e => {
        for (const tr of form.querySelectorAll('tbody tr')) tr.hidden = !tr.textContent.includes(e.target.value.trim());
      };
      const output = form.querySelector('#unassigned');
      if (!output) return;
      const inputs = [...form.querySelectorAll('[data-allocation]')];
      const value = field => /^\d+$/.test(field.value) ? BigInt(field.value) : 0n;
      const left = () => inputs.reduce((n,field) => n-value(field), BigInt(output.dataset.total));
      const fmt = n => n.toLocaleString('ko-KR')+'원';
      function refresh() {
        output.textContent = '미배분 '+fmt(left());
        for (const field of inputs) {
          const balance = BigInt(field.dataset.available)-value(field);
          const label = form.dataset.kind === 'invoice' ? '미배분 잔액' : form.dataset.target === 'claim' ? '미수금' : '미지급금';
          field.closest('td').querySelector('[data-remaining]').textContent = field.value ? label+' '+fmt(balance) : '';
          field.setCustomValidity(value(field)>0n && (balance<0n || left()<0n) ? '배분 가능 금액을 초과했습니다.' : '');
        }
      }
      form.oninput = refresh;
      for (const button of form.querySelectorAll('[data-fill]')) {
        button.hidden = false;
        button.onclick = () => {
          const field = button.closest('td').querySelector('input');
          const available = BigInt(field.dataset.available), rest = left()+value(field);
          if (rest > 0n && available > 0n) field.value = String(rest < available ? rest : available);
          refresh();
        };
      }
      refresh();
      for (const item of panel.querySelectorAll('form')) {
        item.onsubmit = async e => {
          e.preventDefault();
          if (item.dataset.busy) return;
          const data = new FormData(item,e.submitter);
          inputs.forEach(input => { if (!input.value) data.delete(input.name); });
          item.dataset.busy = '1';
          try {
            const res = await fetch(url, {method:'POST',body:data});
            if (!res.ok || !res.redirected || new URL(res.url).pathname !== url.pathname) {
              alert(res.status===400 ? await res.text() : '연결을 저장할 수 없습니다. 권한과 접속 상태를 확인하세요.');
              return;
            }
            if (data.has('accept_contract')) {
              changed = true;
              await reconcile(row,href);
            } else location.reload();
          } catch { alert('저장 결과를 확인하지 못했습니다. 새로고침 후 확인하세요.'); }
          finally { delete item.dataset.busy; }
        };
      }
    } catch { if (token === generation) panel.textContent = '연결 내역을 불러오지 못했습니다. 다시 시도하세요.'; }
  }

  for (const form of document.querySelectorAll('#invoiceModal form,#transactionModal form')) {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (form.dataset.saving) return;
      form.dataset.saving = '1';
      const data = new FormData(form,event.submitter);
      try {
        const response = await fetch(form.action, {
          method:'POST', body:data, headers:{Accept:'application/json'}
        });
        if (!response.ok || response.redirected) {
          alert(response.status===400 ? await response.text() : '저장할 수 없습니다. 권한과 접속 상태를 확인하세요.');
          return;
        }
        const saved = await response.json();
        if (!data.has('connect')) { location.reload(); return; }
        changed = true;
        const modal = form.closest('.modal');
        modal.addEventListener('hidden.bs.modal', () => {
          find('[data-flow]').replaceChildren();
          find('[data-name]').hidden = find('[data-amount]').hidden = true;
          dialog.showModal();
          reconcile(null, new URL(saved.url,location.origin).href);
        },{once:true});
        bootstrap.Modal.getInstance(modal).hide();
      } catch { alert('저장 결과를 확인하지 못했습니다. 새로고침 후 확인하세요.'); }
      finally { delete form.dataset.saving; }
    });
  }
  for (const row of document.querySelectorAll('[data-source-row]')) {
    row.onclick = event => {
      const select = event.target.closest('[data-field]');
      if (select) {
        const edit = row.querySelector('[data-fin-edit]');
        const modal = document.querySelector(edit.dataset.target);
        modal.addEventListener('shown.bs.modal', () => {
          const field = modal.querySelector('[name="'+select.dataset.field+'"]');
          if (field?._finChoice) field._finChoice.showDropdown();
          else field?.focus();
        }, {once:true});
        edit.click();
      } else if (event.target.closest('[data-detail-open]') ||
                 (!event.target.closest('a,button,form,input,select,textarea,label') && !getSelection().toString())) {
        detail(row);
      }
    };
    row.onkeydown = e => { if (e.target===row && e.key==='Enter') detail(row); };
  }
})();
