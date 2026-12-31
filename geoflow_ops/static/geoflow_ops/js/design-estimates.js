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
    scope(); result = null;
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
    const summary = $(target.id.replace('terrain','summary'));
    function update(){
      const total=values.reduce((sum,v)=>sum+Number(v),0);
      summary.textContent=values.map((v,i)=>Number(v)?labels[i]+' '+v+'%':'').filter(Boolean).join(' · ') || '비율 입력';
      if(Math.abs(total-100)>0.0001)summary.textContent+=' (합계 '+total+'%)';
    }
    target.replaceChildren(...labels.map((label,i)=>input(label, values[i],v=>{values[i]=v;update();},{cls:'col-6'})));
    update();
  }
  const jobs={exposed:'노출관로 측량',detect:'조사/탐사',survey:'관로 조사'};
  for(const f of d.facilities){
    delete f.terrain;
    for(const key of Object.keys(jobs))if(!Number(f[key]))delete f[key];
  }
  for(const key of ['review_length','review_buried','review_road'])delete d[key];
  if(!Number(d.point_length))d.point_length='';
  function scope(){
    $('scope-note').textContent=d.year+'년 단가 · 기준점 '+(Number(d.point_length)?d.point_length+' km':'미산정')+
      ' · 공동구축 '+(d.facilities.some(f=>Number(f.joint_count)>1)?'보정 적용':'미적용');
  }
  function facilities() {
    const container = $('facilities'); container.replaceChildren();
    const joint=$('joint-options'); joint.replaceChildren();
    d.facilities.forEach((f,i)=>{
      const item=el('div',null,'border rounded p-3 mt-3');
      const head=el('div',null,'d-flex gap-2 mb-3 align-items-center');
      const select=el('select',null,'form-select'); select.setAttribute('aria-label','시설물 종류');
      for(const [k,[label,coef]] of Object.entries(types)) {
        const o=el('option',label+' × '+Number(coef).toFixed(2));o.value=k;o.selected=k===f.kind;
        o.disabled=d.facilities.some((a,j)=>i!==j && a.kind===k);select.append(o);
      }
      select.onchange=()=>{f.kind=select.value;if(f.kind==='road'){delete f.exposed;delete f.detect;}invalidate();facilities();};
      const remove=el('button','삭제','btn btn-outline-danger btn-sm');remove.type='button';remove.disabled=d.facilities.length===1;
      remove.onclick=()=>{d.facilities.splice(i,1);for(const a of d.facilities)a.joint_count=Math.min(Number(a.joint_count)||1,d.facilities.length);invalidate();facilities();};
      head.append(select,remove);item.append(head);
      const keys=f.kind==='road'?['survey']:Object.keys(jobs);
      const title=k=>f.kind==='road'?'도로 선형 조사':jobs[k];
      if(!keys.some(k=>k in f))f[keys[0]]='';
      const active=keys.filter(k=>k in f);
      for(const key of active){
        const row=el('div',null,'d-flex gap-2 align-items-center mb-2');
        const job=el('select',null,'form-select w-50');
        job.setAttribute('aria-label','작업 종류');
        for(const k of keys){
          const o=el('option',title(k));o.value=k;o.selected=k===key;o.disabled=k!==key && k in f;job.append(o);
        }
        job.onchange=()=>{f[job.value]=f[key];delete f[key];facilities();invalidate();};
        const field=input(null,f[key],v=>f[key]=v,{cls:'flex-fill'});
        field.style.minWidth='0';
        const amount=field.querySelector('input');
        amount.setAttribute('aria-label',types[f.kind][0]+' '+title(key)+' km');
        amount.placeholder='연장';
        row.append(job,field,el('span','km'));
        if(active.length>1){
          const drop=el('button','×','btn btn-light');drop.type='button';
          drop.setAttribute('aria-label',title(key)+' 삭제');
          drop.onclick=()=>{delete f[key];facilities();invalidate();};row.append(drop);
        }
        item.append(row);
      }
      if(active.length<keys.length){
        const plus=el('button','+ 작업 추가','btn btn-link px-0');plus.type='button';
        plus.onclick=()=>{f[keys.find(k=>!(k in f))]='';facilities();invalidate();};item.append(plus);
      }
      if(d.facilities.length>1 && f.kind!=='road' && active.some(k=>k!=='survey')){
        const label=input(types[f.kind][0]+' 공동구축 종류 수',f.joint_count||1,v=>f.joint_count=v,{min:1,step:'1'});
        label.querySelector('input').max=d.facilities.length;joint.append(label);
      }else f.joint_count=1;
      container.append(item);
    });
    $('add-facility').disabled=d.facilities.length===Object.keys(types).length;
    scope();
  }
  $('add-facility').onclick=()=>{
    const kind=Object.keys(types).find(k=>!d.facilities.some(f=>f.kind===k));
    if(!kind)return;
    d.facilities.push({kind,joint_count:1});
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
    for(const id of ['labor-rates','material-rates'])$(id).replaceChildren();
    Object.entries(prices).forEach(([key,[label]],i)=>{
      $(i<8?'labor-rates':'material-rates').append(input(label,d.rates[key],v=>d.rates[key]=v,{step:'1',min:1}));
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
    scope();
    const target=$('design-result-body');
    target.replaceChildren();
    $('design-result').hidden=tab==='input'||tab==='labor'||tab==='material';
    if(!result){target.append(el('p','산식 확인을 눌러 계산 결과를 확인하세요.'));return;}
    const names=tab==='basis'?['기준점_산출근거','DB_대가산출근거']:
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
