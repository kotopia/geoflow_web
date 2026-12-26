(() => {
  const modal = document.getElementById('contract-settlement');
  const body = modal.querySelector('[data-cs-body]');
  let request = 0, url, saving = false;
  async function load(address, data) {
    if (saving) return;
    const token = ++request;
    saving = !!data;
    if (!modal.open) modal.showModal();
    if (!data) body.textContent = '계약 정산을 불러오는 중입니다.';
    try {
      const res = await fetch(address, data ? {method:'POST', body:data} : {});
      if (token !== request) return;
      if (!res.ok || res.redirected) {
        const error = body.querySelector('[role=alert]') || body;
        error.textContent = res.status === 400 ? await res.text() :
          res.status === 403 ? '계약 정산 조회·수정 권한을 확인하세요.' : '내역을 조회할 수 없습니다.';
        return;
      }
      const html = await res.text();
      if (token !== request) return;
      body.innerHTML = html;
      body.scrollTop = 0;
      url = address;
      if (data) document.querySelectorAll('[data-cs-mini]').forEach(summary);
      const form = body.querySelector('form');
      if (!form) return;
      const partner = form.elements.partner;
      if (partner) {
        partner.onchange = () => {
          for (const label of form.querySelectorAll('[data-party]')) {
            const hide = !!(partner.value && label.dataset.party && label.dataset.party !== partner.value);
            label.hidden = hide;
            label.querySelector('input').disabled = hide;
          }
        };
        partner.onchange();
      }
      form.onsubmit = event => {
        event.preventDefault();
        const data = new FormData(form);
        if (event.submitter?.value === 'remove') {
          if (!confirm('그룹과 소속 지정만 삭제합니다. 원본 내역은 유지됩니다. 계속할까요?')) return;
          data.set('action','remove');
        }
        load(url,data);
      };
    } catch {
      if (token === request) body.textContent = '처리 결과를 확인할 수 없습니다. 다시 열어 확인하세요.';
    } finally { saving = false; }
  }
  async function summary(el) {
    try {
      const res = await fetch(el.dataset.csMini);
      if (res.ok && !res.redirected) el.innerHTML = await res.text();
      else el.textContent = res.status === 403 ? '계약 상세 조회 권한이 필요합니다.' : '계약 정산 조회 불가';
    } catch { el.textContent = '계약 정산 조회 불가'; }
  }
  document.addEventListener('cs-summary', e => e.target.querySelectorAll('[data-cs-mini]').forEach(summary));
  document.addEventListener('click', e => {
    const button = e.target.closest('[data-cs]');
    if (button) {
      e.preventDefault();
      load(button.dataset.cs);
    }
  });
  modal.oncancel = e => { if (saving) e.preventDefault(); };
  modal.onclose = () => { request++; body.replaceChildren(); };
  modal.onchange = e => { if (e.target.matches('[data-cs-scope]')) load(e.target.value); };
  modal.onclick = e => {
    if (saving) return;
    if (e.target.closest('[data-cs-close]')) return modal.close();
    if (e.target.closest('[data-cs-review]')) {
      const review = body.querySelector('details');
      if (review) { review.open = true; review.scrollIntoView({block:'start'}); }
    }
    if (e.target.closest('[data-open-form]')) {
      const form = body.querySelector('form');
      form.hidden = !form.hidden;
      if (!form.hidden) form.elements.name.focus();
      else { form.reset(); form.elements.partner?.onchange(); }
    }
    const row = e.target.closest('[data-line]');
    if (row) {
      const detail = row.nextElementSibling;
      detail.hidden = !detail.hidden;
      row.classList.toggle('table-primary', !detail.hidden);
      row.querySelector('button').setAttribute('aria-expanded', String(!detail.hidden));
    }
  };
})();
