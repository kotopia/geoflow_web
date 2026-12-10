// 거래처 연결과 은행 원문은 순위에만 사용한다. 후보를 선택할 때만 계약 ID를 변경한다.
(() => {
  const normalize = value => (value || '').toLowerCase()
    .replace(/주식회사|㈜|\(\s*주\s*\)|[^가-힣a-z0-9]/g, '')
    .replace(/한국전력(?:공사)?/g, '한전');
  const candidates = Array.from(document.querySelectorAll('#finance-contract-list option:not([data-id="office"])'),
    option => ({...option.dataset, label:option.value, title:normalize(option.value), client:normalize(option.dataset.clientName)}));
  const accounts = new Map(Array.from(document.querySelectorAll('[name=default_account_id] option'), o => [o.value, o.dataset.org]));
  function similarity(a, b) {
    if (Math.min(a.length, b.length) < 2) return 0;
    if (a === b) return 100;
    if (a.includes(b) || b.includes(a)) return 65 + 30 * Math.min(a.length,b.length) / Math.max(a.length,b.length);
    let overlap = 0;
    for (let i = 1; i < a.length; i++) if (b.includes(a.slice(i-1,i+1))) overlap++;
    return 60 * overlap / (a.length - 1);
  }
  function rank(row, query) {
    const partner = row.querySelector('.row-partner-label');
    const id = row.querySelector('.row-partner-id').value;
    const names = [partner.value, partner.dataset.sourceName, row.dataset.description].map(normalize).filter(Boolean);
    const org = accounts.get(row.dataset.account);
    const fallback = document.querySelector('[name=fallback_org]')?.value;
    return candidates.filter(c => (!org || !c.org || org === c.org) &&
        (!query || c.title.includes(query) || c.client.includes(query)))
      .map(c => {
        const score = (id && id === c.clientId ? 500 : 0) +
          Math.max(0, ...names.map(name => similarity(name, c.client))) +
          Math.max(0, ...names.map(name => similarity(name, c.title))) * 0.8 +
          (fallback && fallback === c.org ? 1 : 0);
        return {c, score};
      }).sort((a,b) => b.score - a.score).slice(0,5);
  }
  const popup = document.createElement('div');
  popup.className = 'contract-options';
  popup.id = 'contract-options';
  popup.hidden = true;
  document.body.append(popup);
  let active, index;
  function hide() {
    if (!active) return;
    const row = active.closest('tr');
    active.value = contracts.byId[row.querySelector('.row-contract-id').value]?.label || '';
    active.setAttribute('aria-expanded','false');
    active = null;
    popup.hidden = true;
  }
  function show(input, query) {
    active = input;
    index = -1;
    const row = input.closest('tr');
    popup.replaceChildren();
    function add(id, label, client) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      if (client) {
        const hint = document.createElement('small');
        hint.textContent = client;
        button.append(hint);
      }
      button.addEventListener('mousedown', e => e.preventDefault());
      button.addEventListener('click', () => { setContract(row,id); hide(); input.blur(); });
      popup.append(button);
    }
    const matches = rank(row,normalize(query));
    for (const {c} of matches) add(c.id,c.label,c.clientName);
    if (!matches.length) popup.textContent = '일치하는 계약이 없습니다.';
    if (contracts.byId.office) add('office','사무실 공통');
    add('','귀속 해제');
    const box = input.getBoundingClientRect();
    const above = box.top > innerHeight - box.bottom;
    Object.assign(popup.style, {
      left:Math.max(4,Math.min(box.left,innerWidth-404))+'px',
      maxHeight:Math.max(100,(above ? box.top : innerHeight-box.bottom)-8)+'px',
      top:above ? 'auto' : box.bottom+'px', bottom:above ? innerHeight-box.top+'px' : 'auto'
    });
    input.setAttribute('aria-expanded','true');
    popup.hidden = false;
    popup.scrollTop = 0;
  }
  for (const row of rows) {
    const input = row.querySelector('.row-contract-label');
    input.removeAttribute('list');
    input.autocomplete = 'off';
    input.setAttribute('aria-controls',popup.id);
    input.addEventListener('focus', () => { input.select(); show(input,''); });
    input.addEventListener('click', () => { if (!active) show(input,''); });
    input.addEventListener('input', () => show(input,input.value));
    input.addEventListener('blur', hide);
    input.addEventListener('keydown', e => {
      if (!active || e.isComposing) return;
      const buttons = popup.querySelectorAll('button');
      if (e.key === 'Escape' || e.key === 'Enter') {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === 'Enter' && index >= 0) buttons[index].click();
        else hide();
      } else if (['ArrowDown','ArrowUp'].includes(e.key)) {
        e.preventDefault();
        buttons[index]?.classList.remove('current');
        index = index < 0 ? (e.key === 'ArrowDown' ? 0 : buttons.length-1) :
          (index + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length;
        buttons[index].classList.add('current');
        buttons[index].scrollIntoView({block:'nearest'});
      }
    });
  }
  window.addEventListener('resize',hide);
  document.addEventListener('scroll', e => { if (e.target !== popup) hide(); }, true);
})();
