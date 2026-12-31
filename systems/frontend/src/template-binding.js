import {api} from './api/client.js'

const base='/api/paradigm-bindings'
const post=(path,data)=>api(base+path,{method:'POST',body:JSON.stringify(data)})
function add(p,tag,text='',cls=''){
  const n=document.createElement(tag)
  n.textContent=text
  n.className=cls
  p.append(n)
  return n
}
function button(p,text,fn){
  const b=add(p,'button',text)
  b.type='button'
  b.onclick=async()=>{
    b.disabled=true
    try{await fn()}catch(err){add(p,'p',err.message,'tl-error')}
    finally{b.disabled=false}
  }
  return b
}
function pick(p,label,items,value){
  const el=add(add(p,'label',label),'select')
  for(const [id,title] of items)el.add(new Option(title,id))
  if(value!=null)el.value=String(value)
  return el
}
function existing(host,rows,opts,reload,revise){
  for(const b of rows){
    const card=add(host,'section','','te-panel')
    add(card,'h3',(b.plan?'方案 #'+b.plan.id+' · ':'关联 #'+b.binding_id+' · ')+b.file_name+' · '+(b.name||'模板不可用')+' · v'+b.version_number+' · 修订 '+b.revision)
    const h=add(card,'details')
    add(h,'summary','查看修订记录')
    b.history.forEach(x=>add(h,'p','修订 '+x.revision+' · v'+x.number+' · '+new Date(x.created*1000).toLocaleString()))
    if(b.ended){add(card,'p','已解绑 · '+b.reason);continue}
    const actions=add(card,'div','','tl-actions')
    if(b.plan && !b.plan.stale && ['ready','process'].includes(b.plan.assessment.status) && opts.onApply)
      button(actions,'进入预处理',()=>opts.onApply(b.file_id,b.plan)).className='primary'
    else add(card,'p',b.restricted?'使用授权已失效':b.plan?.stale?'事件已变更，请重新核对':
      b.plan?.assessment.reasons.join(' · ')||'仅保存配置，计算未开放','sub')
    if(!b.restricted && revise)button(actions,'修改方案或换版',()=>revise(b))
    if(!b.restricted && !revise)button(actions,'查看范式',async()=>{
      opts.selectLibraryVersion(b.template_id,b.version_id)
      opts.navigateTo('paradigms')
    })
    button(actions,'解绑',async()=>{
      const reason=prompt('仅解除这条记录的关联，历史结果保留。请填写原因并确认。')
      if(!reason?.trim())return
      await post('/'+b.binding_id+'/unbind',{file_id:b.file_id,revision:b.revision,version_id:b.version_id,reason,confirmed:true})
      await reload()
    })
  }
}

export async function mountRecordBindings(host,opts){
  try{
    const {bindings}=await api(base+'?file_id='+opts.fileId)
    host.replaceChildren()
    const panel=add(host,'section','','card')
    add(panel,'h2','记录关联的范式')
    if(!bindings.length)add(panel,'p','暂无关联。可在模板库选择发布版本，也可以在下方单独编排。','sub')
    button(panel,'从模板库关联',()=>{opts.selectLibraryVersion(null,null,opts.fileId);opts.navigateTo('paradigms')})
    existing(panel,bindings,opts,()=>mountRecordBindings(host,opts))
  }catch(e){add(host,'p',e.message,'tl-error')}
}

