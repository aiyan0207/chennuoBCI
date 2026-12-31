import './styles/events.css'
import { alignmentEditor, renderAlignment } from './event-alignment.js'

const names = {embedded:'内嵌标注',trigger:'刺激通道',linked:'历史关联',external:'外部文件',manual:'手动录入'}
const el = id => document.getElementById(id)
const duration = e => e.duration_status === 'unknown' || e.duration_seconds == null ? '未知'
  : e.duration_seconds === 0 ? '瞬时（0）' : String(e.duration_seconds)
const editable = k => k === 'manual' || k === 'external'

function readRow (line, i) {
  const [time,label,value,...rest] = line.split(',').map(v => v.trim())
  const seconds = value ? Number(value) : null
  if (!time || !Number.isFinite(Number(time)) || !label || rest.length ||
      (seconds !== null && (!Number.isFinite(seconds) || seconds < 0))) {
    throw Error('事件表第 ' + (i + 1) + ' 行无效，请核对时间、标签及非负时长。')
  }
  return { label, onset_seconds: Number(time), duration_seconds: seconds }
}
export function eventTable(host, events, locate) {
  host.replaceChildren()
  if (!events.length) return
  const counts = new Map()
  for (const e of events) counts.set(e.label,(counts.get(e.label)||0)+1)
  const filter=document.createElement('select')
  filter.add(new Option('全部标签 · '+events.length,''))
  for (const [key,n] of counts) filter.add(new Option(key+' · '+n,key))
  const source=document.createElement('select')
  source.setAttribute('aria-label','按事件来源筛选')
  filter.setAttribute('aria-label','按事件标签筛选')
  source.add(new Option('全部来源',''))
  for(const k of new Set(events.map(e=>e.source))) if(k) source.add(new Option(names[k]||k,k))
  const plot=document.createElement('canvas')
  plot.width=1200;plot.height=65;plot.style.width='100%'
  const table=document.createElement('table'), prev=document.createElement('button'), next=document.createElement('button'), status=document.createElement('span')
  prev.textContent='上一页';next.textContent='下一页'
  host.append(source,filter,plot,table,prev,status,next)
  let page=0
  function draw(){
    const rows=events.filter(x=>(!filter.value||x.label===filter.value)&&(!source.value||x.source===source.value))
    const ctx=plot.getContext('2d')
    ctx.clearRect(0,0,1200,65)
    const end=rows.reduce((n,e)=>Math.max(n,e.onset_seconds),1)
    const colors=new Map([...counts.keys()].map((k,i)=>[k,'hsl('+((260+i*73)%360)+' 68% 48%)']))
    for (const e of rows) {
      ctx.fillStyle=colors.get(e.label)
      ctx.fillRect(1196*e.onset_seconds/end,10,3,45)
    }
    table.innerHTML='<thead><tr><th>来源</th><th>标签</th><th>原始秒</th><th>对齐秒</th><th>采样点（从 0 起）</th><th>时长秒</th><th>量化误差 (ms)</th></tr></thead>'
    const body=table.createTBody()
    for(const e of rows.slice(page*30,page*30+30)){
      const tr=body.insertRow()
      const origin=(names[e.source]||e.source||'')+(e.channel?' · '+e.channel:'')+(e.source_row?' · 第 '+e.source_row+' 条':'')
      const quantization=Number.isFinite(e.quantization_error_seconds)?Number((e.quantization_error_seconds*1000).toFixed(6)):null
      for(const v of [origin,e.label,e.original_seconds??e.onset_seconds,host.id==='evCandidate'?null:e.onset_seconds,e.sample_index,duration(e),quantization]) tr.insertCell().textContent=v??'—'
      if(e.event_id)tr.cells[0].title='事件 ID '+e.event_id
      if(locate){
        tr.style.cursor='pointer';tr.title='定位到波形';tr.onclick=()=>locate(e.onset_seconds)
        tr.tabIndex=0;tr.className='ev-selectable'
        tr.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();tr.click()}}
      }
    }
    status.textContent=rows.length?' '+(page+1)+' / '+Math.ceil(rows.length/30)+' · '+rows.length+' 条 · '+rows[0].onset_seconds+' – '+rows[rows.length-1].onset_seconds+' 秒 ':' 无匹配事件 '
    prev.disabled=!page;next.disabled=(page+1)*30>=rows.length
  }
  source.onchange=filter.onchange=()=>{page=0;draw()}
  prev.onclick=()=>{page--;draw()};next.onclick=()=>{page++;draw()};draw()
}

