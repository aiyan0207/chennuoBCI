import './styles/template-editor.css'
import { mountRecognition } from './template-recognition.js'

const types = {rest:'静息态',mi:'运动想象',me:'运动执行',erp:'事件锁定',oddball:'奇异刺激',ssvep:'稳态视觉诱发',vep:'视觉诱发',aep:'听觉诱发',emotion:'情绪诱发',nback:'工作记忆',go_nogo:'抑制控制',stroop:'注意与冲突',sleep:'睡眠记录',custom:'自定义'}
const methods = {psd:'功率谱密度 PSD',bandpower:'频带功率',erp:'事件相关电位 ERP',erd:'ERD/ERS',mi:'运动想象 MI',me:'运动执行 ME',compare:'MI 与 ME 比较'}
const kinds = {prepare:'准备',cue:'提示',action:'任务',rest:'休息',custom:'自定义'}
const sides = {left:'左侧',right:'右侧',both:'双侧',other:'其他'}
const steps = ['基本信息','实验流程','条件与事件','分析参数','核对发布']
const spectral = t => ['psd','bandpower'].includes(t.method)
const clone = obj => structuredClone(obj)
const uid = () => 'i' + crypto.getRandomValues(new Uint32Array(3)).join('_')
const byId = (arr,id) => arr.find(x=>x.id===id)
const fmt = n => +n.toPrecision(9)
const interval = pair => pair?.length===2 && pair.every(Number.isFinite) && pair[0]<pair[1]
function node(parent,tag,cls='',text='') {
  const el = document.createElement(tag)
  if (cls) el.className = cls
  el.textContent = text
  parent.append(el)
  return el
}
const div = (parent,cls='te-row') => node(parent,'div',cls)
const note = (parent,text) => node(parent,'p','sub',text)
function button(parent,text,action,cls='') {
  const b=node(parent,'button',cls,text)
  b.type='button'
  b.onclick=action
  return b
}
function stage(name='新阶段',seconds=null,kind='custom') { return {id:uid(),name,seconds,kind} }
function target(method) {
  const t={id:uid(),name:methods[method],method,channels:[],condition_ids:[],role_id:null,epoch:null,baseline:null}
  if (spectral(t)) {
    Object.assign(t,{scope:'continuous',window_seconds:2,overlap:0.5,power:'absolute'})
    if (method==='bandpower') t.band=[8,13]
  } else if (method==='compare') Object.assign(t,{left_id:null,right_id:null})
  else if (method==='erp') Object.assign(t,{epoch:[-.2,.8],baseline:[-.2,0]})
  else Object.assign(t,{epoch:[-2,4],baseline:[-2,-1],band:[8,13],power:'percent',output:'both',side:'left',action:'手部运动'})
  return t
}
const generated = d => types[d.type]+' · '+d.targets.map(t=>methods[t.method]).join('、')
function preset(type) {
  const rest=type==='rest', method=rest?'psd':['mi','me'].includes(type)?type:'erp'
  const t=target(method)
  const stages=rest?[stage('静息',60,'rest')]:[stage('准备',2,'prepare'),stage('提示',1,'cue'),stage('任务',4,'action'),stage('休息',3,'rest')]
  const d={schema_version:1,type,description:'',repeats:rest?1:60,stages,conditions:[],roles:[],targets:[t]}
  if (!rest) {
    const c={id:uid(),name:method==='erp'?'目标刺激':'左手',planned:60,minimum:null}
    const r={id:uid(),name:'任务开始',stage_id:stages[2].id,condition_id:c.id,code:'21',kind:'point',anchor:'start',required:true,count:true}
    d.conditions.push(c)
    d.roles.push(r)
    t.role_id=r.id
    t.condition_ids=[c.id]
  }
  d.name=generated(d)
  return d
}