export async function mountBindings(host,opts){
  const {versions,templateId,files,selectedVersionId}=opts
  const reload=()=>mountBindings(host,opts)
  host.replaceChildren()
  const area=add(host,'section','','card')
  add(area,'h2','关联脑电记录')
  const panel=add(area,'div')
  if(!files.length)button(panel,'上传脑电记录',()=>opts.navigateTo('upload'))
  function setup(old){
    panel.replaceChildren()
    add(panel,'p',old?'正在更新方案 #'+old.binding_id+'，确认后生成新修订。':'选择一条记录和目标。预览不会更改原始数据。','sub')
    const choices=add(panel,'div','','te-grid')
    const file=pick(choices,'脑电记录',[['','请选择记录'],...files.map(f=>[f.id,'#'+f.id+' · '+f.name])],old?.file_id??opts.initialFileId)
    file.disabled=!!old
    const version=pick(choices,'范式版本',versions.map(v=>[v.id,'v'+v.number]),selectedVersionId)
    const details=add(panel,'div')
    if(old)button(panel,'取消修改',()=>setup(null))
    async function load(){
      details.replaceChildren()
      if(!file.value)return
      const form=add(details,'div'),fid=Number(file.value)
      const v=versions.find(v=>v.id===Number(version.value))
      try{
        const record=await api(base+'?file_id='+fid)
        if(!form.isConnected)return
        const targets=v.design.targets
        const select=pick(form,'分析目标',targets.map(t=>[t.id,t.name]),old?.target_id||targets[0].id)
        const settings=add(form,'div')
        function edit(){
          settings.replaceChildren()
          const t=targets.find(x=>x.id===select.value)
          if(!t){add(settings,'p','原目标已删除，请重新选择。');return}
          const prior=old?.target_id===t.id?old.settings:null
          const refs=t.role_ids?.length?t.role_ids:t.role_id?[t.role_id]:[]
          const roles=v.design.roles.filter(r=>refs.includes(r.id))
          const map=[]
          if(refs.length){
            add(settings,'p',record.labels.length?'按本条记录的实际编码指定零点角色。':'没有已确认的事件，请先关联事件。')
            if(!record.labels.length)button(settings,'核对事件',()=>opts.navigateTo('files/'+fid))
            const g=add(settings,'div','','te-grid')
            for(const code of record.labels){
              const matches=roles.filter(r=>r.code===code)
              const chosen=prior?prior.mapping[code]:matches.length===1?matches[0].id:''
              map.push([code,pick(g,code,[['','不使用'],...roles.map(r=>[r.id,r.name])],chosen||'')])
            }
          }
          const fields=add(settings,'div','','te-grid')
          const channels=add(add(fields,'label','关键通道（逗号分隔）'),'input')
          channels.value=(prior?.channels||t.channels||[]).join(', ')
          const windows={}
          if(t.method==='erp')for(const key of ['epoch','baseline']){
            windows[key]=(prior?.[key]||t[key]).map((value,i)=>{
              const n=add(add(fields,'label',(key==='epoch'?'分段':'基线')+(i?'终点':'起点')+'（秒）'),'input')
              n.type='number';n.step='any';n.value=value
              return n
            })
          }
          const separate=old?null:add(add(settings,'label','另存一套独立方案','te-check'),'input')
          if(separate)separate.type='checkbox'
          const output=add(settings,'div')
          let seq=0
          settings.oninput=()=>{seq++;output.replaceChildren()}
          button(settings,'预览关联与差异',async()=>{
            const token=++seq
            output.replaceChildren()
            const body={file_id:fid,version_id:v.id,target_id:t.id,event_version_id:refs.length?record.event_version_id:null,
              mapping:Object.fromEntries(map.filter(([,el])=>el.value).map(([k,el])=>[k,el.value])),
              channels:channels.value.split(/[,，\s]+/).filter(Boolean),save_as:!!separate?.checked}
            if(old)Object.assign(body,{revision:old.revision,binding_id:old.binding_id})
            for(const [k,pair] of Object.entries(windows))body[k]=pair.map(el=>el.valueAsNumber)
            const preview=await post('/preview',body)
            if(seq!==token||!settings.isConnected)return
            add(output,'h3',({ready:'可执行',blocked:'受限，仅保存方案',process:'需核对',review:'需复核',unavailable:'未开放计算'})[preview.assessment.status])
            for(const item of [...preview.changes,...preview.assessment.reasons])add(output,'p',item,'sub')
            button(output,'确认并保存方案',async()=>{
              await post('',{...body,confirmed:true,preview_hash:preview.preview_hash})
              await reload()
            }).className='primary'
          })
        }
        select.onchange=edit
        edit()
      }catch(e){add(form,'p',e.message,'tl-error')}
    }
    file.onchange=version.onchange=load
    load()
    if(old)panel.scrollIntoView({block:'center'})
  }
  if(files.length)setup(null)
  try{
    const {bindings}=await api(base+'?template_id='+templateId)
    existing(area,bindings,opts,reload,setup)
  }catch(e){add(area,'p',e.message,'tl-error')}
}
