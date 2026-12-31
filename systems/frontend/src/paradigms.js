import './styles/paradigms.css'
import { createFlowCanvas } from './flow-canvas.js'
import { mountFlowImport } from './flow-import.js'
import { draftWriter, waitForDraft } from './flow-draft.js'
export { flushDraft } from './flow-draft.js'

const goals = {continuous:'连续分析', erp:'事件相关电位（ERP）', erd:'ERD / ERS（仅评估）'}
const statuses = {ready:'可执行', process:'建议处理', review:'需确认', blocked:'当前任务不可执行'}
const active = new WeakMap()
let sequence = 0

function node (tag, text, cls) {
  const item = document.createElement(tag)
  item.textContent = text
  if (cls) item.className = cls
  return item
}

export async function renderParadigms (host, id, {api, can, onApply, onTemplate}) {
  const token = ++sequence
  active.set(host, token)
  host.replaceChildren()
  host.classList.add('paradigms')
  if (!id || !can('quality.read')) {
    host.append(node('p', !id ? '请选择脑电记录。' : '查看任务适用性需要质量评估权限。','sub'))
    return
  }
  const url = '/api/files/'+id+'/paradigms'
  const reload = () => renderParadigms(host,id,{api,can,onApply,onTemplate})
  const valid = () => active.get(host) === token
  const heading = node('div','','pg-shortcut')
  const sync = node('div','','pg-sync sub')
  sync.setAttribute('role','status')
  heading.append(node('h2','实验流程编辑器'),sync)
  host.append(heading)
  const note = node('p','正在读取范式与事件版本…','sub')
  host.append(note)
  const failed = await waitForDraft(url)
  if (!valid()) return
  if (failed) {
    const retry = node('button','重试保存')
    retry.onclick = reload
    const discard = node('button','放弃本地修改并读取后台草稿')
    discard.onclick = () => {
      if (window.confirm('放弃尚未同步的修改？')) { failed.discard(); reload() }
    }
    note.replaceChildren('上一次修改未保存，请检查网络或版本冲突。',retry,discard)
    return
  }
  let data
  try {
    data = await api(url)
  } catch (e) {
    if (!valid()) return
    note.textContent = e.message
    const retry = node('button','重新读取')
    retry.onclick = reload
    host.append(retry)
    return
  }
  if (!valid()) return
  const {templates, plans, labels, event_version_id: version} = data
  templates.push({id:'custom',name:'自定义流程',conditions:[],stages:[{name:'准备',kind:'prepare',duration:2}]})
  let draft = data.draft
  const writable = can('event.manage')
  note.textContent = (version == null ? '尚无已确认事件。连续分析仍可使用。' : '已确认事件版本 #'+version+' · '+labels.length+' 种编码。') +
    '阶段时长来自实验设计，不修改原始事件。' + (writable ? '' : '当前仅可预览，保存需要事件管理权限。')
  const panel = node('div','')
  panel.innerHTML = `
    <fieldset>
      <div class="pg-grid">
        <label>工作版本<select name="plan"><option value="">新建方案</option><option value="draft">当前草稿</option></select></label>
        <label>实验范式<select name="template"><option value="">请选择范式</option></select></label>
        <label>方案名称<input name="flow_name" maxlength="80" placeholder="例如 上肢运动实验"></label>
        <label>分析目标<select name="goal"></select></label>
      </div>
      <div class="pg-editor" hidden>
        <div class="pg-canvas"></div>
        <h3>分析设置</h3>
        <p class="sub pg-continuous">连续分析使用完整记录。流程图仅记录实验设计，不会按阶段自动切割信号。</p>
        <div class="pg-grid">
          <label class="pg-event">预计总试次<input name="expected" type="number" min="1" step="1" placeholder="按实际设计填写，可留空"></label>
          <label>关键通道<input name="channels" placeholder="可选，用英文逗号分隔"></label>
        </div>
        <div class="pg-event">
          <h3>事件编码与条件</h3>
          <div class="sub">把代表零点的编码映射为条件，每个匹配标记计一次。未填写的编码跳过。选择零点不会移动原始标记。</div>
          <div class="pg-grid pg-labels"></div>
          <datalist id="pg-conditions-${token}"></datalist>
          <h3 class="pg-window"></h3>
          <div class="pg-grid pg-windows">
            <label>分段开始<input name="epoch_start" type="number" step="any"></label>
            <label>分段结束<input name="epoch_end" type="number" step="any"></label>
            <label>基线开始<input name="baseline_start" type="number" step="any"></label>
            <label>基线结束<input name="baseline_end" type="number" step="any"></label>
          </div>
        </div>
        <label class="pg-confirm"><input type="checkbox" name="confirmed">已按实验记录核对范式、参数和事件含义</label>
        <div class="pg-buttons">
          <button type="button" data-action="preview">预览评估</button>
          <button type="button" data-action="save" class="primary">保存为新方案</button>
          <button type="button" data-action="apply" hidden>应用到预处理</button>
        </div>
      </div>
    </fieldset>
    <div class="pg-message sub" role="status"></div>
    <div class="pg-result" aria-live="polite"></div>`
  host.append(panel)
  const find = selector => panel.querySelector(selector)
  const field = name => find('[name="'+name+'"]')
  const plan = field('plan'), template = field('template'), goal = field('goal')
  const confirm = field('confirmed'), title = field('flow_name')
  const result = find('.pg-result'), msg = find('.pg-message')
  const preview = find('[data-action=preview]'), save = find('[data-action=save]'), apply = find('[data-action=apply]')
  save.hidden = !writable
  for (const t of templates) template.add(new Option(t.name,t.id))
  for (const [value,text] of Object.entries(goals)) goal.add(new Option(text,value))
  const option = p => new Option('#'+p.id+' · '+(p.config.name || templates.find(t=>t.id===p.config.template)?.name)+' · '+goals[p.config.goal]+(p.stale?'（事件已更新）':''),p.id)
  for (const p of plans) plan.add(option(p))
  let mappings = []
  const canvas = createFlowCanvas(find('.pg-canvas'), () => changed())
  plan.options[1].disabled = !draft
  const writer = draftWriter(url,api,draft?.revision ?? 0,(status,error,saved) => {
    if (!valid()) return
    sync.textContent = status
    if (saved) draft = saved
    if (error) {
      const retry = node('button','重试')
      retry.onclick = writer.flush
      const reset = node('button','放弃修改并重新加载')
      reset.onclick = () => {
        if (window.confirm('放弃未保存的修改并读取后台版本？')) { writer.discard(); reload() }
      }
      sync.append(retry, reset)
    }
  })
  const isEvent = () => goal.value !== 'continuous'
  function clearResult () {
    result.replaceChildren()
    msg.replaceChildren()
    apply.hidden = true
    apply.onclick = null
  }
  function showAssessment (a, saved) {
    clearResult()
    const color = a.status==='ready'?'good':a.status==='blocked'?'bad':'warn'
    const heading = node('div','','pg-buttons')
    heading.append(node('b',saved ? '方案 #'+saved.id+' · 保存时评估' : '本次预览'),node('span',statuses[a.status],'status '+color))
    result.append(heading)
    if (isEvent()) {
      result.append(node('p','预计试次 '+(a.expected??'未设置')+'　实际匹配 '+(a.actual??'未知')+'　可完整分段 '+(a.usable??'未知')))
      const counts = Object.entries(a.counts||{}).map(([k,n])=>k+' '+n+' 次')
      if (counts.length) result.append(node('div',counts.join(' · '),'sub'))
    }
    const list = node('ul','')
    for (const reason of a.reasons) list.append(node('li',reason))
    result.append(list)
    if (!saved) return
    if (saved.stale) {
      msg.textContent = '事件版本已变更，以下为历史评估。请按当前事件重新核对映射并另存方案。'
    } else if (saved.config.goal==='erd') {
      msg.textContent = '本阶段仅评估 ERD / ERS 的适用性。'
    } else if (!can('processing.read') || (saved.config.goal==='erp' && !can('analysis.erp'))) {
      msg.textContent = '当前账号缺少预处理或 ERP 权限。'
    } else if (saved.config.confirmed && ['ready','process'].includes(a.status)) {
      apply.hidden = false
      apply.onclick = () => { if (valid()) onApply(saved) }
    }
  }
  function windows (config) {
    for (const el of panel.querySelectorAll('.pg-event')) el.hidden = !isEvent()
    find('.pg-window').textContent = (goal.value==='erd'?'时频功率基线':'ERP 电位基线')+'与分段（相对零点，秒）'
    const erd = goal.value==='erd'
    const [lo,hi] = config?.epoch ?? (erd ? [-2,5] : [-0.2,0.8])
    const [a,b] = config?.baseline ?? (erd ? [-2,-1] : [-0.2,0])
    field('epoch_start').value=lo ?? ''
    field('epoch_end').value=hi ?? ''
    field('baseline_start').value=a ?? ''
    field('baseline_end').value=b ?? ''
    find('.pg-continuous').hidden = isEvent()
  }
  function edit (saved) {
    clearResult()
    const config = saved?.config
    const t = templates.find(t=>t.id===template.value)
    find('.pg-editor').hidden = !t
    goal.disabled = !t
    title.disabled = !t
    if (!t) title.value = ''
    if (!t) return
    goal.value = config?.goal ?? (t.id==='rest'?'continuous':'erp')
    confirm.checked = !!config?.confirmed && !saved.stale
    field('expected').value = config?.expected ?? ''
    field('channels').value = (config?.channels??[]).join(', ')
    title.value = config?.name ?? t.name
    canvas.set({stages:config?.stages ?? t.stages, repeats:config ? config.repeats : 1,
      lock_stage:config?.lock_stage ?? (t.id==='execution'||t.id==='imagery'?1:0)})
    const conditions = find('datalist')
    conditions.replaceChildren(...t.conditions.map(c=>new Option(c,c)))
    const labelHost = find('.pg-labels')
    labelHost.replaceChildren()
    mappings = labels.map(code=>{
      const label = node('label',code)
      const input = node('input','')
      input.placeholder = '选择或输入条件名'
      input.setAttribute('list',conditions.id)
      input.dataset.eventLabel = code
      if (config && Object.hasOwn(config.mapping ?? {},code)) input.value = config.mapping[code]
      label.append(input)
      labelHost.append(label)
      return input
    })
    if (!labels.length) labelHost.append(node('span','请先在事件管理中确认事件，或改用连续分析。','sub'))
    windows(config)
    if (saved?.assessment) showAssessment(saved.assessment,saved)
    else if (saved?.stale) msg.textContent = '事件已更新。请按当前事件重新核对映射、零点和时间窗。'
  }
  const convert=node('button','将已保存方案另存为模板')
  convert.type='button'
  if(can('paradigm.edit') && onTemplate) heading.append(convert)
  convert.onclick=async()=>{
    const saved=plans.find(p=>String(p.id)===plan.value)
    if(!saved)return
    const c=saved.config
    if(!confirm('仅复制已保存的阶段名称、时长、重复次数和推荐窗口。请确认阶段名称无个人信息。事件、通道和结果不会复制，条件和零点需重新核对。'))return
    convert.disabled=true
    try{
      const method=c.goal==='continuous'?'psd':c.goal
      const target={id:'target1',name:method.toUpperCase(),method,channels:[],condition_ids:[]}
      if(method==='psd')target.scope='continuous'
      else Object.assign(target,{epoch:c.epoch,baseline:c.baseline})
      const design={type:'custom',name:'待核对流程',repeats:c.repeats,
        stages:c.stages.map((s,i)=>({id:'stage'+i,name:s.name,seconds:s.duration,kind:'custom'})),
        roles:[],conditions:[],targets:[target]}
      const v=await api('/api/paradigms/templates',{method:'POST',body:JSON.stringify({design})})
      if(valid())onTemplate(v)
    }catch(e){note.textContent=e.message}finally{convert.disabled=false}
  }
  plan.onchange = () => {
    convert.hidden=!plans.some(p=>String(p.id)===plan.value)
    const saved = plan.value==='draft' ? writer.pending ?? draft : plans.find(p=>String(p.id)===plan.value)
    if (saved && plan.value==='draft') saved.stale = saved.config.goal!=='continuous' && saved.event_version_id!==version
    template.value = saved?.config.template ?? ''
    edit(saved)
  }
  template.onchange = () => {
    if (writable && (writer.pending || draft) && template.value &&
        !window.confirm('切换模板将替换本记录的工作草稿。已保存的正式方案会保留。继续吗？')) {
      plan.onchange()
      return
    }
    plan.value=''
    edit()
    if (template.value) changed()
  }
  goal.onchange = () => { windows(); changed() }
  panel.oninput = e => {
    if ([template,plan,goal].includes(e.target) || e.target.closest('.pg-canvas')) return
    changed(e.target === confirm)
  }
  function changed (checking=false) {
    clearResult()
    if (!checking) confirm.checked=false
    if (!writable) return
    plan.options[1].disabled = false
    plan.value = 'draft'
    writer.change(configFromInputs(true),isEvent()?version:null)
  }
  function configFromInputs (partial=false) {
    const expected = field('expected')
    const range = name => [field(name+'_start').valueAsNumber,field(name+'_end').valueAsNumber]
    const config = {
      template:template.value, goal:goal.value, confirmed:confirm.checked,
      name:title.value.trim(), ...canvas.get(),
      channels:field('channels').value.split(/[,，]/).map(v=>v.trim()).filter(Boolean),
      mapping:isEvent()?Object.fromEntries(mappings.filter(x=>x.value.trim()).map(x=>[x.dataset.eventLabel,x.value.trim()])):{},
      expected:isEvent() && expected.value ? expected.valueAsNumber : null,
      epoch:isEvent()?range('epoch'):null, baseline:isEvent()?range('baseline'):null
    }
    if (partial) return config
    if (!config.name) throw Error('请填写方案名称。')
    if (!config.stages.length || config.stages.some(s=>!s.name.trim() || !(s.duration>0))) throw Error('请填写阶段名称和大于零的时长。')
    if (!Number.isInteger(config.repeats) || config.repeats<1) throw Error('重复次数应为正整数。')
    if (isEvent() && !expected.checkValidity()) throw Error('预计试次应为正整数或留空。')
    if (isEvent() && ![...config.epoch,...config.baseline].every(Number.isFinite)) throw Error('请完整填写分段和基线起止时间。')
    return config
  }
  async function submit (savePlan) {
    clearResult()
    const form = find('fieldset')
    try {
      const body = JSON.stringify({config:configFromInputs(),event_version_id:version})
      form.disabled = true
      if (savePlan) {
        await writer.flush()
        if (writer.dirty || !valid()) return
      }
      msg.textContent = savePlan?'正在保存…':'正在评估…'
      const response = await api(url+(savePlan?'':'/preview'),{method:'POST',body})
      if (!valid()) return
      if (savePlan) {
        plans.unshift(response)
        plan.add(option(response),2)
        plan.value = response.id
        convert.hidden=false
        showAssessment(response.assessment,response)
      } else showAssessment(response)
    } catch (e) {
      if (!valid()) return
      const retry = node('button','重新加载方案')
      retry.onclick = reload
      msg.replaceChildren(e.message,' ',retry)
    } finally { form.disabled = false }
  }
  preview.onclick = () => submit(false)
  save.onclick = () => submit(true)
  if (writable) mountFlowImport(panel, api, url, (flow) => {
    if (!valid() || find('fieldset').disabled) return false
    if ((template.value || writer.pending || draft) &&
        !window.confirm('将用识别结果替换工作草稿并清空原事件映射。正式方案会保留。继续吗？')) return false
    template.value = 'custom'
    edit({config:{...flow, template:'custom',goal:goal.disabled?'continuous':goal.value,confirmed:false}})
    changed()
    return true
  })
  sync.textContent = writable ? (draft ? '已恢复草稿 · 版本 '+draft.revision : '编辑后自动保存草稿') : '仅预览'
  plan.value = draft ? 'draft' : plans[0]?.id ?? ''
  plan.onchange()
}