export function mountEditor(host,{design,onSave,onPublish,onBack,onReload,onCopy,startImport=false}) {
  const fresh = !design
  let d=clone(design||preset('rest')), step=startImport?1:0, active=0, condition=0
  let dirty=fresh, saving, busy=false, timer, disposeRecognition, closed=false, generation=0, lastText
  const undo=[], redo=[]
  const root=div(host,'te card')
  const head=div(root), sync=node(head,'span','te-sync',fresh?'新草稿':'已载入草稿')
  const tools=div(head)
  const back=button(tools,'‹ 模板库',()=>leave(false))
  const undoButton=button(tools,'撤销',()=>restore(undo,redo))
  const redoButton=button(tools,'重做',()=>restore(redo,undo))
  button(tools,'保存草稿',()=>save(true))
  button(tools,'保存并退出',()=>leave(true),'primary')
  const errors=div(root,'te-error')
  errors.setAttribute('role','alert')
  sync.setAttribute('role','status')
  const tabs=div(root,'te-tabs')
  const nav=steps.map((name,i)=>button(tabs,(i+1)+'　'+name,()=>go(i)))
  tabs.onkeydown=e=>{
    const i=nav.indexOf(e.target)
    if (i>=0 && ['ArrowRight','ArrowLeft'].includes(e.key)) {
      e.preventDefault()
      go((i+(e.key==='ArrowRight'?1:4))%5)
      nav[step].focus()
    }
  }
  const content=div(root,'te-body')
  const importer=div(root,'te-import')
  const footer=div(root)
  const prev=button(footer,'上一步',()=>go(step-1))
  const total=node(footer,'output','te-total')
  const next=button(footer,'下一步',()=>go(step+1),'primary')
  const publish=button(footer,'发布版本',()=>leave(true,true),'primary')
  function fail(error) {
    sync.textContent=navigator.onLine?'未保存，请核对后重试':'离线未保存'
    errors.textContent=error.message||'无法保存草稿，输入已保留。'
    button(errors,'重试保存',()=>save(true))
    if(onCopy) button(errors,'另存副本',async()=>{
      if (busy) return
      busy=true
      clearTimeout(timer)
      try { await onCopy(clone(d)) } catch(err) {fail(err)} finally {busy=false}
    })
    if(onReload) button(errors,'载入最新版本',()=>{
      if(confirm('放弃未同步的修改并重新载入？')){cleanup();onReload()}
    })
  }
  async function save(force=false) {
    clearTimeout(timer)
    if (saving) {
      const ok=await saving
      return ok && (!dirty || save())
    }
    if (closed || !root.isConnected) return false
    if (!dirty && !force) return true
    const version=generation
    sync.textContent='正在保存…'
    errors.replaceChildren()
    saving=Promise.resolve().then(()=>onSave(clone(d))).then(()=>{
      dirty=version!==generation
      sync.textContent=dirty?'有未保存修改':'已保存 '+new Date().toLocaleTimeString()
      return true
    }).catch(err=>{fail(err);return false}).finally(()=>{saving=null})
    return saving
  }
  async function leave(persist,release=false) {
    if (busy || (release && publish.disabled)) return
    busy=true
    root.inert=true
    try {
      if (persist && !(await save())) return
      if (!persist && dirty && !confirm('离开将丢失尚未保存的修改。继续离开？')) return
      if (release) await onPublish(clone(d))
      cleanup()
      if (!release) onBack()
    } catch(err) {fail(err)} finally {busy=false;root.inert=false}
  }
  function warn(e) {
    if(root.isConnected && dirty && !closed){e.preventDefault();e.returnValue=''}
  }
  function cleanup() {
    closed=true
    clearTimeout(timer)
    window.removeEventListener('beforeunload',warn)
    disposeRecognition?.()
  }
  window.addEventListener('beforeunload',warn)
  function changed() {
    generation++
    dirty=true
    sync.textContent='有未保存修改'
    clearTimeout(timer)
    timer=setTimeout(()=>save(),450)
    summary()
    undoButton.disabled=!undo.length
    redoButton.disabled=!redo.length
  }
  function change(fn,redraw=true,text=null) {
    if (!text || text!==lastText) {
      undo.push(clone(d))
      if (undo.length>50) undo.shift()
    }
    lastText=text
    redo.length=0
    const auto=d.name===generated(d)
    fn()
    if(auto && text?.name!=='name') d.name=generated(d)
    changed()
    if (redraw) draw()
  }
  function restore(from,to) {
    if(!from.length)return
    lastText=null
    to.push(d)
    d=from.pop()
    changed()
    draw()
  }
  function go(index) {
    if(index<0 || index>4 || index===step)return
    if(dirty)save()
    step=index
    draw()
    nav[step].focus()
  }
  function field(parent,title,obj,key,opts={}) {
    const label=node(parent,'label',opts.check?'te-check':'te-field')
    const input=node(label,opts.options?'select':'input')
    input.name=opts.name||String(key)
    input.setAttribute('aria-label',title)
    if(opts.options) {
      for (const [value,label] of Object.entries(opts.options)) input.add(new Option(label,value))
      input.value=obj[key]??''
    } else if(opts.check) {
      input.type='checkbox'
      input.checked=!!obj[key]
    } else {
      if(opts.number) {input.type='number';input.step='any'}
      input.value=opts.list?(obj[key]||[]).join(', '):obj[key]??''
      input.placeholder=opts.placeholder||''
    }
    const caption=node(label,'span','',title)
    if(!opts.check)label.prepend(caption)
    input[opts.options||opts.check?'onchange':'oninput']=()=>{
      const value=opts.check?input.checked:opts.number?(Number.isFinite(input.valueAsNumber)?input.valueAsNumber:null):
        opts.list?input.value.split(/[，,\s]+/).filter(Boolean):input.value
      if(opts.confirm && !opts.confirm(value)){draw();return}
      change(()=>{
        obj[key]=value
        opts.update?.(value)
      },!!opts.options || !!opts.redraw,opts.options||opts.check?null:input)
      opts.after?.()
    }
    return input
  }
  function num(parent,title,obj,key,opts={}) { return field(parent,title,obj,key,{number:true,...opts}) }
  function select(parent,title,obj,key,options,opts={}) {return field(parent,title,obj,key,{options,...opts})}
  const choices=arr=>Object.fromEntries([['','请选择'],...arr.map(x=>[x.id,x.name||'未命名'])])
  function totalSeconds() {
    return d.stages.length && d.stages.every(s=>s.seconds>0&&s.seconds<=86400)?d.stages.reduce((a,s)=>a+s.seconds,0):0
  }
  function summary() {
    const n=totalSeconds()
    total.textContent='单次 '+(n?fmt(n):'—')+' 秒 · 预计共 '+(n&&Number.isInteger(d.repeats)&&d.repeats>0&&d.repeats<=1000000?fmt(n*d.repeats):'—')+' 秒'
  }
  function draw() {
    nav.forEach((b,i)=>b.setAttribute('aria-current',i===step?'step':'false'))
    prev.disabled=step===0
    next.hidden=step===4
    publish.hidden=step!==4
    undoButton.disabled=!undo.length
    redoButton.disabled=!redo.length
    active=Math.max(0,Math.min(active,d.targets.length-1))
    condition=Math.max(0,Math.min(condition,d.conditions.length-1))
    importer.hidden=step!==1
    content.replaceChildren()
    ;[basic,flow,conditions,parameters,review][step]()
    summary()
  }
  function basic() {
    node(content,'h2','','设计一份可复用的实验范式')
    note(content,'默认提供静息态示例。请核对时长、目标与参数。模板中请勿填写姓名、文件路径或实际记录编号。')
    const group=div(content,'te-grid')
    field(group,'范式名称',d,'name')
    select(group,'实验类型',d,'type',types)
    field(group,'实验说明（可选）',d,'description')
    const toolbar=div(content)
    button(toolbar,'恢复自动名称',()=>change(()=>{d.name=generated(d)}))
    button(toolbar,'套用当前类型示例',()=>{
      if(confirm('将替换阶段、重复次数、条件、角色和目标参数。操作后可以撤销。')) {
        change(()=>{
          const base=preset(d.type)
          base.description=d.description
          base.name=d.name
          d=base
        })
      }
    })
    node(content,'h3','','分析目标')
    targetPicker()
    note(content,'可添加多个同类目标。ERP 使用电位基线，连续频谱独立设置谱窗。运动时频与比较暂仅支持设计。')
  }
  function targetPicker() {
    const row=div(content,'te-row te-list')
    d.targets.forEach((t,i)=>{
      const tab=button(row,t.name||methods[t.method],()=>{active=i;draw()})
      tab.setAttribute('aria-pressed',String(i===active))
    })
    const controls=div(content)
    const pick=node(controls,'select')
    pick.setAttribute('aria-label','新增目标类型')
    for (const [value,text] of Object.entries(methods))pick.add(new Option(text,value))
    button(controls,'＋ 添加目标',()=>change(()=>{
      const t=target(pick.value)
      if(d.targets.some(x=>x.name===t.name))t.name+=' '+(d.targets.length+1)
      d.targets.push(t)
      active=d.targets.length-1
    }))
    const t=d.targets[active]
    if(t)button(controls,'删除所选目标',()=>remove(d.targets,t,d.targets.filter(x=>[x.left_id,x.right_id].includes(t.id))))
  }
  function remove(arr,obj,refs) {
    if(!confirm('删除「'+obj.name+'」？'+(refs.length?'以下引用需重新指定才能发布。\n'+refs.map(r=>r.name).join('、'):'')))return
    change(()=>{arr.splice(arr.indexOf(obj),1)})
  }
  function flow() {
    const bar=div(content)
    num(bar,'完整流程重复次数',d,'repeats')
    button(bar,'＋ 添加阶段',()=>change(()=>d.stages.push(stage()))).disabled=d.stages.length>=128
    note(content,'拖动阶段或点击前移、后移。时长均为秒。条件和目标通过固定标识引用阶段。')
    const cards=div(content,'te-cards'), chart=div(content,'te-chart')
    let from
    const move=(i,j)=>{
      change(()=>d.stages.splice(j,0,d.stages.splice(i,1)[0]))
      content.querySelectorAll('.te-stage')[j].focus()
    }
    d.stages.forEach((s,i)=>{
      const card=div(cards,'te-stage')
      card.tabIndex=0
      const handle=node(card,'strong','','⠿  阶段 '+(i+1))
      handle.draggable=true
      handle.ondragstart=e=>{from=i;e.dataTransfer.setData('text/plain',String(i))}
      handle.ondragend=()=>{from=null}
      card.ondragover=e=>e.preventDefault()
      card.ondrop=e=>{e.preventDefault();if(from!=null)move(from,i)}
      const after=()=>timeline(chart)
      field(card,'阶段名称',s,'name',{after,name:'stage_name'})
      select(card,'阶段类型',s,'kind',kinds)
      num(card,'时长（秒）',s,'seconds',{after})
      const actions=div(card)
      button(actions,'前移',()=>move(i,i-1)).disabled=i===0
      button(actions,'后移',()=>move(i,i+1)).disabled=i===d.stages.length-1
      button(actions,'复制',()=>change(()=>d.stages.splice(i+1,0,{...s,id:uid()}))).disabled=d.stages.length>=128
      button(actions,'删除',()=>{
        const refs=d.roles.filter(r=>r.stage_id===s.id)
        remove(d.stages,s,[...refs,...d.targets.filter(t=>refs.some(r=>links(t).includes(r.id)))])
      })
    })
    timeline(chart)
    if(!importer.childElementCount) {
      const details=node(importer,'details')
      node(details,'summary','','从流程文档或语音导入')
      details.open=startImport
      disposeRecognition=mountRecognition(div(details,''),candidate=>{
        if (closed||!root.isConnected||step!==1) return false
        const describe=items=>items.map(s=>s.name+' '+(s.seconds??'未知')+' 秒').join(' → ')
        if(!confirm('原流程 × '+d.repeats+'\n'+describe(d.stages)+'\n导入流程 × '+(candidate.repeats??'待填写')+'\n'+describe(candidate.stages)+'\n替换后须重新指定角色阶段并核对零点与基线，继续？'))return false
        change(()=>{
          d.stages=candidate.stages.map(s=>stage(s.name,s.seconds,s.kind in kinds?s.kind:'custom'))
          d.repeats=candidate.repeats??null
          for(const role of d.roles)role.stage_id=null
        })
        return true
      })
    }
  }
  function links(t) {return t.role_ids?.length?t.role_ids:[t.role_id]}
  function timeline(host,t) {
    host.replaceChildren()
    const n=totalSeconds()
    if (!n) return note(host,'补齐各阶段有效时长后显示时间轴。')
    const role=t && byId(d.roles,links(t)[0])
    const i=role?d.stages.findIndex(s=>s.id===role.stage_id):-1
    const zero=i<0?0:d.stages.slice(0,i+(role.anchor==='end'?1:0)).reduce((a,s)=>a+s.seconds,0)
    const range=[t?.epoch,t?.baseline].filter(interval)
    const left=Math.min(-zero,...range.map(x=>x[0])), right=Math.max(n-zero,...range.map(x=>x[1]))
    const pct=x=>100*x/(right-left)+'%'
    const track=div(host,'te-track')
    function segment(cls,start,end,text) {
      const el=node(track,'span',cls,text)
      el.style.left=pct(start-left)
      el.style.width=pct(end-start)
      el.title=text+' '+fmt(start)+' 至 '+fmt(end)+' 秒'
    }
    let x=-zero
    for (const s of d.stages) {
      segment('te-block',x,x+s.seconds,s.name)
      x+=s.seconds
    }
    if(i>=0) {
      if(interval(t.epoch))segment('te-window',...t.epoch,'分析窗')
      if(interval(t.baseline))segment('te-base',...t.baseline,'基线')
      segment('te-zero',0,0,'')
    }
    note(host,fmt(left)+' 至 '+fmt(right)+' 秒'+(i<0?' · 以流程开始为起点':' · 零点为「'+role.name+'」'+(role.anchor==='end'?'结束':'开始')+' · 紫色为分析窗，黄色为基线'))
    if (i>=0 && interval(t.epoch) && (t.epoch[0]<-zero||t.epoch[1]>n-zero))note(host,'分析窗跨越试次边界，绑定记录后需核实相邻事件。')
  }
  function pair(parent,title,obj,key,after) {
    for(const i of [0,1])num(parent,title+(i?'终点':'起点'),obj[key],i,{after,name:key+i})
  }
  function channels(parent,obj) {
    field(parent,'通道（逗号分隔）',obj,'channels',{list:true,placeholder:'如 C3, C4'})
  }
  function conditions() {
    node(content,'h2','','计划条件与事件角色')
    note(content,'参考编码须在绑定记录后核对。每个有事件的条件只设置一个计数角色，避免把提示和动作重复计数。连续分析可跳过。')
    const tabs=div(content)
    d.conditions.forEach((c,i)=>{
      button(tabs,c.name||'未命名',()=>{condition=i;draw()}).setAttribute('aria-pressed',String(condition===i))
    })
    button(tabs,'＋ 添加条件',()=>change(()=>{
      condition=d.conditions.length
      d.conditions.push({id:uid(),name:'条件 '+(condition+1)})
    }))
    const c=d.conditions[condition]
    if(!c)return
    const grid=div(content,'te-grid')
    field(grid,'条件名称',c,'name',{name:'condition_name'})
    num(grid,'计划试次数',c,'planned')
    num(grid,'最低有效试次数',c,'minimum')
    channels(grid,c)
    field(grid,'动作（可选）',c,'action')
    select(grid,'侧别',c,'side',{'':'未指定',...sides})
    const roles=d.roles.filter(r=>r.condition_id===c.id)
    const bar=div(content)
    button(bar,'＋ 添加角色',()=>change(()=>d.roles.push({id:uid(),name:'角色 '+(roles.length+1),condition_id:c.id,
      stage_id:null,kind:'point',anchor:'start',count:!roles.length,required:true})))
    button(bar,'复制条件',()=>change(()=>{
      const copy={...clone(c),id:uid(),name:c.name+' 副本'}
      condition=d.conditions.length
      d.conditions.push(copy)
      const ids=new Map(roles.map(r=>[r.id,uid()]))
      d.roles.push(...roles.map(r=>({...clone(r),id:ids.get(r.id),condition_id:copy.id,code:'',pair_id:ids.get(r.pair_id)??null})))
    }))
    button(bar,'删除条件',()=>{
      const refs=d.targets.filter(t=>t.condition_ids?.includes(c.id))
      if(confirm('删除条件及其 '+roles.length+' 个角色？需重选条件的目标有 '+(refs.map(x=>x.name).join('、')||'无')))change(()=>{
        d.conditions.splice(condition,1)
        d.roles=d.roles.filter(r=>r.condition_id!==c.id)
      })
    })
    roles.forEach(r=>{
      const card=div(content,'te-panel')
      const group=div(card,'te-grid')
      field(group,'角色名称',r,'name',{name:'role_name'})
      field(group,'参考事件编码',r,'code')
      select(group,'关联阶段',r,'stage_id',choices(d.stages))
      select(group,'标记类型',r,'kind',{point:'点事件',interval:'区间'})
      select(group,'时间锚点',r,'anchor',{start:'开始',end:'结束'})
      if(r.kind==='interval') {
        num(group,'预期时长（秒）',r,'expected_seconds')
        num(group,'时长容差（秒）',r,'tolerance_seconds')
      }
      select(group,'配对角色（可选）',r,'pair_id',choices(roles.filter(x=>x!==r)),{update:v=>{
        if(!v){r.direction=null;r.pair_window=null}
        else if(!r.direction){r.direction='after';r.pair_window=[null,null]}
      }})
      if(r.pair_id) {
        select(group,'配对方向',r,'direction',{before:'之前',after:'之后',trial_id:'试次编号'},{update:v=>{
          r.pair_window=v==='trial_id'?null:r.pair_window||[null,null]
        }})
        if(r.pair_window)pair(group,'配对窗（秒）',r,'pair_window')
      }
      const controls=div(card)
      field(controls,'必须出现',r,'required',{check:true})
      field(controls,'按此角色计数',r,'count',{check:true,redraw:true,update:v=>{
        if(v)roles.filter(x=>x!==r).forEach(x=>{x.count=false})
      }})
      button(controls,'删除角色',()=>remove(d.roles,r,[...roles.filter(x=>x.pair_id===r.id),...d.targets.filter(t=>links(t).includes(r.id))]))
    })
  }
  function parameters() {
    node(content,'h2','','分析目标与推荐参数')
    targetPicker()
    const t=d.targets[active]
    if(!t)return
    const grid=div(content,'te-grid')
    field(grid,'目标名称',t,'name')
    if(t.method==='compare'){
      const candidates=choices(d.targets.filter(x=>x.method!=='compare'))
      select(grid,'被减目标',t,'left_id',candidates)
      select(grid,'减去目标',t,'right_id',candidates)
      note(content,'请核实侧别、动作、单位和频带。实际比较计算暂未开放。')
      return
    }
    channels(grid,t)
    if(spectral(t)){
      select(grid,'分析范围',t,'scope',{continuous:'全程',condition:'按条件',manual:'手工区间'},{update:v=>{
        t.condition_ids=[];t.role_ids=[];t.role_id=null;t.epoch=v==='condition'?[0,1]:null
      }})
      num(grid,'谱窗（秒）',t,'window_seconds')
      num(grid,'重叠比例（0 至小于 1）',t,'overlap')
      select(grid,'功率',t,'power',{absolute:'绝对功率',relative:'相对功率'})
      note(content,'连续 PSD 默认 2 秒谱窗、50% 重叠。自定义谱窗、频带或条件区间可保存设计，计算暂未开放。')
    }else if(t.method!=='erp'){
      select(grid,'功率变化',t,'power',{percent:'百分比',db:'dB'})
      select(grid,'表示方式',t,'output',{hilbert:'Hilbert 曲线',morlet:'Morlet 时频图',both:'两者'})
      select(grid,'侧别',t,'side',sides)
      field(grid,'动作',t,'action')
      note(content,'时频分析和运动比较当前支持设计，计算暂未开放。')
    }else{
      num(grid,'峰峰值拒绝阈值（µV，可选）',t,'reject_uv')
    }
    if(t.band)pair(grid,'频带（Hz）',t,'band')
    if(spectral(t)&&t.scope!=='condition')return
    node(content,'h3','','选择条件与对应零点')
    note(content,'改变锁定角色后，请重新核对分段和基线范围。')
    if(!d.conditions.length)note(content,'请先在「条件与事件」添加条件和角色。')
    const selected=t.condition_ids||[]
    const anchors=links(t)
    const refs=div(content,'te-grid')
    d.conditions.forEach(c=>{
      const pos=selected.indexOf(c.id)
      const choicesForRole=choices(d.roles.filter(r=>r.condition_id===c.id))
      choicesForRole['']='不包含此条件'
      select(refs,c.name,{value:pos<0?'':anchors[pos]},'value',choicesForRole,{update:value=>{
        const ids=[...selected], roles=ids.map((_,i)=>anchors[i]||'')
        if(pos<0&&value){ids.push(c.id);roles.push(value)}
        else if(pos>=0&&!value){ids.splice(pos,1);roles.splice(pos,1)}
        else if(pos>=0)roles[pos]=value
        t.condition_ids=ids
        t.role_ids=roles.length>1?roles:[]
        t.role_id=roles.length===1?roles[0]:null
      }})
    })
    const windows=div(content,'te-grid'), chart=div(content,'te-chart')
    const update=()=>timeline(chart,t)
    if(t.epoch)pair(windows,'分析窗（秒）',t,'epoch',update)
    if(t.baseline)pair(windows,t.method==='erp'?'电位基线（秒）':'功率基线（秒）',t,'baseline',update)
    update()
  }
  function review(){
    node(content,'h2','',d.name||'请补全范式名称')
    note(content,types[d.type]+' · '+d.stages.length+' 个阶段 · 重复 '+(d.repeats??'待填')+' 次')
    if(!d.targets.length)note(content,'请添加至少一个目标。')
    for(const c of d.conditions){
      note(content,c.name+' · 计划 '+(c.planned??'未设')+' · 最低有效 '+(c.minimum??'未设')+
        (c.planned&&c.minimum>c.planned?' · 最低有效数超过计划，请复核':''))
    }
    if(d.conditions.length && d.conditions.every(c=>c.planned) &&
       d.conditions.reduce((s,c)=>s+c.planned,0)!==d.repeats)note(content,'若条件互斥，请复核计划总数与重复次数的差异。')
    for(const t of d.targets){
      const box=div(content,'te-panel')
      node(box,'h3','',t.name+' · '+methods[t.method])
      note(box,links(t).filter(Boolean).map(id=>byId(d.roles,id)?.name||'角色已删除').join('、')||'无事件锁定')
      timeline(box,t)
    }
    publish.disabled=true
    const label=node(content,'label','te-check')
    const check=node(label,'input')
    check.type='checkbox'
    label.append('我已核对时长、条件、分析目标、零点和基线，确认不包含个人信息。发布后本版本固定。')
    check.onchange=()=>{publish.disabled=!check.checked}
  }
  root.addEventListener('template-flush',e=>{e.detail.wait=save()})
  const observer=new MutationObserver(()=>{
    if(!root.isConnected){observer.disconnect(); if(!closed)cleanup()}
  })
  observer.observe(document.getElementById('templateLibrary'),{childList:true,subtree:true})
  draw()
}
