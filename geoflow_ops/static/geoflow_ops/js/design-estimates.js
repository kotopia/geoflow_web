(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const form = $('gis-design');
  if (!form) return;
  const parse = id => JSON.parse($(id).textContent);
  const d = parse('design-inputs'), types = parse('design-types'), pt = parse('design-pt'), db = parse('design-db'), prices = parse('design-rates');
  const money = n => Number(n).toLocaleString('ko-KR') + '원';
  const el = (type, text, cls) => {
    const e = document.createElement(type);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  };
  let tab = 'input', result = null, inflight = 0, timer = null;
  function invalidate() {
    result = null;
    ++inflight;
    $('design-total').textContent = '재계산 필요';
    $('design-costs').replaceChildren();
    $('design-result-body').replaceChildren();
    $('design-print').replaceChildren();
    clearTimeout(timer);
    if (d.project && d.service && d.recipient) timer=setTimeout(preview,450);
  }
  function input(label, value, change, opts={}) {
    const wrapper = el('label', label, opts.cls || 'col-sm-4');
    const e = el('input', null, 'form-control');
    e.type = opts.type || 'number'; e.value = value;
    if (e.type === 'number') {e.min = opts.min || 0; e.step = opts.step || '.001';}
    e.addEventListener('input', () => {change(e.value); invalidate();});
    wrapper.append(e);
    return wrapper;
  }
  function terrain(target, labels, values) {
    target.replaceChildren(...labels.map((label,i)=>input(label, values[i],v=>values[i]=v,{cls:'col-6 col-md-4'})));
  }
  function syncCommon() {
    const single = d.facilities.length === 1;
    if (single) {
      const f = d.facilities[0];
      const underground = f.kind==='road' ? 0 : Number(f.detect)+Number(f.survey);
      const road = f.kind==='road' ? Number(f.survey) : 0;
      const total = Number(f.exposed)+Number(f.detect)+Number(f.survey);
      Object.assign(d,{point_length:total.toFixed(3),review_length:total.toFixed(3),
        review_buried:underground.toFixed(3),review_road:road.toFixed(3)});
    }
    for (const key of ['point_length','review_length','review_buried','review_road']) {
      const e = form.querySelector('[data-key="'+key+'"]');
      e.readOnly=single; e.value=d[key];
    }
  }
  function facilities() {
    const container = $('facilities'); container.replaceChildren();
    d.facilities.forEach((f,i)=>{
      const item=el('div',null,'border rounded p-3 mt-3');
      const head=el('div',null,'d-flex gap-2 mb-3 align-items-center');
      const select=el('select',null,'form-select'); select.setAttribute('aria-label','시설물 종류');
      for(const [k,[label,coef]] of Object.entries(types)) {
        const o=el('option',label+' × '+Number(coef).toFixed(2));o.value=k;o.selected=k===f.kind;
        o.disabled=d.facilities.some((a,j)=>i!==j && a.kind===k);select.append(o);
      }
      select.onchange=()=>{f.kind=select.value;if(f.kind==='road'){f.exposed=0;f.detect=0;}invalidate();facilities();};
      const remove=el('button','삭제','btn btn-outline-danger btn-sm');remove.type='button';remove.disabled=d.facilities.length===1;
      remove.onclick=()=>{d.facilities.splice(i,1);for(const a of d.facilities)a.joint_count=Math.min(a.joint_count,d.facilities.length);invalidate();facilities();};
      head.append(select,remove);item.append(head);
      const fields=el('div',null,'row g-2');
      for(const [key,label] of Object.entries({exposed:'노출관로(실시간) km',detect:'조사/탐사 km',survey:f.kind==='road'?'도로 선형 조사 km':'관로 조사 km',joint_count:'공동구축 종류 수'})) {
        if(f.kind==='road' && ['exposed','detect'].includes(key))continue;
        fields.append(input(label,f[key],v=>{f[key]=v;syncCommon();},{step:key==='joint_count'?'1':'.001',min:key==='joint_count'?1:0}));
      }
      const title=el('h3','시설물 지형 비율 (%)','h6 mt-3');
      const terr=el('div',null,'row g-2');terrain(terr,db,f.terrain);
      item.append(fields,title,terr);container.append(item);
    });
    $('add-facility').disabled=d.facilities.length===Object.keys(types).length;
    syncCommon();
  }
  $('add-facility').onclick=()=>{
    const kind=Object.keys(types).find(k=>!d.facilities.some(f=>f.kind===k));
    if(!kind)return;
    d.facilities.push({kind,exposed:'0',detect:'0',survey:'0',terrain:[0,100,0,0,0,0],joint_count:1});
    // Never silently infer overlapping geometry.
    Object.assign(d,{point_length:'',review_length:'',review_buried:'',review_road:''});
    invalidate();facilities();
  };
  form.querySelectorAll('[data-key]').forEach(e=>{
    e.value=d[e.dataset.key];e.addEventListener('input',()=>{d[e.dataset.key]=e.value;invalidate();});
  });
  terrain($('point-terrain'),pt,d.point_terrain);
  terrain($('map-terrain'),db,d.map_terrain);
  facilities();
  const yearBox=el('div',null,'row g-3 mb-3');
  const rateBank={ [d.year]:{rates:{...d.rates},source:d.rate_source} };
  yearBox.append(input('단가 연도',d.year,v=>{
    rateBank[d.year]={rates:{...d.rates},source:d.rate_source};d.year=v;
    const stored=rateBank[v];d.rates=stored?{...stored.rates}:Object.fromEntries(Object.keys(prices).map(k=>[k,'']));
    d.rate_source=stored?stored.source:'';sourceField.querySelector('input').value=d.rate_source;renderRates();
  },{step:'1',min:2000}));
  const sourceField=input('단가 출처',d.rate_source,v=>d.rate_source=v,{type:'text',cls:'col-sm-8'});
  yearBox.append(sourceField);
  const savedRates=parse('design-rate-sets');
  if(savedRates.length){
    const label=el('label','저장된 단가표 불러오기','col-12');
    const select=el('select',null,'form-select');select.append(el('option','단가표 선택'));
    savedRates.forEach((set,i)=>{const opt=el('option',set.year+'년 · '+set.rate_source);opt.value=String(i);select.append(opt);});
    select.onchange=()=>{
      const set=savedRates[select.value];if(!set)return;
      rateBank[d.year]={rates:{...d.rates},source:d.rate_source};
      d.year=set.year;d.rate_source=set.rate_source;d.rates={...set.rates};
      yearBox.querySelector('input').value=d.year;sourceField.querySelector('input').value=d.rate_source;
      renderRates();invalidate();
    };
    label.append(select);yearBox.append(label);
  }
  $('rate-year').append(yearBox);
  function renderRates(){
    for(const id of ['labor-rates','material-rates','review-rates'])$(id).replaceChildren();
    Object.entries(prices).forEach(([key,[label]],i)=>{
      $(i<8?'labor-rates':i<13?'material-rates':'review-rates').append(input(label,d.rates[key],v=>d.rates[key]=v,{step:'1',min:1}));
    });
  }
  renderRates();
  function table(name,rows){
    const section=el('section',null,'document mb-4');
    section.append(el('h2',name,'h5'));
    const wrap=el('div',null,'table-responsive'), t=el('table',null,'table table-sm table-bordered');
    rows.forEach((row,i)=>{
      const tr=t.insertRow();if(i===0)tr.className='table-light';
      row.forEach(value=>{const c=tr.insertCell();c.textContent=value;});
    });
    wrap.append(t);section.append(wrap);return section;
  }
  function render(){
    form.querySelectorAll('[data-pane]').forEach(e=>e.hidden=e.dataset.pane!==tab);
    form.querySelectorAll('[data-tab]').forEach(e=>e.classList.toggle('active',e.dataset.tab===tab));
    const target=$('design-result-body');
    target.replaceChildren();
    $('design-result').hidden=tab==='input'||tab==='labor'||tab==='material';
    if(!result){target.append(el('p','산식 확인을 눌러 계산 결과를 확인하세요.'));return;}
    const names=tab==='basis'?['기준점_산출근거','DB_대가산출근거']:tab==='review'?['성과심사비']:
      tab==='preview'?Object.keys(result.sheets):[tab];
    for(const n of names)if(result.sheets[n])target.append(table(n,result.sheets[n]));
    $('design-total').textContent=money(result.total);
    $('design-costs').replaceChildren(...result.sheets['총괄내역서'].filter(r=>r.length===3).map(r=>{
      const line=el('div',null,'d-flex justify-content-between small mb-2');
      line.append(el('span',r[0]),el('b',money(r[1])));return line;
    }));
  }
  form.querySelectorAll('[data-tab]').forEach(e=>e.onclick=()=>{tab=e.dataset.tab;render();});
  async function send(action) {
    clearTimeout(timer);
    const id=++inflight; $('design-error').textContent='';
    const fd=new FormData(form);fd.set('design_data',JSON.stringify(d));
    if(action)fd.set('action',action);
    const resp=await fetch(location.pathname,{method:'POST',body:fd,redirect:'error'});
    const data=await resp.json();
    if(action && id!==inflight)return null;
    if(!resp.ok)throw new Error(data.error||'요청을 확인하세요.');
    return data;
  }
  async function preview(){
    try{const data=await send('preview_gis');if(data){result=data;render();}}
    catch(e){$('design-error').textContent=e.message;}
  }
  $('calculate-design').onclick=preview;
  $('export-design').onclick=async()=>{
    const fd=new FormData(form);fd.set('design_data',JSON.stringify(d));fd.set('action','preview_gis_xlsx');
    const button=$('export-design');button.disabled=true;
    try{
      const resp=await fetch(location.pathname,{method:'POST',body:fd,redirect:'error'});
      if(!resp.ok){const error=await resp.json();throw new Error(error.error||'출력할 수 없습니다.');}
      const url=URL.createObjectURL(await resp.blob()), a=el('a');
      a.href=url;a.download='design-estimate.xlsx';document.body.append(a);a.click();a.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){$('design-error').textContent=e.message;}
    finally{button.disabled=false;}
  };
  $('print-design').onclick=async()=>{
    try{
      const data=await send('preview_gis');
      if(!data)return;
      $('design-print').replaceChildren(...Object.entries(data.sheets).map(([name,rows])=>table(name,rows)));
      window.print();
    }catch(e){$('design-error').textContent=e.message;}
  };
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    const registration=$('registration');
    if(registration){
      form.elements.name.value=[d.project,d.service].filter(Boolean).join(' ').slice(0,160);
      if(['client','org_unit','sector'].some(k=>!form.elements[k].value)){
        registration.open=true;$('design-error').textContent='견적 연결 정보를 선택한 뒤 저장하세요.';return;
      }
    }
    const button=form.querySelector('[type=submit]');button.disabled=true;
    try{const data=await send();if(data?.url)location.assign(data.url);}
    catch(e){$('design-error').textContent=e.message;}
    finally{button.disabled=false;}
  });
  render();
  if (d.project && d.service && d.recipient) preview();
})();