export function manageEvents(id,data,api,reload,open,valid,later){
  const host=el('eventControls'), rows=el('eventRows'), form=el('eventForm')
  if(!data.history) return
  const choices=['embedded','trigger','linked'].filter(k=>data[k]?.length)
  const summary=el('eventSourceInfo')
  summary.textContent=[data.active_version_id?'生效版本 #'+data.active_version_id+' · '+data.events.length+' 条':data.status==='error'?'事件读取失败，请重新读取或核查配套文件':data.status==='notes'?'仅检测到非实验标注，请补充事件或进行连续分析':choices.length?'请选择来源并核对标签':'未检测到可用事件，可补充事件或进行连续分析',...(data.warnings||[])].join(' · ')
  host.innerHTML='<div class="ev-options"></div><div class="ev-labels"></div><div class="ev-options"><label><input type="checkbox" id="evDup">同采样点同编码仅保留首条</label><label><input type="checkbox" id="evConcurrent">允许同点不同编码</label></div><div id="evCandidate"></div>'
  const checks=host.firstElementChild
  const labels=host.children[1]
  const editor=document.createElement('details')
  editor.className='ev-sync-editor'
  host.append(editor)
  const sync=alignmentEditor(editor,reset)
  const diagnostics=document.createElement('section')
  diagnostics.className='ev-alignment'
  el('evPreviewList').before(diagnostics)
  el('evPreviewList').previousElementSibling.previousElementSibling?.classList.contains('ev-alignment') && diagnostics.previousElementSibling.remove()
  const active=document.createElement('section')
  active.className='ev-alignment'
  el('eventListPanel').querySelector('.ev-alignment')?.remove()
  el('eventListTable').before(active)
  if(data.event_source?.split('+').some(editable)) renderAlignment(active,data.alignment,'生效时间对齐 · 固定偏移 '+data.offset_seconds+' 秒')
  rows.previousElementSibling.textContent='事件表（每行填写时间秒,标签,时长秒。时长留空表示未知，0 表示瞬时事件）'
  for(const k of [...choices,'external','manual']){
    const label=document.createElement('label'), box=document.createElement('input')
    box.type='checkbox';box.value=k;box.checked=choices.length===1&&choices.includes(k)
    label.append(box,names[k]+(data[k]?' ('+data[k].length+')':''));checks.append(label)
  }
  const selected=()=>Array.from(checks.querySelectorAll(':checked'),x=>x.value)
  function candidates(){
    const previous = new Map(Array.from(labels.querySelectorAll('input'),b=>[b.value,b.checked]))
    const all=selected().flatMap(k=>(data[k]||[]).map(e=>({...e,source:k})))
    const source=selected().find(editable)
    editor.hidden=!source
    el('eventOffset').disabled=!source
    if(source){
      rows.value.split(/\r?\n/).forEach((line,i)=>{
        if(!line.trim())return
        try{all.push({...readRow(line,i),source,source_row:i+1})}
        catch { /* An unfinished line is validated with its line number on preview. */ }
      })
    }
    all.sort((a,b)=>a.onset_seconds-b.onset_seconds)
    labels.replaceChildren()
    for(const text of new Set(all.map(e=>e.label))){
      const label=document.createElement('label'), box=document.createElement('input')
      box.type='checkbox';box.value=text;box.disabled=/^(bad|boundary|edge|new segment)/i.test(text);box.checked=!box.disabled && (previous.get(text)??true)
      label.append(box,text+(box.disabled?"（非实验标注）":""));labels.append(label)
    }
    eventTable(el('evCandidate'),all)
  }
  const confirm=el('eventConfirmed'), save=el('evSave'), msg=el('eventMsg')
  let token=0, draft=null
  function tell(text,error=false){msg.classList.remove('hidden');msg.textContent=text;msg.style.color=error?'#ac2020':''}
  function reset(){token++;draft=null;confirm.checked=false;save.disabled=true;diagnostics.replaceChildren();el('evPreviewList').replaceChildren();msg.classList.add('hidden')}
  form.oninput=e=>{if(e.target!==confirm&&!e.target.closest('#evCandidate,#evPreviewList'))reset()}
  checks.onchange=e=>{
    reset()
    if(['external','manual'].includes(e.target.value)&&e.target.checked)
      for(const b of checks.querySelectorAll('input')) if(b!==e.target&&['external','manual'].includes(b.value))b.checked=false
    candidates()
  }
  rows.oninput=e=>{
    if(!e.isTrusted)sync.clear()
    const box=checks.querySelector('[value="'+(e.isTrusted?'manual':'external')+'"]')
    box.checked=true;box.dispatchEvent(new Event('change',{bubbles:true}));reset()
  }
  candidates();reset()
  eventTable(el('eventListTable'),data.events)
  el('eventListTitle').textContent='当前生效事件 · '+data.events.length
  el('eventListPanel').classList.toggle('hidden',!data.events.length)
  el('eventFileDropzone').classList.remove('hidden');form.classList.remove('hidden')
  const post=(op,body)=>api('/api/files/'+id+'/events/'+op,{method:'POST',body:JSON.stringify(body)})
  el('evPreview').onclick=async()=>{
    reset()
    const seq=token
    try{
      const sources=selected()
      const body={sources,revision:data.revision,deduplicate:el('evDup').checked,allow_concurrent:el('evConcurrent').checked}
      if(sources.some(k=>['manual','external'].includes(k))){
        const offset=el('eventOffset').value
        if(!offset.trim()||!Number.isFinite(Number(offset)))throw Error('请明确填写偏移秒数')
        body.offset_seconds=Number(offset)
        body.sync_points=sync.read()
        body.events=rows.value.split(/\r?\n/).flatMap((v,i)=>v.trim()?[readRow(v,i)]:[])
      }
      body.excluded_labels=Array.from(labels.querySelectorAll('input:not(:checked)'),x=>x.value)
      const result=await post('preview',body)
      if(!valid()||token!==seq)return
      if(sources.some(editable))renderAlignment(diagnostics,result.alignment,'预览时间对齐 · 固定偏移 '+body.offset_seconds+' 秒')
      eventTable(el('evPreviewList'),result.events)
      tell('输入 '+result.counts.input+' 条 · 排除 '+result.counts.excluded+' 条 · 预览保留 '+result.events.length+' 条 · 冲突 '+result.conflicts.length+' 处 '+result.conflicts.slice(0,5).map(c=>'采样点 '+c.sample_index).join('、')+' '+result.warnings.slice(0,3).join('；'),!!result.conflicts.length)
      if(!result.conflicts.length){draft={...body,preview_hash:result.preview_hash};save.disabled=false}
    }catch(e){if(valid()&&seq===token)tell(e.message,true)}
  }
  async function commit(body){
    try{await post('confirm',{...body,confirmed:true});if(valid())await reload()}
    catch(e){if(valid())tell(e.message,true)}
  }
  save.onclick=()=>{if(!draft||!confirm.checked)return tell('请预览并勾选确认',true);commit(draft)}
  el('evRevoke').hidden=!data.active_version_id
  el('evRevoke').onclick=()=>{if(window.confirm('撤销当前生效版本？已保存的分析记录会保留。'))commit({revision:data.revision,revoke:true})}
  el('evContinue').onclick=open
  el('evLater').onclick=()=>{later();el('fileTable')?.scrollIntoView({block:'start'})}
  const history=el('evHistory')
  history.replaceChildren(data.history.length?'版本历史':'尚无确认版本')
  for(const v of data.history){
    const line=document.createElement('span')
    line.style.display='block'
    line.textContent=['#'+v.id,new Date(v.created*1000).toLocaleString(),v.sources.map(k=>names[k]).join('+')||'已撤销',
      v.source_id?'来源 #'+v.source_id:null,v.offset_seconds!=null?'偏移 '+v.offset_seconds+' 秒':null,
      v.confirmed_by?'确认账号 #'+v.confirmed_by:null].filter(Boolean).join(' · ')
    history.append(line)
  }
}
