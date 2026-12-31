import './styles/quality-workbench.css'

const labels={highpass:'高通',lowpass:'低通',notch:'陷波'}
const names={psd:'连续 PSD',bandpower:'频带功率',erp:'事件相关电位 ERP',clean:'仅连续清理'}
const states={ready:'可执行',process:'建议处理',review:'需确认',blocked:'不可执行'}
function el(p,tag,text='',cls=''){
  const n=document.createElement(tag)
  n.className=cls
  n.textContent=text
  p.append(n)
  return n
}
function button(p,title,click,cls=''){
  const b=el(p,'button',title,cls)
  b.type='button'
  b.onclick=click
  return b
}
function check(p,title,value){
  const label=el(p,'label',title,'qw-check')
  const n=document.createElement('input')
  n.type='checkbox'
  n.checked=value
  label.prepend(n)
  return n
}
function metrics(host,e){
  el(host,'p',e.rule+' · 可测项覆盖率 '+e.coverage_percent+'% · '+e.samples+' 个采样点 / 通道','sub')
  el(host,'p',e.suppression_reason)
  const grid=el(host,'div','','qw-grid')
  for(const m of e.metrics){
    const box=el(grid,'div','','qw-card '+m.status)
    el(box,'span',m.label)
    el(box,'strong',m.value==null?'不可评':m.value+' '+m.unit)
    el(box,'small',m.reason)
  }
  for(const w of e.warnings)el(host,'p',w,'sub')
  if(e.flat_intervals.length){
    const d=el(host,'details')
    el(d,'summary','查看平直区间')
    for(const s of e.flat_intervals)el(d,'div',s.channel+' · '+s.start_seconds+' – '+s.end_seconds+' 秒')
  }
}
export async function mountQuality(host,opts){
  const {id,api,can,navigateTo,onApply,params,planId}=opts
  host.replaceChildren()
  const root=el(host,'div','','qw')
  const base='/api/files/'+id+'/quality'
  const post=(path,data)=>api(base+path,{method:'POST',body:JSON.stringify(data)})
  const status=el(root,'div','正在读取原始样本和质量证据…','sub')
  status.setAttribute('role','status')
  let data
  try{data=await api(base)}catch(e){
    status.textContent=e.message
    button(root,'重试',()=>mountQuality(host,opts))
    return
  }
  if(!root.isConnected)return
  status.remove()
  metrics(root,data.evidence)
  if(can('recording.read'))button(root,'回看原始波形与事件',()=>navigateTo('files/'+id))
  const reviews=el(root,'details')
  el(reviews,'summary','通道人工复核 · '+data.reviews.length+' 条记录')
  el(reviews,'p','复核意见独立留存，不自动剔除通道。提交后需重新评估，尚未保存的配置将重置。','sub')
  const verdict={suspect:'疑似异常',keep:'建议保留',undo:'撤销意见'}
  if(can('quality.review')){
    const form=el(reviews,'div','','qw-grid')
    const channel=el(el(form,'label','通道'),'select')
    for(const name of data.channels)channel.add(new Option(name,name))
    const decision=el(el(form,'label','复核意见'),'select')
    for(const [k,v] of Object.entries(verdict))decision.add(new Option(v,k))
    const reason=el(el(form,'label','复核原因'),'input')
    reason.maxLength=250
    const msg=el(reviews,'p')
    button(reviews,'提交复核',async()=>{
      const last=data.reviews.find(x=>x.channel===channel.value)
      if(!reason.value.trim()){msg.textContent='请填写复核原因';return}
      if(!confirm('确认保存意见并重新加载当前记录？'))return
      try{
        await post('/reviews',{source:data.source,channel:channel.value,decision:decision.value,reason:reason.value,previous:last?.id??null})
        if(root.isConnected)mountQuality(host,opts)
      }catch(e){msg.textContent=e.message}
    })
  }
  for(const x of data.reviews)el(reviews,'p',new Date(x.created*1000).toLocaleString()+' · '+x.channel+' · '+verdict[x.decision]+' · '+x.reason)
  el(root,'h2','按目标评估')
  el(root,'p','同步证据 · '+(data.timing.trusted?'可信点最大绝对残差 '+Number(data.timing.residual_ms.toFixed(4))+' ms':'没有可信同步残差')+'。同步容差仅用于事件目标。','sub')
  const fields=el(root,'div')
  const grid=el(fields,'div','','qw-grid')
  const plan=el(el(grid,'label','记录方案'),'select')
  plan.add(new Option('不关联方案',''))
  for(const p of data.plans){
    const o=new Option('#'+p.id+' '+p.name+(p.stale?' · 事件已更新':''),p.id)
    o.disabled=p.stale
    plan.add(o)
    if(p.id===planId&&!p.stale)plan.value=p.id
  }
  const inputs={},decisions={},origins={}
  for(const [k,title] of Object.entries({...labels,tolerance_ms:'同步容差（ms）',minimum:'每条件最低试次'})){
    const n=inputs[k]=el(el(grid,'label',title+(labels[k]?'（Hz）':'')),'input')
    n.type='number';n.step=k==='minimum'?'1':'any';n.min=k==='minimum'?'1':'0'
    n.value=params[k]??''
    n.placeholder=labels[k]?'0 表示关闭':'未设置'
    if(labels[k])n.oninput=()=>{decisions[k]='manual'}
  }
  const methods=el(fields,'div','','qw-row'),chosen={}
  for(const [k,title] of Object.entries(names)){
    const n=chosen[k]=check(methods,title,k==='psd'||(k==='erp'&&data.plans.some(p=>p.id===planId&&p.goal==='erp')))
    n.oninput=()=>{if(n.checked)for(const [other,item] of Object.entries(chosen))if(other!==k&&(k==='clean'||other==='clean'))item.checked=false}
  }
  const pair=el(fields,'details')
  el(pair,'summary','ERP 配对标记检查（可选）')
  el(pair,'p','以锁定点为 0 秒，填写另一标记的编码和相对出现范围。仅检查唯一配对，不自动删除试次。','sub')
  const extra=el(pair,'div','','qw-grid')
  const code=el(el(extra,'label','配对编码'),'input')
  const start=el(el(extra,'label','起点（秒）'),'input')
  const end=el(el(extra,'label','终点（秒）'),'input')
  start.type=end.type='number'
  start.step=end.step='any'
  const notice=el(root,'div','','sub')
  notice.setAttribute('aria-live','polite')
  const output=el(root,'div'),history=el(root,'section')
  let seq=0,timer
  function renderHistory(){
    history.replaceChildren()
    el(history,'h2','历史评估')
    if(!data.snapshots.length)el(history,'p','暂无评估快照','sub')
    for(const item of data.snapshots){
      const d=el(history,'details')
      el(d,'summary','#'+item.id+' · '+new Date(item.created*1000).toLocaleString()+' · '+(item.scope.map(m=>names[m]).join('、')||'仅评估'))
      const area=el(d,'div')
      d.ontoggle=async()=>{
        if(!d.open||area.childElementCount)return
        try{
          const saved=await api(base+'/snapshots/'+item.id)
          el(area,'p',saved.input.source===data.source?'与当前记录及事件修订一致':'历史修订，仅供追溯')
          el(area,'p',Object.entries(saved.input.params).map(([k,v])=>labels[k]+' '+v+' Hz '+({manual:'手动',accepted:'采纳',rejected:'拒绝'}[saved.decisions[k]]||'')).join(' · '))
          for(const [k,x] of Object.entries(saved.origins||{}))el(area,'p',labels[k]+' '+x.original[k]+' → '+x.advice.value+' Hz · '+x.advice.basis+' · '+x.advice.risk)
          for(const t of saved.result.targets)el(area,'p',t.label+' · '+states[t.status]+' '+t.reasons.join('，'))
          metrics(area,saved.evidence)
        }catch(e){area.textContent=e.message}
      }
    }
  }
  renderHistory()
  if(!can('quality.run')){
    fields.remove()
    notice.textContent='当前为只读模式，可查看历史评估。'
    return
  }
  function refresh(delay=240){
    const turn=++seq
    clearTimeout(timer)
    output.replaceChildren()
    notice.textContent='正在复核…'
    timer=setTimeout(async()=>{
      const methods=Object.keys(chosen).filter(k=>chosen[k].checked)
      if(!methods.length){notice.textContent='请选择评估目标';return}
      for(const n of Object.values(inputs))if(!n.validity.valid){notice.textContent='请核对数值范围';return}
      const paired=methods.includes('erp')&&code.value.trim()
      if(paired&&(!start.value||!end.value||start.valueAsNumber>=end.valueAsNumber)){
        notice.textContent='请填写有效配对时间窗';return
      }
      const body={pair:paired?{code:code.value.trim(),start:start.valueAsNumber,end:end.valueAsNumber}:null,source:data.source,plan_id:Number(plan.value)||null,methods,
        params:Object.fromEntries(Object.keys(labels).map(k=>[k,Number(inputs[k].value)])),
        tolerance_ms:inputs.tolerance_ms.value===''?null:inputs.tolerance_ms.valueAsNumber,
        minimum:inputs.minimum.valueAsNumber||null}
      try{
        const result=await post('/preview',body)
        if(turn!==seq||!root.isConnected)return
        notice.textContent=result.warnings.join(' · ')||'已复核当前配置。预计试次数未扣除处理后拒绝的试次。'
        draw(body,result,turn)
      }catch(e){if(turn===seq)notice.textContent=e.message}
    },delay)
  }
  fields.oninput=e=>{
    if(e.target===plan||Object.values(chosen).includes(e.target)){
      for(const k of Object.keys(decisions))if(decisions[k]!=='manual')delete decisions[k]
    }
    refresh()
  }
  function draw(body,result,turn){
    const run={}
    for(const t of result.targets){
      const row=el(output,'section','','qw-card '+t.status)
      el(row,'strong',t.label+' · '+states[t.status])
      if(t.pairs!=null)el(row,'p','唯一配对 '+t.pairs+' 次')
      if(t.estimated)el(row,'p',t.markers+' 条标记 · '+Object.keys(t.counts).map(c=>c+' 匹配 '+t.counts[c]+'，预计可用 '+t.estimated[c]).join(' · '))
      for(const r of t.reasons)el(row,'div',r)
      if(inputs[t.field])button(row,'调整'+labels[t.field],()=>inputs[t.field].focus())
      if(['events','plan'].includes(t.field)&&can('quality.read')&&(can('recording.read')||can('processing.read')))
        button(row,'核对方案与事件',()=>navigateTo('paradigms/'+id))
      if(['process','ready'].includes(t.status)&&can('analysis.run')&&can('processing.read')&&can('processing.filter')&&(t.id==='clean'||can('analysis.'+t.id)))
        run[t.id]=check(row,'确认以上限制并纳入计算',false)
    }
    el(output,'h2','参数建议')
    const list=result.recommendations
    if(!list.length)el(output,'p','当前证据未产生可用建议，可手动调整参数。','sub')
    function accept(a){
      origins[a.field]={...body.params}
      inputs[a.field].value=a.value
      decisions[a.field]='accepted'
      refresh(0)
    }
    for(const a of list){
      const row=el(output,'section','','qw-card')
      el(row,'strong',labels[a.field]+' '+body.params[a.field]+' → '+a.value+' Hz')
      el(row,'p',a.range+' · '+a.basis+' · 影响 '+a.targets.map(k=>names[k]).join('、'))
      el(row,'p','保留原值的风险 · '+a.risk)
      button(row,'采纳并复核',()=>accept(a))
      const b=button(row,decisions[a.field]==='rejected'?'已拒绝':'拒绝',()=>{origins[a.field]={...body.params};decisions[a.field]='rejected';b.textContent='已拒绝'})
    }
    if(list.length)button(output,'批量预览',()=>{
      const eligible=list.filter(a=>!['manual','rejected'].includes(decisions[a.field]))
      if(!eligible.length){notice.textContent='已跳过手动修改和拒绝的参数';return}
      if(confirm('跳过手改与拒绝项，确认采纳以下建议？\n'+eligible.map(a=>labels[a.field]+' → '+a.value+' Hz').join('\n')))eligible.forEach(accept)
    })
    for(const [key,state] of Object.entries(decisions)){
      if(!origins[key]||state==='manual')continue
      button(output,'撤销'+labels[key]+(state==='accepted'?'采纳':'拒绝'),()=>{
        if(state==='accepted')inputs[key].value=origins[key][key]
        delete decisions[key]
        delete origins[key]
        refresh(0)
      })
    }
    const actions=el(output,'div','','qw-row')
    const msg=el(output,'div','','sub')
    msg.setAttribute('role','status')
    async function save(apply){
      const scope=apply?Object.keys(run).filter(k=>run[k].checked):[]
      if(apply&&!scope.length){msg.textContent='请先勾选纳入计算的目标';return}
      actions.inert=true
      fields.inert=true
      output.inert=true
      try{
        const s=await post('/snapshots',{...body,scope,token:result.token,confirmed:true,decisions,origins})
        if(seq!==turn||!root.isConnected)return
        data.snapshots=[s,...data.snapshots.filter(x=>x.id!==s.id)]
        renderHistory()
        msg.textContent='评估 #'+s.id+' 已保存，未创建计算任务。'
        if(apply)onApply(s)
      }catch(e){msg.textContent=e.message}
      finally{actions.inert=fields.inert=output.inert=false}
    }
    button(actions,'仅保存评估',()=>save(false))
    if(Object.keys(run).length)button(actions,'保存并进入预处理',()=>save(true),'primary')
  }
  refresh(0)
}
