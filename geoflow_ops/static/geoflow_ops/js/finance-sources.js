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
  const back = find('[data-back]');
  let generation = 0, changed = false;
  dialog.onclose = () => { generation++; if (changed) location.reload(); };
  find('[data-close]').onclick = () => dialog.close();

  function action(parent, label, callback, style = 'outline-secondary') {
    const button = document.createElement('button');
    button.className = 'btn btn-sm btn-'+style;
    button.textContent = label;
    button.onclick = callback;
    parent.append(button);
    return button;
  }

  function detail(row) {
    reconcile(row, row.querySelector('[data-source-actions] a').href, false);
  }

  function setupCards(form, save) {
    const cards = [...form.querySelectorAll('.choice')];
    const search = form.querySelector('[type=search]');
    const amount = form.elements.amount;
    const unlink = form.elements.unlink;

    const fmt = n => n.toLocaleString('ko-KR')+'원';
    const hint = form.querySelector('[role=status]');
    const all = find('[data-all]');
    let expanded = false;
    const suggested = cards.filter(card => !card.hidden);
    function refresh(reset) {
      if (!amount) return;
      const selected = form.querySelector('[name=candidate]:checked');
      const direct = selected ? selected.value.startsWith('direct:') : !!form.querySelector('[data-version]');
      const rest = BigInt(direct ? form.dataset.directRest : form.dataset.rest);
      form.elements.other_version.value = selected?.dataset.version || '';
      find('[data-balance-label]').textContent = direct ? '직접 연결 잔액' : '청구·지급 배분 잔액';
      const initial = BigInt(selected?.dataset.initial || 0);
      const limit = rest + initial;
      const available = BigInt(selected?.dataset.available || 0);
      const max = available < limit ? available : limit;
      unlink.hidden = !initial;
      amount.disabled = !selected || selected.hasAttribute('data-inactive');
      if (reset) amount.value = selected ? String(initial || (max > 0n ? max : '')) : '';
      const valid = /^\d{1,18}$/.test(amount.value);
      const value = valid ? BigInt(amount.value) : 0n;
      save.disabled = amount.disabled || !valid || value <= 0n || value > max;
      const fill = form.elements.fill_bank;
      fill.disabled = save.disabled || !selected?.dataset.bankTotal || value !== BigInt(selected.dataset.bankTotal);
      fill.closest('label').hidden = fill.disabled;
      if (reset || fill.disabled) fill.checked = false;
      find('[data-balance]').textContent = fmt(valid ? limit-value : rest);
      hint.textContent = !selected ? '연결할 후보를 선택하세요.' :
        amount.disabled ? '기존 연결만 해제할 수 있습니다.' :
        max <= 0n ? '남은 연결 가능 금액이 없습니다.' :
        !valid || !value ? '원 단위 양수를 입력하세요.' :
        value > max ? '최대 '+fmt(max)+'까지 연결할 수 있습니다.' :
        '등록 후 이 건의 연결 가능 잔액 '+fmt(available-value);
    }
    function filter() {
      const normalize = s => s.replace(/[\s,]/g,'').toLowerCase();
      const q = normalize(search.value);
      for (const card of cards) {
        card.hidden = q ? !normalize(card.textContent).includes(q) : !expanded && !suggested.includes(card);
        if (card.hidden) card.querySelector('input').checked = false;
      }
      all.hidden = !!q || suggested.length === cards.length;
      all.textContent = expanded ? '추천만 보기' : '전체 보기';
      find('[data-empty]').hidden = cards.some(card => !card.hidden);
      if (!form.querySelector('[name=candidate]:checked')) refresh(true);
    }
    all.onclick = () => { expanded = !expanded; filter(); };
    search.oninput = filter;
    form.onkeydown = e => {
      if (e.key === 'Enter' && e.target.tagName === 'INPUT') e.preventDefault();
    };
    form.onchange = e => { if (e.target.type === 'radio') refresh(true); };
    if (amount) {
      amount.oninput = () => refresh(false);
      unlink.onclick = () => confirm('선택한 한 건의 연결을 해제할까요?');
    }
    filter();
  }

  async function reconcile(row, href, link = true) {
    const token = ++generation;
    const url = new URL(href);
    url.searchParams.set('popup','1');
    const title = find('#source-title');
    title.textContent = link ? '추천/연결' : '상세';
    tools.replaceChildren();
    back.textContent = '닫기';
    back.onclick = () => dialog.close();
    panel.textContent = '내역을 불러오는 중입니다.';
    if (!dialog.open) dialog.showModal();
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
      const source = row?.querySelector('[data-source-actions]');
      const edit = source?.querySelector('[data-fin-edit]');
      const extra = find('[data-extra]');
      for (const el of source?.querySelectorAll('button,a') || []) {
        if (el === edit || el === source.querySelector('a')) continue;
        action(extra, el.textContent.trim(), () => el.click(),
          el.classList.contains('btn-outline-danger') ? 'outline-danger' : 'outline-secondary');
      }
      extra.hidden = extra.children.length === 1;
      const save = form.elements.amount ? action(tools,'연결 등록',() => form.requestSubmit(),'primary') : null;
      setupCards(form, save);
      function show(linking) {
        title.textContent = linking ? '추천/연결' : form.dataset.kind === 'invoice' ? '세금계산서 상세' : '입출금 상세';
        panel.querySelectorAll('[data-detail]').forEach(el => el.hidden = linking);
        find('[data-link]').hidden = !linking;
        panel.scrollTop = 0;
        tools.replaceChildren();
        back.textContent = linking ? '‹ 상세' : '닫기';
        back.onclick = linking ? () => show(false) : () => dialog.close();
        if (linking) {
          if (save) tools.append(save);
        } else {
          if (edit) action(tools,'수정',() => { dialog.close(); edit.click(); });
          action(tools,'추천/연결',() => show(true),'primary');
        }
      }
      show(link);
      for (const item of panel.querySelectorAll('form')) {
        item.onsubmit = async e => {
          e.preventDefault();
          if (panel.dataset.busy || (item === form && !e.submitter && (!save || save.disabled))) return;
          const data = new FormData(item,e.submitter);
          panel.dataset.busy = '1';
          try {
            const res = await fetch(url, {method:'POST',body:data});
            if (!res.ok || !res.redirected || new URL(res.url).pathname !== url.pathname) {
              alert(res.status===400 ? await res.text() : '연결을 저장할 수 없습니다. 권한과 접속 상태를 확인하세요.');
              return;
            }
            if (data.has('accept_contract') && token === generation) {
              changed = true;
              await reconcile(row,href);
            } else location.reload();
          } catch { alert('저장 결과를 확인하지 못했습니다. 새로고침 후 확인하세요.'); }
          finally { delete panel.dataset.busy; }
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
