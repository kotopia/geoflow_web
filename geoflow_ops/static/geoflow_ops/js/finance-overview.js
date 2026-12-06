(() => {
  const one = (s, root=document) => root.querySelector(s);
  const query = new URLSearchParams(location.search);
  const search = one('[data-fin-search]');
  search?.addEventListener('input', () => {
    for (const row of one('[data-fin-contracts]').rows) {
      row.hidden = !row.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
    }
  });

  function item(parent, tag, value) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }
  function pair(list, label, value) {
    item(list, 'dt', label);
    item(list, 'dd', value || '—');
  }
  const drawer = one('.fin-drawer');
  function inspect(row) {
    const list = one('dl', drawer), actions = one('[data-actions]', drawer);
    list.replaceChildren();
    actions.replaceChildren();
    const heads = row.closest('table').tHead.rows[0].cells;
    for (const cell of row.cells) {
      const label = heads[cell.cellIndex]?.innerText.trim();
      if (!label || one('input[type=checkbox]', cell)) continue;
      const value = one('textarea,input[name=memo]', cell)?.value ?? cell.innerText.trim();
      pair(list, label, value);
    }
    for (const source of row.querySelectorAll('a[href],button[data-fin-edit]')) {
      const btn = item(actions, 'button', source.innerText.trim() || '상세 보기');
      btn.className = 'btn btn-outline-primary btn-sm';
      btn.onclick = () => { drawer.close(); source.click(); };
    }
    drawer.showModal();
  }
  for (const row of document.querySelectorAll('[data-fin-row]')) {
    row.addEventListener('click', event => {
      if (!event.target.closest('a,button,form,label,input,select,textarea,summary,details') && !getSelection().toString()) inspect(row);
    });
    row.addEventListener('keydown', event => {
      if (event.target === row && event.key === 'Enter') inspect(row);
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    if (query.get('import') === '1') one('[data-fin-import-open]')?.click();
    const pay = one('#paymentModal select[name=contract_id]');
    const cid = query.get('contract');
    if (cid && pay && Array.from(pay.options).some(o => o.value === cid)) {
      one('[data-fin-create][data-target="#paymentModal"]')?.click();
      pay.value = cid;
      pay.dispatchEvent(new Event('change', {bubbles:true}));
    }
    const form = one('[data-claim-form]'), preview = one('[data-claim-preview]');
    if (!form || !preview) return;
    function refresh() {
      preview.replaceChildren();
      const fields = {contract_id:'사업명',partner_id:'청구처',claim_type:'청구구분',installment:'기성 회차',
        claim_date:'청구일',expected_receipt_date:'입금 예정일',supply_amount:'공급가액',vat_amount:'부가세',total_amount:'합계',memo:'비고'};
      for (const [name, label] of Object.entries(fields)) {
        const el = form.elements[name];
        if (!el || (name === 'installment' && el.disabled)) continue;
        pair(preview,label,el.disabled ? '미정' : el.selectedOptions?.[0]?.text || el.value);
      }
    }
    for (const event of ['input','change']) form.addEventListener(event, () => requestAnimationFrame(refresh));
    refresh();
  });

  const plan = one('[data-plan]');
  if (!plan) return;
  const workers = one('[data-workers]');
  const append = (target,id) => target.append(one(id).content.cloneNode(true));
  const addLine = worker => append(one('[data-lines]',worker),'#allocation');
  function addWorker() {
    append(workers,'#worker');
    addLine(workers.lastElementChild);
  }
  function calculate() {
    const people = new Set(), totals = new Map();
    const month = one('[data-month]').value;
    let valid = Boolean(month);
    for (const worker of workers.children) {
      const name = one('[data-person]',worker).value.trim().toLowerCase();
      const cap = one('[data-cap]',worker), rate = one('[data-rate]',worker);
      let days = 0;
      for (const line of one('[data-lines]',worker).children) {
        const select = one('select',line), input = one('input',line);
        days += Number(input.value);
        if (!input.validity.valid) valid = false;
        const key = select.value;
        const row = totals.get(key) || {name:select.selectedOptions[0].text, amount:0};
        row.amount += Number(input.value)*Number(rate.value);
        totals.set(key,row);
      }
      const error = !name || !Number(cap.value) || !Number(rate.value) ? '직원과 근무일·단가를 입력하세요' :
        people.has(name) ? '같은 직원의 계약을 한 곳에 입력하세요' :
        !cap.validity.valid || !rate.validity.valid || days > Number(cap.value) ? '근무일 초과 또는 단가 오류' : '';
      if (error) valid = false;
      people.add(name);
      one('output',worker).textContent = error || ('배부 '+days+'일 · 남은 근무일 '+(cap.value-days)+'일');
    }
    const result = one('[data-result]');
    result.replaceChildren();
    if (!valid) return item(result,'small','입력값을 확인하면 계약별 배부액이 표시됩니다. 투입일은 0.5일 단위입니다.');
    item(result,'strong',month+' 계약별 배부액');
    for (const row of totals.values()) item(result,'div',row.name+' · '+row.amount.toLocaleString('ko-KR')+'원').className='fin-line';
  }
  plan.addEventListener('click', e => {
    const worker = e.target.closest('article');
    if (e.target.matches('[data-new]')) addWorker();
    if (e.target.matches('[data-add]')) addLine(worker);
    if (e.target.matches('[data-delete]')) worker.remove();
    if (e.target.matches('[data-remove]')) e.target.parentElement.remove();
    calculate();
  });
  plan.addEventListener('input',calculate);
  addWorker();
  calculate();
})();
