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
  function panorama(t,n){
  let s='<svg xmlns="http://www.w3.org/2000/svg" viewBox="49 0 622 132" preserveAspectRatio="none">', y=0
  function rect(x,y,width,height,c,r){
    s+='<rect x="'+x+'" y="'+y+'" width="'+width+'" height="'+height+'" rx="'+r+'" fill="'+c+'"/>'
  }
  let w=622/n, id='pan'+t
  s+='<defs><linearGradient id="sky'+t+'" x2="0" y2="1"><stop stop-color="#b6dbfa"/><stop offset="1" stop-color="#fff4d7"/></linearGradient><clipPath id="'+id+'"><rect width="622" height="132" rx="7"/></clipPath></defs><g transform="translate(49,'+y+')" clip-path="url(#'+id+')">'
  rect(0,0,622,132,'url(#sky'+t+')',0)
  function path(d,c){s+='<path d="'+d+'" fill="'+c+'"/>'}
  function circle(x,y,r,c){s+='<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'"/>'}
  circle(353,32,17,'#fff8db')
  for(let [x,z] of [[163,20],[289,41],[435,15]]){circle(x,z,7,'#edf8ff');circle(x+10,z-3,10,'#edf8ff');rect(x-10,z,42,7,'#edf8ff',3)}
  path('M0 75Q90 32 191 68T375 65Q409 55 455 66L510 33L530 51L570 17L622 67V132H0Z','#97bccd')
  path('M384 105Q422 44 489 79L528 57L568 31L588 48L609 32L635 66V132H384Z','#59869d')
  path('M541 49L568 31L588 48L572 41L568 47L562 41Z','#e4eef0')
  path('M0 90Q131 78 259 87T415 78Q463 46 523 82Q573 57 622 72V132H0Z','#689e82')
  path('M0 108Q121 85 277 99Q381 70 478 95Q532 106 622 74V132H0Z','#a8c978')
  let end=t?2*w:3*w
  path('M'+end+' 104L'+(end+38)+' 90L408 93L451 122H'+end+'Z','#e4c466')
  for(let i=0;i<7;i++)path('M'+(end+40+6*i)+' 93l'+(-64+i*16)+' 38h6Z','#fff0a9')
  function tower(x,top,width,c,base=101){
   rect(x,top,width,base-top,c,0);rect(x+width*.72,top,width*.28,base-top,'#365471',0)
   for(let a=x+3;a<x+width*.65;a+=6)for(let j=top+5;j<base-3;j+=8)rect(a,j,3,4,(a+j)%3?'#ccedfa':'#ffdfa0',0)
  }
  for(let x=0;x<w*1.8;x+=13)rect(x,29+(x*7%29)+x*.12,12,75,'#94afc1',0)
  for(let i=0;i<6;i++){let x=i*w/6,h=[28,14,42,6,30,46][i];rect(x+6,h-6,2,8,'#344967',0);tower(x,h,w/6-1,i%2?'#446c95':'#598db0')}
  for(let i=0;i<4;i++){let x=w+i*w/4;tower(x,[53,65,49,69][i],w/4-5,['#7498ae','#c47c58','#6685a2','#d99d6c'][i])}
  function tree(x,b,h){rect(x-1,b-h,2,h,'#53633e',0);circle(x,b-h,h*.46,'#338069');circle(x-2,b-h-2,h*.31,'#58a576')}
  function house(x,b){rect(x,b-13,21,13,'#fff2ce',0);path('M'+(x-3)+' '+(b-13)+'l13 -11 14 11Z','#b9583f');rect(x+4,b-9,5,9,'#7c6056',0);rect(x+12,b-9,6,5,'#59879b',0)}
  if(!t){house(220,99);house(258,94);house(294,98);tree(249,102,20);tree(284,97,14)}
  for(let i=0;i<12;i++)tree(i*18,106,7+i%4*2)
  for(let i=0;i<16;i++){let x=420+i*13,h=94+Math.sin(i)*6-i*.55;path('M'+x+' '+h+'l8 -'+(15+i%4*6)+' 8 '+(15+i%4*6)+'Z',i%2?'#24685c':'#36846a')}
  path('M0 111Q139 99 259 110T470 107Q546 87 622 95V140H0Z','#75ac69')
  path('M0 114Q124 100 245 115T435 112Q522 96 622 102V107Q527 99 435 118T245 123Q125 110 0 126Z','#f8e9c8')
  for(let i=0;i<10;i++)tree(513+i*13,125-i,14+i%4*4)
  return s+'</g></svg>'
  }
  function icon(i){
  const colors=['#476281','#2982da','#209c93','#e69524','#8766d6','#de6758','#435475']
  return '<svg viewBox="0 0 100 60" aria-hidden="true"><ellipse cx="50" cy="51" rx="34" ry="5" fill="#d9e6f1"/><g fill="'+colors[i]+'">'+[
  '<path d="M15 51L39 8H61L85 51Z"/><path d="M50 10V51" stroke="white" stroke-width="4" stroke-dasharray="7 5"/>',
  '<path d="M50 3Q82 36 64 48Q50 58 36 48Q18 36 50 3"/><path d="M38 32Q36 42 48 44" fill="none" stroke="white" stroke-width="4"/>',
  '<path d="M16 15L59 6L74 44L32 53Z"/><ellipse cx="31" cy="34" rx="17" ry="20"/><ellipse cx="31" cy="34" rx="11" ry="14" fill="#e1f7fc"/><path d="M19 35Q30 29 43 35Q31 60 19 35"/>',
  '<path d="M51 5H72L54 26H68L37 56L44 34H29Z"/>',
  '<path d="M50 24L36 53H64Z"/><circle cx="50" cy="20" r="5"/><path d="M40 10Q30 20 40 30M60 10Q70 20 60 30M33 4Q17 20 33 36M67 4Q83 20 67 36" fill="none" stroke="#8766d6" stroke-width="4"/>',
  '<path d="M49 3Q52 21 36 22L35 13Q10 48 49 54Q85 50 65 18L61 29Q62 12 49 3"/><path fill="#ffd68a" d="M49 29Q30 49 49 54Q68 49 49 29"/>', '<circle cx="29" cy="30" r="5"/><circle cx="50" cy="30" r="5"/><circle cx="71" cy="30" r="5"/>'][i]+'</g></svg>'}
  function button(text, cls, action) {
    const b=el('button',text,cls);
    b.type='button'; b.onclick=action;
    return b;
  }
  function terrain(target, labels, values) {
    const summary=$(target.id.replace('terrain','summary'));
    const strip=el('div',null,'strip');
    const landscape=panorama(target.id==='point-terrain',labels.length);
    target.replaceChildren(strip);
    const valid=v=>v!=='' && Number(v)>=0 && Number(v)<=100 && /^\d+(\.\d{0,2})?$/.test(String(v));
    function update(){
      const total=values.reduce((sum,v)=>sum+Math.round(Number(v)*100),0);
      const exact=values.every(valid);
      summary.className=exact && total===10000?'text-success':'text-danger';
      summary.textContent=!exact?'0~100% · 소수 둘째 자리까지 입력':
        '합계 '+(total/100).toFixed(2)+'%'+(total===10000?' ✓':
        ' · '+(Math.abs(10000-total)/100).toFixed(2)+'% '+(total<10000?'부족':'초과'));
    }
    labels.forEach((label,i)=>{
      const row=el('div',null,'share'), amount=el('input',null,'form-control'), slider=el('input');
      amount.type='number'; slider.type='range';
      for(const e of [amount,slider]){
        e.min='0'; e.max='100'; e.step='0.01';
        e.setAttribute('aria-label',label+' 비율 '+(e===amount?'입력':'조절'));
        e.oninput=()=>{
          values[i]=e.value;
          if(e===slider)amount.value=Number(e.value).toFixed(2);
          else slider.value=e.value;
          update();invalidate();
        };
      }
      amount.onblur=()=>{if(valid(amount.value))amount.value=Number(amount.value).toFixed(2);};
      row.append(slider,amount,el('span','%'));
      const b=button(label,'picture',()=>{
        const enable=b.getAttribute('aria-pressed')!=='true';
        values[i]=enable && values.every(v=>Number(v)===0)?100:0;
        show(enable);invalidate();
      });
      b.style.backgroundImage='url("data:image/svg+xml,'+encodeURIComponent(landscape)+'")';
      b.style.backgroundSize=(labels.length*100)+'% 76%';
      b.style.backgroundPositionX=(i*100/(labels.length-1))+'%';
      b.setAttribute('aria-label',label);
      function show(on){
        amount.disabled=slider.disabled=!on;
        b.setAttribute('aria-pressed',String(on));
        b.textContent=(on?'✓ ':'')+label;
        amount.value=valid(values[i])?Number(values[i]).toFixed(2):values[i];
        slider.value=values[i]; update();
      }
      const cell=el('div',null,'terrain-cell');
      cell.append(b,row);strip.append(cell);show(Number(values[i])!==0);
    });
  }
  const jobs={exposed:'실시간측량',detect:'조사/탐사',survey:'조사'};
  const titleOf=f=>f.kind==='other'?(f.name||'기타'):types[f.kind][0];
  const lengthOf=f=>Object.keys(jobs).reduce((m,k)=>m+Math.round(Number(f[k]||0)*1000),0)/1000;
  const totals=new Map();
  for(const f of d.facilities){
    delete f.terrain;
    for(const key of Object.keys(jobs))if(!Number(f[key]))delete f[key];
  }
  for(const key of ['review_length','review_buried','review_road'])delete d[key];
  if(form.dataset.new==='1') {
    d.point_mode='auto';
    d.point_source='water';
  }
  d.cut_unit??=$('cut-unit').value;
  const oldLength=Number(d.point_length)>0 && (!d.point_mode||d.point_mode==='legacy');
  if(!d.point_mode||d.point_mode==='legacy')d.point_mode=oldLength?'legacy':'none';
  if(!d.point_terrain.some(Number))d.point_terrain[1]=100;
  const modes={auto:'시설물 연장',manual:'수량 직접 입력',none:'설치 안 함'};
  if(oldLength)modes.legacy='기존 연장';
  for(const [key,title] of Object.entries(modes)){
    const b=button(title,'btn',()=>{d.point_mode=key;invalidate();});
    b.dataset.mode=key;$('point-modes').append(b);
  }
  $('point-source').onchange=e=>{d.point_source=e.target.value;invalidate();};
  $('point-count').value=d.point_count??'';
  $('point-count').oninput=e=>{d.point_count=e.target.value;invalidate();};
  function scope(){
    const mode=d.point_mode, auto=mode==='auto', manual=mode==='manual', off=mode==='none';
    for(const b of $('point-modes').children){
      const on=b.dataset.mode===mode;
      b.className='btn '+(on?'btn-primary':'btn-outline-primary');
      b.setAttribute('aria-pressed',String(on));
    }
    for(const [id,visible] of Object.entries({'source-label':auto,'spacing-label':auto||mode==='legacy',
        'legacy-label':mode==='legacy','count-label':manual,'point-land':!off})){
      $(id).hidden=!visible;
      $(id).querySelectorAll('input,select').forEach(e=>e.disabled=!visible || !!e.closest('.terrain-cell')?.querySelector('[aria-pressed=false]'));
    }
    const select=$('point-source');select.replaceChildren();
    for(const f of d.facilities){
      const text=lengthOf(f)+' km';
      totals.get(f).textContent='소계 '+text;
      select.append(new Option(titleOf(f)+' · '+text,f.kind));
    }
    if(!d.facilities.some(f=>f.kind===d.point_source))delete d.point_source;
    const source=d.facilities.find(f=>f.kind===d.point_source)||
      d.facilities.find(f=>f.kind==='road')||d.facilities[0];
    if(source)select.value=source.kind;
    const meters=d.facilities.reduce((sum,f)=>sum+Math.round(lengthOf(f)*1000),0);
    $('scope-length').textContent='총 연장 '+(meters/1000).toLocaleString('ko-KR')+' km';
    const km=auto && source?lengthOf(source):Number(d.point_length);
    const count=manual?Number(d.point_count):km>0 && Number(d.spacing)>0?
      Math.max(2,Math.round(Math.round(km*1000)*1000/Math.round(d.spacing*1000))):0;
    $('point-status').textContent=off?'':count?count.toLocaleString('ko-KR')+'점':manual?'수량 입력':'GIS 연장 입력';
    $('scope-note').textContent=d.year+'년 단가'+(off?'':' · 기준점 '+(count||0)+'점')+
      ' · 공동구축 '+(d.facilities.some(f=>Number(f.joint_count)>1)?'보정 적용':'미적용');
  }
  function payload(){
    const data={...d};
    if(data.point_mode==='auto')data.point_source=$('point-source').value;
    return JSON.stringify(data);
  }
  function toggleFacility(kind){
    const index=d.facilities.findIndex(f=>f.kind===kind);
    if(index<0)d.facilities.push({kind,joint_count:1});
    else d.facilities.splice(index,1);
    for(const f of d.facilities)f.joint_count=Math.min(Number(f.joint_count)||1,d.facilities.length);
    facilities();invalidate();
  }
  function picker(){
    const strip=$('facility-picker'),extra=$('other-options');
    strip.replaceChildren();extra.replaceChildren();
    const main=['road','water','sewer','power','telecom','gas'];
    const more=Object.keys(types).filter(k=>!main.includes(k));
    const isOn=k=>d.facilities.some(f=>f.kind===k);
    extra.classList.toggle('d-none',!more.some(isOn)&&!isOn('other'));
    for(const [i,k] of [...main,'other'].entries()){
      const label=k==='other'?'기타':types[k][0];
      const b=button(null,'picture',()=>{
        if(k==='other'){
          extra.classList.toggle('d-none');
          b.setAttribute('aria-expanded',String(!extra.classList.contains('d-none')));
        }else toggleFacility(k);
      });
      // Artwork is fixed SVG geometry; facility names are always plain text.
      b.innerHTML=icon(i);
      b.append(el('span',label));
      b.setAttribute('aria-pressed',String(k==='other'?more.some(isOn)||isOn(k):isOn(k)));
      strip.append(b);
    }
    for(const k of [...more,'other']){
      const label=k==='other'?'직접 입력':types[k][0];
      extra.append(button(label,'btn btn-sm '+(isOn(k)?'btn-primary':'btn-outline-primary'),()=>toggleFacility(k)));
    }
  }
  function facilities() {
    picker();totals.clear();
    const container = $('facilities'); container.replaceChildren();
    const joint=$('joint-options'); joint.replaceChildren();
    d.facilities.forEach((f,i)=>{
      const item=el('div',null,'border-top pt-3 mt-3');
      const head=el('div',null,'work-title');
      const titleNode=el('strong',titleOf(f)), total=el('b',null,'text-primary');
      totals.set(f,total);
      head.append(titleNode,total);item.append(head);
      if(f.kind==='other'){
        const name=input('기타 시설물명',f.name||'',v=>{
          f.name=v;titleNode.textContent=titleOf(f);
        },{type:'text',cls:'w-100 mb-2'});
        name.querySelector('input').maxLength=32;
        const basis=el('select',null,'form-select mb-2');
        basis.setAttribute('aria-label','기타 시설물 적용 기준');
        basis.append(new Option('적용할 산정 기준 선택',''));
        for(const [kind,[label,coef]] of Object.entries(types)){
          if(kind!=='road')basis.append(new Option(label+' × '+coef,kind));
        }
        basis.value=f.basis||'';
        basis.onchange=()=>{f.basis=basis.value;invalidate();};
        item.append(name,basis);
      }
      const keys=f.kind==='road'?['survey']:Object.keys(jobs);
      const title=k=>f.kind==='road'?'도로 선형 조사':jobs[k];
      if(!keys.some(k=>k in f))f[keys[0]]='';
      const active=Object.keys(f).filter(k=>keys.includes(k));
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
        amount.setAttribute('aria-label',titleOf(f)+' '+title(key)+' km');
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
        const plus=el('button','+ 작업 추가','btn btn-sm btn-outline-primary');plus.type='button';
        plus.onclick=()=>{f[keys.find(k=>!(k in f))]='';facilities();invalidate();};head.insertBefore(plus,total);
      }
      if(d.facilities.length>1 && f.kind!=='road' && active.some(k=>k!=='survey')){
        const label=input(titleOf(f)+' 공동구축 종류 수',f.joint_count||1,v=>f.joint_count=v,{min:1,step:'1'});
        label.querySelector('input').max=d.facilities.length;joint.append(label);
      }else f.joint_count=1;
      container.append(item);
    });
    scope();
  }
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
  function pages(html, filter) {
    const template=document.createElement('template');
    // Same-origin, server-rendered Django template with autoescaped user fields.
    template.innerHTML=html;
    return Array.from(template.content.children).filter(page=>
      filter==='preview' || page.dataset.section===filter);
  }
  function render(){
    form.querySelectorAll('[data-pane]').forEach(e=>e.hidden=e.dataset.pane!==tab);
    form.querySelectorAll('[data-tab]').forEach(e=>e.classList.toggle('active',e.dataset.tab===tab));
    scope();
    const target=$('design-result-body');
    target.replaceChildren();
    $('design-result').hidden=tab==='input';
    if(!result){target.append(el('p','산식 확인을 눌러 계산 결과를 확인하세요.'));return;}
    target.append(...pages(result.html,tab));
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
    const fd=new FormData(form);fd.set('design_data',payload());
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
    const fd=new FormData(form);fd.set('design_data',payload());fd.set('action','preview_gis_xlsx');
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
      $('design-print').replaceChildren(...pages(data.html,'preview'));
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
