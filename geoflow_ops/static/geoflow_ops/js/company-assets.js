(() => {
  'use strict';
  const el = id => document.getElementById('asset-' + id);
  const rows = JSON.parse(el('data').textContent);
  const writable = JSON.parse(el('writable').textContent);
  const dialog = el('dialog'), form = el('form'), fields = form.elements;
  const alert = form.querySelector('[role=alert]'), submit = form.querySelector('[type=submit]');
  const types = [['equipment','장비'], ['vehicle','차량']];
  let filter = '', editing, links, busy = false;

  function add(parent, tag, text = '', cls = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }
  function button(parent, label, action, cls='btn btn-light') {
    const b = add(parent, 'button', label, cls);
    b.type = 'button';
    b.onclick = action;
    return b;
  }
  function segment(parent, options, change) {
    for (const [value, label] of options) {
      const b = button(parent, label, () => change(value));
      b.value = value;
    }
  }
  function select(parent, value) {
    for (const b of parent.children) {
      b.className = b.value === value ? 'btn btn-primary' : 'btn btn-light';
      b.setAttribute('aria-pressed', b.value === value);
    }
  }
  const stats = document.querySelector('.asset-stats');
  const matches = (row, key) => key === 'due' ? row.due : !key || row.kind === key;
  function apply(key) {
    filter = key;
    render();
  }
  for (const [key,label,icon] of [['','전체 보유','layers'],['equipment','보유 장비','camera'],
      ['vehicle','차량','truck'],['due','만료 임박 · 30일 이내','clock']]) {
    const card = button(stats, '', () => apply(key), '');
    card.value = key;
    add(card, 'i').setAttribute('data-feather', icon);
    add(add(card, 'span', label), 'strong', rows.filter(r => matches(r,key)).length + '대');
  }
  window.feather?.replace();
  segment(el('tabs'), [['','전체'], ...types], apply);
  for (const key of ['unit','state','query']) el(key).oninput = render;
  el('reset').onclick = () => {
    for (const key of ['unit','state','query']) el(key).value = '';
    apply('');
  };
  function render() {
    select(el('tabs'), filter);
    for (const card of stats.children) card.setAttribute('aria-pressed', card.value === filter);
    const query = el('query').value.trim().toLowerCase();
    const list = rows.filter(r => matches(r,filter) &&
      (!el('unit').value || r.unit === el('unit').value) &&
      (!el('state').value || r.status === el('state').value) &&
      [r.name,r.number,r.model,r.manager].some(v => v.toLowerCase().includes(query)));
    el('date').textContent = filter === 'vehicle' ? '검사 · 보험 만료일' : filter === 'equipment' ? '검정 만료일' : '가장 가까운 만료일';
    el('count').textContent = '총 ' + list.length + '대';
    const body = el('list');
    body.replaceChildren();
    if (!list.length) add(add(body,'tr'),'td',rows.length ? '검색 결과가 없습니다.' : '등록된 장비와 차량이 없습니다.','text-center py-5 text-muted').colSpan = 7;
    for (const r of list) {
      const tr = add(body,'tr');
      tr.tabIndex = 0;
      tr.onclick = () => open(r);
      tr.onkeydown = e => { if (e.key === 'Enter') open(r); };
      add(add(tr,'td'),'span',r.label,'badge '+r.kind);
      const name = add(tr,'td');
      add(name,'strong',r.name);
      if (r.model) add(name,'small',r.model + (r.kind === 'vehicle' ? '년식' : ''));
      for (const v of [r.number,r.company_name,r.manager]) add(tr,'td',v || '—');
      add(add(tr,'td'),'span',r.state,'badge '+r.status);
      const cell = add(tr,'td',r.dates.length ? '' : '—');
      const dates = filter === 'vehicle' ? r.dates : [filter === 'due' ? r.dates.find(d=>d.due) : r.dates[0]];
      for (const d of dates.filter(Boolean)) {
        const line = add(cell,'div',d.label+' '+d.date+' ');
        if (d.days <= 30) add(line,'span',d.days < 0 ? '만료' : d.days ? 'D-'+d.days : '오늘','badge '+(d.days < 0 ? 'expired':'due'));
      }
    }
  }
  function kind(value) {
    const vehicle = value === 'vehicle';
    fields.kind.value = value;
    select(el('type'),value);
    el('title').textContent = (vehicle ? '차량' : '장비') + (!editing ? ' 등록' : editing.editable ? ' 상세·수정' : ' 상세');
    el('check').textContent = vehicle ? '정기검사 및 보험' : '검정 관리';
    for (const key of ['grade','specification','inspected_on','insured_until']) {
      const hide = key === 'insured_until' ? !vehicle : vehicle;
      fields[key].parentElement.hidden = hide;
      fields[key].disabled = hide;
    }
    for (const [key,a,b] of [['name','장비명 *','차량명 *'],['number','제조번호 *','차량번호 *'],
        ['model','모델명','연식'],['expires_on','검정 만료일','정기검사 만료일']]) {
      fields[key].labels[0].textContent = vehicle ? b : a;
    }
  }
  segment(el('type'),types,kind);
  function showLinks() {
    el('links').replaceChildren();
    fields.unit.disabled = links.length > 0;
    for (const link of links) {
      const line = add(el('links'),'div',link.name,'mt-2');
      for (const [key,label] of [['preview','보기'],['download','다운로드']]) {
        button(line,label,null,'btn btn-link btn-sm btn-'+key+'-att').dataset.attId = link.id;
      }
      if (!submit.hidden) button(line,'연결 해제',()=>{links = links.filter(l=>l!==link); showLinks();},'btn btn-sm btn-light');
    }
  }
  function open(row) {
    form.reset();
    editing = row;
    const readonly = row && !row.editable;
    form.querySelector('fieldset').disabled = !!readonly;
    submit.hidden = el('files').hidden = !!readonly;
    el('type').hidden = !!row;
    el('type').style.display = row ? 'none' : '';
    alert.textContent = '';
    for (const opt of fields.unit.options) opt.disabled = !readonly && !writable.includes(opt.value);
    fields.unit.value = writable.includes(el('unit').value) ? el('unit').value : writable[0];
    for (const [key,value] of Object.entries(row || {})) {
      const input = fields.namedItem(key);
      if (input) input.value = value ?? '';
    }
    links = [...(row?.evidence || [])];
    showLinks();
    kind(row?.kind || (filter === 'vehicle' ? 'vehicle' : 'equipment'));
    dialog.showModal();
  }
  if (el('add')) el('add').onclick = () => open(null);
  form.querySelector('.btn-close').onclick = el('cancel').onclick = () => { if (!busy) dialog.close(); };
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  form.onsubmit = async event => {
    event.preventDefault();
    if (busy || submit.hidden) return;
    const data = new FormData(form);
    const unit = fields.unit.value;
    data.set('unit',unit);
    const files = Array.from(el('files').files);
    busy = true;
    form.inert = true;
    submit.textContent = '저장 중…';
    alert.textContent = '';
    try {
      for (const file of files) {
        const result = await window.uploadSingleFile({file, entityType:'orgunit', entityId:unit,
          purpose:form.dataset.purpose, documentTitle:fields.namedItem('name').value, csrfToken:fields.csrfmiddlewaretoken.value});
        if (!result.attachment_id) throw new Error('증빙 업로드 결과를 확인할 수 없습니다.');
        links.push({id:result.attachment_id,name:file.name});
        showLinks();
      }
      for (const link of links) data.append('evidence',link.id);
      const response = await fetch(form.action,{method:'POST',body:data});
      const result = await response.json().catch(()=>({}));
      if (!response.ok || !result.id) throw new Error(result.error || '저장하지 못했습니다. 권한과 로그인 상태를 확인하세요.');
      location.reload();
    } catch (error) {
      alert.textContent = error.message + (files.length ? ' 연결되지 않은 파일은 다시 선택하세요.' : '');
      el('files').value = '';
      form.inert = busy = false;
      submit.textContent = '저장';
    }
  };
  render();
})();
