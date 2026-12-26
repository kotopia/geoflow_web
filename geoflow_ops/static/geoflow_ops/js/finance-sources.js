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
  let restoreEditor = () => {};
  dialog.onclose = () => { restoreEditor(); generation++; if (changed) location.reload(); };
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
      const sync = form.querySelector('[data-sync]');
      if (reset) {
        const template = selected?.closest('.choice').querySelector('template');
        sync.replaceChildren();
        if (template && !amount.disabled) sync.append(template.content.cloneNode(true));
        sync.hidden = !sync.childElementCount;
      }
      const unresolved = [...sync.querySelectorAll('select')].some(el => !el.value);
      save.disabled ||= unresolved;
      find('[data-balance]').textContent = fmt(valid ? limit-value : rest);
      hint.textContent = !selected ? '연결할 후보를 선택하세요.' :
        amount.disabled ? '기존 연결만 해제할 수 있습니다.' :
        max <= 0n ? '남은 연결 가능 금액이 없습니다.' :
        !valid || !value ? '원 단위 양수를 입력하세요.' :
        value > max ? '최대 '+fmt(max)+'까지 연결할 수 있습니다.' :
        unresolved ? '서로 다른 항목의 적용 기준을 선택하세요.' :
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
    form.onchange = e => { refresh(e.target.type === 'radio'); };
    if (amount) {
      amount.oninput = () => refresh(false);
      unlink.onclick = () => confirm('선택한 한 건의 연결을 해제할까요?');
    }
    filter();
  }

  async function reconcile(row, href, link = true) {
    restoreEditor();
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
      panel.dispatchEvent(new CustomEvent('cs-summary',{bubbles:true}));
      const source = row?.querySelector('[data-source-actions]');
      const edit = source?.querySelector('[data-fin-edit]');
      const remove = source?.querySelector('.btn-outline-danger');
      const extra = find('[data-extra]');
      for (const el of source?.querySelectorAll('button,a') || []) {
        if (el === remove || el === edit || el === source.querySelector('a')) continue;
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
          if (remove) action(tools,'삭제',() => remove.click(),'outline-danger');
          if (edit) action(tools,'수정',() => startEdit());
          action(tools,'추천/연결',() => show(true),'primary');
        }
      }
      function startEdit() {
        const editor = find('[data-editor]');
        const locked = editor.hasAttribute('data-locked');
        const invoice = form.dataset.kind === 'invoice';
        const values = JSON.parse(find('#source-editor-data').textContent);
        const fields = document.querySelector(edit.dataset.target).querySelector('form');
        const parent = fields.parentElement;
        const grid = fields.querySelector('.modal-body > .row');
        const original = [...grid.children];
        const {hydrate, initChoice, destroyChoice} = window.financeSourceEditor;
        hydrate(fields, form.dataset.kind, values);
        const control = name => fields.elements.namedItem(name);
        const group = name => original.find(el => el.contains(control(name)));
        const heading = find('[data-heading]'), flow = find('[data-flow]');
        const oldHeading = heading.cloneNode(true), oldFlow = flow.cloneNode(true);
        function preview() {
          const type = control(direction);
          const originalIncoming = heading.dataset.targetKind === 'claim';
          const incoming = type.value === values.type ? originalIncoming : !originalIncoming;
          const red = invoice ? !incoming : incoming;
          const badge = heading.querySelector('.badge');
          badge.textContent = type.selectedOptions[0]?.textContent || '구분 선택';
          badge.className = 'badge bg-opacity-10 ' + (red ? 'bg-danger text-danger' : 'bg-primary text-primary');
          const date = control(invoice ? 'written_date' : 'transaction_date').value;
          const company = control('my_org_unit_id').selectedOptions[0]?.textContent;
          heading.querySelector('[data-meta]').textContent = (date || '날짜 미지정') + '　·　' + (company || '회사 미지정');
          const partner = control('partner_id');
          if (invoice) {
            heading.querySelector('[data-tax]').textContent = (control('supply_amount').value || '0') + '원 / ' +
              (control('vat_amount').value || '0') + '원';
          } else heading.querySelector('.text-break strong').textContent = partner.value ?
            partner.selectedOptions[0].textContent : '거래처 미지정';
          const total = heading.querySelector('[data-hero]');
          total.className = 'ms-auto ' + (!invoice && incoming ? 'text-danger' : 'text-primary');
          total.textContent = (control(invoice ? 'total_amount' : 'amount').value || '0') + '원';
          const stages = flow.querySelectorAll('b');
          stages[0].firstChild.textContent = incoming ? '청구' : '지급';
          stages[2].firstChild.textContent = incoming ? '입금' : '출금';
          stages[invoice ? 1 : 2].querySelector('small').textContent = total.textContent;
        }
        const pairs = [];
        const disabled = [];
        const note = find('[data-edit-note]');
        restoreEditor = () => {
          fields.querySelectorAll('.js-fin-contract,.js-fin-partner').forEach(destroyChoice);
          fields.removeEventListener('input', preview);
          fields.removeEventListener('change', preview);
          heading.replaceWith(oldHeading);
          flow.replaceWith(oldFlow);
          for (const el of disabled) el.disabled = false;
          for (const undo of pairs) undo();
          grid.replaceChildren(...original);
          parent.append(fields);
          fields.afterSave = null;
          editor.hidden = note.hidden = true;
          restoreEditor = () => {};
        };
        function pair(first, second, label) {
          const box = group(first), other = group(second), el = control(second);
          const caption = box.querySelector('label'), old = caption.textContent;
          control(first).setAttribute('aria-label', old);
          el.setAttribute('aria-label', other.querySelector('label').textContent);
          box.classList.add('edit-pair');
          caption.textContent = label;
          box.append(el);
          pairs.push(() => {
            other.append(el);
            caption.textContent = old;
            box.classList.remove('edit-pair');
          });
        }
        const direction = invoice ? 'invoice_type' : 'transaction_type';
        const main = [direction, invoice ? 'contract_id' : 'attribution', 'partner_id',
          ...(invoice ? ['supply_amount','total_amount'] : ['category_code','description','account_id','amount']),
          'memo'].map(group);
        const secondary = original.filter(el => !main.includes(el) && el !== group('my_org_unit_id') &&
          (!invoice || el !== group('vat_amount')));
        pair(direction, 'my_org_unit_id', '구분 / 귀속회사');
        if (invoice) pair('supply_amount','vat_amount','공급가액 / 세액');
        const more = document.createElement('details');
        more.innerHTML = '<summary>추가 정보 및 증빙</summary><div class="row"></div>';
        more.lastChild.append(...secondary);
        grid.replaceChildren(...main,more);
        editor.append(fields);
        panel.querySelectorAll('[data-detail]').forEach(el => el.hidden = true);
        editor.hidden = false;
        note.hidden = !locked;
        if (locked) {
          for (const name of [direction,'my_org_unit_id','account_id','contract_id','attribution',
                             'supply_amount','vat_amount','total_amount','amount']) {
            const el = control(name);
            if (el && !el.disabled) { el.disabled = true; disabled.push(el); }
          }
        }
        for (const el of fields.querySelectorAll('.js-fin-contract,.js-fin-partner')) {
          if (!el.disabled) initChoice(el, el.name === 'partner_id' ? 'partner' : 'contract');
        }
        fields.addEventListener('input', preview);
        fields.addEventListener('change', preview);
        fields.afterSave = {
          version: form.elements.version.value, disabled,
          done: () => {
            if (generation !== token || !fields.closest('[data-editor]')) return location.reload();
            changed = true;
            reconcile(row,href,false);
          }
        };
        title.textContent = invoice ? '세금계산서 수정' : '입출금 수정';
        back.textContent = '취소';
        back.onclick = () => { restoreEditor(); show(false); };
        tools.replaceChildren();
        action(tools,'변경사항 저장',() => fields.requestSubmit(),'primary');
        panel.scrollTop = 0;

      }
      const candidateButton = find('[data-open-links]');
      if (candidateButton) candidateButton.onclick = () => show(true);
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
    } catch { if (token === generation) { restoreEditor(); panel.textContent = '연결 내역을 불러오지 못했습니다. 다시 시도하세요.'; } }
  }

  for (const form of document.querySelectorAll('#invoiceModal form,#transactionModal form')) {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (form.dataset.saving) return;
      form.dataset.saving = '1';
      const data = new FormData(form,event.submitter);
      const inline = form.afterSave;
      if (inline) {
        data.set('edit_version', inline.version);
        for (const field of inline.disabled) data.set(field.name,field.value);
      }
      try {
        const response = await fetch(form.action, {
          method:'POST', body:data, headers:{Accept:'application/json'}
        });
        if (!response.ok || response.redirected) {
          alert(response.status===400 ? await response.text() : '저장할 수 없습니다. 권한과 접속 상태를 확인하세요.');
          return;
        }
        const saved = await response.json();
        if (inline) return inline.done();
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
  const open = new URL(location.href).searchParams.get('settle_source');
  if (open && /^[a-f0-9-]{36}$/.test(open)) {
    const path = filters.dataset.csRoute.replace('00000000-0000-0000-0000-000000000000',open);
    reconcile(null,new URL(path, location.origin).href,false);
  }
  for (const row of document.querySelectorAll('[data-source-row]')) {
    row.onclick = event => {
      if (event.target.closest('[data-detail-open]') ||
                 (!event.target.closest('a,button,form,input,select,textarea,label') && !getSelection().toString())) {
        detail(row);
      }
    };
    row.onkeydown = e => { if (e.target===row && e.key==='Enter') detail(row); };
  }
})();
