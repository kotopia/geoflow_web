(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const items = JSON.parse(get('source-data').textContent);
  const rows = [...get('source-list').rows];
  const filters = [...get('source-types').querySelectorAll('button')];
  const dialog = get('source-dialog');
  const detail = get('source-detail');
  const editor = get('source-editor');
  const removal = get('source-delete');
  const name = kind => kind === 'account' ? '계좌' : '법인카드';
  let filter = '', current, expiry;
  function refresh() {
    const term = get('source-search').value.trim().toLowerCase();
    const state = get('source-state').value;
    const counts = {'':0, card:0, account:0};
    items.forEach((item, i) => {
      const match = (!state || state === String(Number(item.active))) &&
        [item.label, item.name, item.bank, item.number, item.owner, item.settlement_label]
          .join(' ').toLowerCase().includes(term);
      if (match) {
        counts['']++;
        counts[item.kind]++;
      }
      rows[i].hidden = !match || (filter && item.kind !== filter);
    });
    filters.forEach(button => {
      const selected = button.dataset.kind === filter;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-pressed', String(selected));
      button.querySelector('small').textContent = counts[button.dataset.kind];
    });
    get('source-count').textContent = counts[filter] ? '총 ' + counts[filter] + '건' : '표시할 계좌·카드가 없습니다.';
  }
  filters.forEach(button => button.onclick = () => { filter = button.dataset.kind; refresh(); });
  get('source-search').oninput = refresh;
  get('source-state').onchange = refresh;
  refresh();

  function clearNumber() {
    clearTimeout(expiry);
    get('source-fields').replaceChildren();
    if (editor) {
      editor.elements.account_number.value = '';
      editor.elements.card_number.value = '';
    }
  }
  function show(section, title) {
    clearNumber();
    for (const panel of [detail, editor, removal]) if (panel) panel.hidden = section !== panel;
    get('source-title').textContent = title;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }
  function field(key, value) {
    const dt = document.createElement('dt');
    const dd = document.createElement('dd');
    dt.textContent = key;
    dd.textContent = value || '—';
    get('source-fields').append(dt, dd);
    return dd;
  }
  function reveal(cell, item, row) {
    const button = document.createElement('button');
    button.className = 'btn btn-link btn-sm py-0';
    button.textContent = '전체 보기';
    cell.append(button);
    function hide() {
      cell.replaceChildren(item.number, button);
      button.textContent = '전체 보기';
      clearTimeout(expiry);
    }
    button.onclick = async () => {
      if (button.textContent === '숨기기') return hide();
      button.disabled = true;
      try {
        const response = await fetch(row.dataset.url, {method:'POST', cache:'no-store',
          headers:{'X-CSRFToken':editor.elements.csrfmiddlewaretoken.value}});
        if (!response.ok) throw Error();
        const {number} = await response.json();
        if (!dialog.open || !cell.isConnected) return;
        cell.replaceChildren(number, button);
        button.textContent = '숨기기';
        expiry = setTimeout(hide, 15000);
      } catch {
        button.textContent = '조회 실패 · 다시 시도';
      } finally { button.disabled = false; }
    };
  }
  function openDetail(index) {
    current = items[index];
    const card = current.kind === 'card';
    const row = rows[index];
    show(detail, name(current.kind) + ' 상세');
    const heading = row.cells[0].firstElementChild.cloneNode(true);
    heading.classList.add('me-auto');
    get('source-hero').replaceChildren(heading, row.cells[6].firstElementChild.cloneNode(true));
    field('귀속회사', current.org_unit_name);
    field(card ? '카드사' : '은행', current.bank);
    field(card ? '카드명' : '계좌명', current.name);
    const cell = field(card ? '카드번호' : '계좌번호', current.number);
    if (editor && current.number && (!card || (current.has_number && dialog.dataset.canReveal === '1'))) {
      reveal(cell, current, row);
    }
    field(card ? '담당자' : '예금주', current.owner);
    field(card ? '결제계좌' : '통화', card ? current.settlement_label : current.currency);
    field('메모', current.memo);
    detail.querySelectorAll('[data-file]').forEach(el => el.hidden = Number(el.dataset.file) !== index);
    if (removal) removal.action = row.dataset.delete;
  }
  rows.forEach((row, i) => {
    row.onclick = () => openDetail(i);
    row.onkeydown = e => { if (e.key === 'Enter') openDetail(i); };
  });
  dialog.querySelectorAll('[data-close]').forEach(button => button.onclick = () => dialog.close());
  dialog.onclose = clearNumber;
  if (!editor) return;

  const fields = editor.elements;
  function settlementOptions() {
    const select = fields.settlement_account_id;
    select.replaceChildren(new Option('미지정', ''));
    for (const a of items) {
      if (a.kind !== 'account' || a.org_unit_id !== fields.my_org_unit_id.value) continue;
      const selected = current?.settlement_account === a.id;
      if (a.active || selected) select.add(new Option([a.label, a.number].filter(Boolean).join(' · '), a.id, false, selected));
    }
    if (current?.settlement_account && current.org_unit_id === fields.my_org_unit_id.value && !select.value) {
      select.add(new Option('연결 확인 필요', current.settlement_account, false, true));
    }
  }
  function choose(kind) {
    const card = kind === 'card';
    editor.action = editor.dataset[kind];
    editor.querySelectorAll('[data-kind]').forEach(button => {
      button.classList.toggle('active', button.dataset.kind === kind);
      button.setAttribute('aria-pressed', String(button.dataset.kind === kind));
    });
    get('bank-label').textContent = card ? '카드사' : '은행';
    get('name-label').textContent = card ? '카드명' : '계좌명';
    get('bank-field').name = card ? 'issuer' : 'bank_name';
    get('name-field').name = card ? 'card_name' : 'account_name';
    fields.display_alias.placeholder = card ? '현장 경비 카드' : '주거래 통장';
    for (const key of ['holder','currency','account_number','custodian','settlement_account_id','card_number']) {
      const hidden = card === ['holder','currency','account_number'].includes(key);
      fields[key].disabled = hidden;
      fields[key].closest('label').hidden = hidden;
    }
    if (card) settlementOptions();
  }
  function edit(item) {
    current = item;
    editor.reset();
    show(editor, item ? name(item.kind) + ' 수정' : '계좌·카드 추가');
    get('choose-kind').hidden = !!item;
    get('form-error').textContent = '';
    get('source-submit').textContent = item ? '변경사항 저장' : '등록';
    fields.record_id.value = item?.id || '';
    fields.my_org_unit_id.value = item?.org_unit_id || editor.dataset.org || '';
    get('number-hint').hidden = !item?.number;
    if (item) {
      for (const key of ['display_alias','holder','currency','custodian','memo']) fields[key].value = item[key] || '';
      get('bank-field').value = item.bank;
      get('name-field').value = item.name;
      fields.active.value = item.active ? '1' : '0';
      get('number-hint').textContent = '기존 번호 ' + item.number + ' · 비워 두면 유지됩니다.';
    }
    choose(item?.kind || filter || 'account');
  }
  fields.my_org_unit_id.onchange = settlementOptions;
  editor.querySelectorAll('[data-kind]').forEach(button => button.onclick = () => choose(button.dataset.kind));
  get('source-add').onclick = () => edit(null);
  get('source-edit').onclick = () => edit(current);
  get('source-remove').onclick = () => {
    get('delete-label').textContent = current.label;
    show(removal, name(current.kind) + ' 삭제');
  };
  dialog.querySelectorAll('[data-cancel]').forEach(button => button.onclick = () => {
    if (current) openDetail(items.indexOf(current));
    else dialog.close();
  });
  editor.onsubmit = event => {
    const digits = fields.card_number.disabled ? '' : fields.card_number.value.trim().replace(/[- ]/g, '');
    if (digits && !/^(?:[0-9]{4}|[0-9]{12,19})$/.test(digits)) {
      event.preventDefault();
      get('form-error').textContent = '카드번호 전체 또는 끝 4자리를 확인하세요.';
      fields.card_number.focus();
      return;
    }
    if (current?.has_number && digits.length === 4 &&
        !confirm('끝 4자리로 교체하면 저장된 전체 카드번호가 삭제됩니다. 교체하시겠습니까?')) {
      event.preventDefault();
    }
  };
})();
