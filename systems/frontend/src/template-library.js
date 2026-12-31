import './styles/template-library.css'
import {api} from './api/client.js'
import {mountEditor} from './template-editor.js'
import {mountBindings} from './template-binding.js'

const base = '/api/paradigms'
const reviewURL = '/api/admin/paradigm-reviews'
const methods = {erp:'ERP',psd:'PSD',bandpower:'频带功率',erd:'ERD / ERS',mi:'运动想象',me:'运动执行',compare:'MI / ME 比较'}
const kinds = {rest:'静息态',motor:'运动',mi:'运动想象',me:'运动执行',erp:'事件锁定',oddball:'奇异刺激',ssvep:'稳态视觉诱发',vep:'视觉诱发',aep:'听觉诱发',emotion:'情绪诱发',nback:'工作记忆',go_nogo:'抑制控制',stroop:'注意与冲突',sleep:'睡眠记录',custom:'自定义',other:'其他'}
const states = {published:'已发布',draft:'草稿',archived:'已归档',active:'正常',pending:'待审核',approved:'已公开',rejected:'已驳回',expired:'已失效',withdrawn:'已撤回'}
const rights = {view:'查看',use:'使用',copy:'复制',edit:'协作编辑'}
const status = v => (v.number ? 'v'+v.number+' · ' : '') + states[v.state]
const byNumber = (a,b) => b.number-a.number
const stamp = time => time ? new Date(time*1000).toLocaleString('zh-CN') : '—'
const get = path => api(base+path)
const send = (path, body, method='POST') => api(base+path,{method,body:JSON.stringify(body)})
function element(tag, text='', cls='') {
  const e = document.createElement(tag)
  if (cls) e.className = cls
  e.textContent = text
  return e
}
const block = (cls='tl-actions') => element('div','',cls)
const note = text => element('p',text,'sub')
function button(text, action, cls='') {
  const b = element('button',text,cls)
  b.type = 'button'
  b.onclick = async () => {
    b.disabled = true
    try { await action(b) }
    catch (e) {
      const box = b.closest('dialog')?.querySelector('[role=alert]') || document.querySelector('#templateLibrary [role=alert]')
      if (box) { box.textContent = e.message; box.scrollIntoView({block:'nearest'}) }
    } finally { b.disabled = false }
  }
  return b
}
function selector(title, options, selected, change) {
  const input = element('select')
  input.setAttribute('aria-label',title)
  for (const [k,v] of Object.entries(options)) input.add(new Option(v,k))
  input.value = selected
  input.onchange = () => change(input.value)
  return input
}
function summary(d) {
  const area = block('tl-summary')
  const stages = d.stages || [], roles = d.roles || [], conditions = d.conditions || []
  const find = (rows,id) => rows.find(r => r.id === id)?.name || '待核对'
  const complete = stages.length && stages.every(s => Number(s.seconds)>0)
  const seconds = complete ? Number(stages.reduce((sum,s)=>sum+Number(s.seconds),0).toFixed(6)) : null
  const line = block('tl-track')
  for (const s of stages) line.append(element('span',(s.name || '未命名')+' · '+(s.seconds ?? '待填')+' 秒'))
  area.append(element('h3','实验流程'),note([kinds[d.type] || d.type,d.description].filter(Boolean).join(' · ')),line,
    note(complete && d.repeats ? '单次 '+seconds+' 秒 × '+d.repeats+' 次，预计 '+Number((seconds*d.repeats).toFixed(6))+' 秒' : '待补全时长或次数'))
  area.append(element('h3','条件与参考事件'))
  if (!conditions.length) area.append(note('未配置条件'))
  for (const c of conditions) {
    area.append(element('strong',c.name+' · 计划 '+(c.planned ?? '未设')+' · 最低有效 '+(c.minimum ?? '未设')))
    for (const r of roles.filter(r => r.condition_id===c.id)) area.append(note([
      r.name,'编码 '+(r.code || '待核对'),find(stages,r.stage_id)+(r.anchor==='end'?'结束':'开始'),
      r.kind==='interval'?'区间':'时间点',r.count?'计数锚点':'',r.required?'必需':'可选'
    ].filter(Boolean).join(' · ')))
  }
  area.append(element('h3','分析目标与推荐参数'))
  for (const t of d.targets || []) {
    area.append(element('strong',[t.name, methods[t.method] || t.method].filter(Boolean).join(' · ')))
    const params = [
      {continuous:'全程',condition:'条件区间',manual:'手工区间'}[t.scope],
      (t.condition_ids || []).map(id=>find(conditions,id)).join('、'),
      t.role_id && '零点 '+find(roles,t.role_id),
      t.epoch && '分段 '+t.epoch.join(' 至 ')+' 秒',
      t.baseline && (t.method==='erp'?'电位基线 ':'功率基线 ')+t.baseline.join(' 至 ')+' 秒',
      t.channels?.join('、'), t.band && t.band.join('–')+' Hz',
      t.window_seconds && '谱窗 '+t.window_seconds+' 秒',
      t.overlap != null && '重叠比例 '+t.overlap,t.action,t.side,t.output,t.power,
      t.left_id && find(d.targets,t.left_id)+' 对比 '+find(d.targets,t.right_id)
    ]
    area.append(note(params.filter(Boolean).join(' · ') || '未配置推荐参数'))
  }
  return area
}

let pendingVersion, user, filter, current
export function selectLibraryVersion(templateId,versionId,fileId) { pendingVersion = {templateId,versionId,fileId} }
const defaults = () => ({search:'',template:'active',state:'',type:'',method:'',page:1,size:10})

export function renderLibrary({can,account,files,navigateTo,onApply}) {
  const root = document.getElementById('templateLibrary')
  if (!root) return
  if (!filter || user !== account.id) { filter = defaults(); user = account.id }
  const token = current = Symbol()
  const valid = () => token === current && root.isConnected
  const edit = can('paradigm.edit'), share = can('paradigm.share')
  const bind = can('paradigm.bind') && can('recording.read')
  const alert = element('p','','tl-error')
  alert.setAttribute('role','alert')
  let library = [], focused, scroll=0
  function screen() {
    const area = block('tl-screen')
    alert.textContent = ''
    root.replaceChildren(alert,area)
    return area
  }
  function dialog(label) {
    const modal = element('dialog','','tl-modal')
    modal.setAttribute('aria-label',label)
    const msg = element('p','','tl-error')
    msg.setAttribute('role','alert')
    modal.append(element('h2',label),msg)
    root.append(modal)
    modal.onclose = () => modal.remove()
    modal.showModal()
    return modal
  }
  async function reload(templateId, versionId, focus=false) {
    if (!valid()) return
    const area = screen()
    area.append(note('正在读取范式库…'))
    try {
      const result = await get('/templates')
      if (!valid() || !area.isConnected) return
      library = result.items
      const item = library.find(t => t.id===templateId)
      if (item) detail(item,versionId,focus)
      else list()
    } catch(e) {
      if (valid() && area.isConnected) area.replaceChildren(note(e.message),button('重新加载',()=>reload(templateId,versionId,focus)))
    }
  }
  function editor(v=null,startImport=false) {
    const host = screen()
    let version = v, saved = JSON.stringify(v?.design)
    const createId = crypto.getRandomValues(new Uint32Array(4)).join('-')
    const alive = () => valid() && host.isConnected
    const save = async design => {
      if (!alive()) throw Error('编辑器已关闭')
      version = version ? await send('/versions/'+version.id,{revision:version.revision,design},'PUT') : await send('/templates',{design,request_id:createId})
      saved = JSON.stringify(design)
      return version
    }
    mountEditor(host,{
      design:v ? structuredClone(v.design) : null,startImport,
      onSave:save,
      onBack:()=>alive() && reload(),
      onCopy:async design=>{
        const copy = await send('/templates',{design})
        if (alive()) editor(copy)
      },
      onReload:async () => {
        if (!version) return
        const fresh = await get('/versions/'+version.id)
        if (alive()) fresh.state==='draft' ? editor(fresh) : reload(fresh.template_id,fresh.id)
      },
      onPublish:async design=>{
        if (!version || saved!==JSON.stringify(design)) await save(design)
        if (!alive()) return
        const published = await send('/versions/'+version.id+'/publish',{revision:version.revision,confirmed:true,request_id:createId+'-publish-'+version.revision})
        if (alive()) await reload(published.template_id,published.id)
      }
    })
  }
  function list() {
    const area = screen()
    const head = block('tl-head'), actions = block(), tools = block('tl-filters'), table = block('tl-table'), pager = block('tl-pager')
    const title = element('h2','实验范式库')
    title.tabIndex = -1
    if (share) actions.append(button('我的公开申请',()=>reviews(false)))
    if (account.role==='admin') actions.append(button('公开审核',()=>reviews(true)))
    if (edit) actions.append(button('从文件创建',()=>editor(null,true)),button('＋ 新建范式',()=>editor(),'primary'))
    head.append(title,actions)
    const search = element('input')
    search.type='search'
    search.placeholder='搜索名称或编号'
    search.setAttribute('aria-label',search.placeholder)
    search.value=filter.search
    function set(key,value) { filter[key]=value; filter.page=1; rows() }
    search.oninput=()=>set('search',search.value)
    const types = {'':'全部类型'}
    for (const t of library) for (const v of t.versions) {
      const type = v.design.type
      if (type) types[type]=kinds[type] || type
    }
    tools.append(search,selector('类型',types,filter.type,v=>set('type',v)),
      selector('分析目标',{'':'全部目标',...methods},filter.method,v=>set('method',v)),
      selector('模板状态',{'active':'正常模板','archived':'已归档模板','':'全部模板'},filter.template,v=>set('template',v)),
      selector('版本状态',{'':'全部版本',published:'已发布',draft:'草稿',archived:'已归档版本'},filter.state,v=>set('state',v)),
      button('重置筛选',()=>{filter=defaults();focused=null;list()}))
    area.append(head,tools,table,pager)
    function rows(){
      const results = []
      for (const t of library) {
        if (filter.template && t.state!==filter.template) continue
        const versions = t.versions.filter(v=>
          (!filter.state || v.state===filter.state) &&
          (!filter.type || v.design.type===filter.type) &&
          (!filter.method || v.design.targets?.some(x=>x.method===filter.method)) &&
          [v.name,t.name,'#'+t.id].some(s=>String(s || '').toLowerCase().includes(filter.search.toLowerCase().trim()))
        ).sort(byNumber)
        const shown = versions.find(v=>v.state==='published') || versions.find(v=>v.state==='draft') || versions[0]
        if (shown) results.push([t,shown])
      }
      const pages=Math.max(1,Math.ceil(results.length/filter.size))
      filter.page=Math.min(filter.page,pages)
      const grid=element('table')
      grid.innerHTML='<thead><tr><th>名称</th><th>类型</th><th>分析目标</th><th>版本与状态</th><th>创建时间</th><th>操作</th></tr></thead>'
      const body=grid.createTBody()
      for (const [t,v] of results.slice((filter.page-1)*filter.size,filter.page*filter.size)) {
        const tr=body.insertRow()
        const open=use=>{ focused=t.id; scroll=window.scrollY; detail(t,v.id,use) }
        const name=button(v.name || t.name || '未命名范式',()=>open(false),'tl-link')
        name.dataset.template=t.id
        tr.insertCell().append(name,note('#'+t.id+' · '+(t.owner?'我的模板':v.public?'公开模板':'共享模板')))
        tr.insertCell().textContent=kinds[v.design.type] || v.design.type || '待填'
        tr.insertCell().textContent=[...new Set((v.design.targets || []).map(x=>methods[x.method] || x.method))].join('、') || '待填'
        const state=tr.insertCell()
        state.append(element('span',status(v),'badge'))
        const draft=t.versions.find(x=>x.state==='draft')
        if (t.state==='archived') state.append(note('模板已归档'))
        else if (draft && draft!==v) state.append(note('有未发布修改'))
        tr.insertCell().textContent=stamp(v.created)
        const ops=block()
        if (t.state==='active' && bind && v.can_use && v.state==='published') ops.append(button('用于数据',()=>open(true),'primary'))
        if (t.state==='active' && edit && draft?.can_edit) ops.append(button('继续编辑',()=>{focused=t.id;scroll=window.scrollY;editor(draft)}))
        ops.append(button('详情',()=>open(false)))
        tr.insertCell().append(ops)
      }
      table.replaceChildren(grid)
      if (!results.length) table.append(note(library.length?'没有符合条件的范式，请调整筛选。':'暂无可见范式。'+(edit?'可直接新建，或导入实验流程文件。':'')))
      const goto=n=>{filter.page=n;rows()}
      const prev=button('上一页',()=>goto(filter.page-1)),next=button('下一页',()=>goto(filter.page+1))
      prev.disabled=filter.page<=1;next.disabled=filter.page>=pages
      const jump = element('input')
      jump.type='number'; jump.min=1; jump.max=pages; jump.value=filter.page; jump.setAttribute('aria-label','跳至页码')
      jump.onchange=()=>jump.reportValidity() && jump.value && goto(+jump.value)
      pager.replaceChildren(prev,element('span',filter.page+' / '+pages),next,selector('每页条数',{10:'10 条/页',20:'20 条/页',50:'50 条/页'},filter.size,v=>set('size',+v)), '跳至',jump,'共 '+results.length+' 条')
    }
    rows()
    if (focused) {
      const target=table.querySelector('[data-template="'+focused+'"]')
      ;(target || title).focus({preventScroll:true})
      window.scrollTo(0,target ? scroll : 0)
    }
  }

  function detail(t,vid,use=false) {
    const area=screen(), versions=[...t.versions].sort(byNumber)
    const available=versions.filter(v=>v.can_use)
    const v=versions.find(x=>x.id===vid) || available[0] || versions.find(x=>x.state==='published') || versions[0]
    if (!v) { list(); return }
    const active=t.state==='active'
    const path='/versions/'+v.id
    const head=block('tl-head'), actions=block(), versionsBar=block(), binding=block('tl-binding')
    head.append(button('‹ 模板库',list),element('h2',v.name+' · '+status(v)),element('span',(v.public?'公开 · ':'')+'修订 '+v.revision,'badge'))
    for (const entry of versions) {
      const b=button(status(entry),()=>detail(t,entry.id),v===entry?'primary':'')
      b.setAttribute('aria-pressed',String(entry===v))
      versionsBar.append(b)
    }
    area.append(head,versionsBar,note('模板 #'+t.id+' · '+(active?'正常':'已归档，恢复模板后可管理单个版本')+' · '+stamp(v.created)))
    if (!available.length && bind) area.append(note('暂无可用于新关联的版本。'))
    if (bind && v.can_use) actions.append(button('使用 v'+v.number,()=>binding.scrollIntoView({block:'start'}),'primary'))
    if (edit && v.can_edit) actions.append(button('继续编辑',()=>editor(v),'primary'))
    if (edit && active && v.can_copy) {
      const copy=async new_version=>{
        const result=await send(path+'/copy',{revision:v.revision,new_version})
        if (valid() && area.isConnected) editor(result)
      }
      if (t.owner && !versions.some(x=>x.state==='draft')) actions.append(button('创建新版草稿',()=>copy(true)))
      actions.append(button('复制为新模板',()=>copy(false)))
    }
    if (share && t.owner && active) {
      actions.append(button('共享设置',()=>sharing(t,v)))
      if (v.state==='published' && !v.public) actions.append(button('申请公开',async()=>{
        if (!confirm('确认已核对 v'+v.number+' 全部设计，不含个人信息？审核通过后其他用户可查看、使用和复制此版本。')) return
        await send(path+'/reviews',{revision:v.revision,confirmed:true})
        if (area.isConnected) reviews(false)
      }))
      actions.append(button('我的公开申请',()=>reviews(false)))
    }
    if (edit && t.owner) {
      if (active && v.state==='draft') actions.append(button('删除草稿',async()=>{
        if (!confirm('永久删除此草稿？已发布版本与运行结果不受影响。')) return
        await api(base+path+'?revision='+v.revision,{method:'DELETE'})
        await reload(t.id)
      }))
      if (active && v.state!=='draft') actions.append(button(v.state==='archived'?'恢复此版本':'归档此版本',()=>changeState(t,v)))
      actions.append(button(active?'归档整个模板':'恢复模板',()=>changeState(t,null)))
    }
    if (t.owner) actions.append(button('操作历史',async()=>{
      const {items}=await get('/templates/'+t.id+'/history')
      if (!area.isConnected) return
      const modal=dialog('操作历史')
      for (const row of items) modal.append(note([stamp(row.created),row.action,'用户 #'+row.actor_id,
        row.version_id && '版本编号 #'+row.version_id,row.reason].filter(Boolean).join(' · ')))
      modal.append(button('关闭',()=>modal.close()))
    }))
    area.append(actions,summary(v.design))
    if (bind) {
      area.append(binding)
      mountBindings(binding,{templateId:t.id,versions:available,files,initialFileId:selected?.fileId,navigateTo,selectedVersionId:v.id,onApply})
      if (use) binding.scrollIntoView({block:'start'})
    }
  }

  async function changeState(t,v){
    const path=v?'/versions/'+v.id:'/templates/'+t.id
    const restore=(v || t).state==='archived'
    const state=restore?(v?'published':'active'):'archived'
    const title=(restore?'恢复':'归档')+(v?'版本 v'+v.number:'整个模板')
    const preview=await send(path+'/state-preview',{})
    if (!valid()) return
    const modal=dialog(title)
    modal.append(note('影响 '+preview.version_count+' 个版本，涉及可见方案 '+preview.plan_count+' 个。历史运行与结果保留。'))
    if (restore && !v) {
      for (const entry of t.versions) modal.append(note(status(entry)+' · '+({published:'恢复可用',draft:'保留草稿',archived:'仍归档'})[entry.state]))
    }
    modal.append(note(restore?'恢复不会重新关联已解绑记录。':'归档后停止新关联，保留历史引用。'))
    const reason=element('textarea')
    reason.placeholder='请填写操作原因（必填，最多 200 字）'
    reason.maxLength=200
    modal.append(reason,button('取消',()=>modal.close()),button('确认'+title,async()=>{
      if (!reason.value.trim()) throw Error('请填写原因')
      await send(path+'/state',{token:preview.token,reason:reason.value.trim(),state})
      modal.close()
      await reload(t.id,v?.id)
    },'primary'))
  }

  function sharing(t,v){
    const modal=dialog('共享设置 · '+t.name)
    const input=element('input'), boxes=block()
    input.placeholder='接收方用户名'
    input.autocomplete='off'
    const actions=Object.keys(rights).map(key=>{
      const label=element('label'), box=element('input')
      box.type='checkbox';box.value=key;box.checked=key!=='edit';box.disabled=key==='view'
      label.append(box,rights[key]);boxes.append(label)
      return box
    })
    async function update(username,selected) {
      if (!username) throw Error('请填写接收方用户名')
      const message=selected.length?'将整个模板共享给 '+username+'，授权 '+selected.map(k=>rights[k]).join('、')+'。请确认已移除个人信息。':'撤销 '+username+' 的定向授权？已复制的副本以及公开版本的访问权不受影响。'
      if (!confirm(message)) return
      await send('/templates/'+t.id+'/grants',{revision:t.revision,username,actions:selected,confirmed:true},'PUT')
      modal.close()
      await reload(t.id,v.id)
    }
    modal.append(note('按账号授权整个模板，含后续版本。协作编辑者可访问草稿。共享不包括原文件、识别原文和脑电记录。'),
      input,boxes,button('保存授权',()=>update(input.value.trim(),actions.filter(b=>b.checked).map(b=>b.value)),'primary'),button('关闭',()=>modal.close()))
    for (const g of t.grants || []) {
      const row=block()
      row.append(note(g.username+' · '+g.actions.map(a=>rights[a]).join('、')),button('修改',()=>{
        input.value=g.username
        actions.forEach(b=>{b.checked=g.actions.includes(b.value)})
        input.focus()
      }),button('撤销授权',()=>update(g.username,[])))
      modal.append(row)
    }
  }

  async function reviews(admin){
    const area=screen()
    area.append(button('‹ 模板库',()=>reload()),element('h2',admin?'公开审核':'我的公开申请'))
    const url=admin?reviewURL:base+'/reviews'
    const info=note('读取申请中…')
    area.append(info)
    try {
      const {items}=await api(url)
      if (!valid() || !area.isConnected) return
      info.textContent=items.length?'请按版本核对设计内容及隐私信息。':'暂无申请'
      for (const row of items) {
        const section=element('details')
        section.append(element('summary',row.name+' · v'+row.number+' · '+states[row.state]+' · '+stamp(row.created)))
        if (row.reason) section.append(note(row.reason))
        if (row.design) section.append(summary(row.design))
        if (admin && row.state==='pending' && row.design) {
          const reason=element('textarea')
          reason.placeholder='审核意见，驳回时必填'
          reason.maxLength=200
          async function decide(approve) {
            if (!approve && !reason.value.trim()) throw Error('请填写驳回原因')
            if (approve && !confirm('确认已核对此版本设计和脱敏情况，批准公开？')) return
            await api(url+'/'+row.id+'/decision',{method:'POST',body:JSON.stringify({approve,reason:reason.value.trim()})})
            if (area.isConnected) await reviews(true)
          }
          section.append(reason,button('通过',()=>decide(true),'primary'),button('驳回',()=>decide(false)))
        } else if (!admin && ['approved','pending'].includes(row.state)) {
          section.append(button(row.state==='pending'?'撤回申请':'撤销公开',async()=>{
            if (!confirm('确认撤回本次公开申请？已复制的副本不会被删除。')) return
            await send('/reviews/'+row.id+'/withdraw',{})
            if (area.isConnected) await reviews(false)
          }))
        }
        area.append(section)
      }
    } catch(e) { info.replaceChildren(e.message,button('重试',()=>reviews(admin))) }
  }
  const selected=pendingVersion
  pendingVersion=null
  return reload(selected?.templateId,selected?.versionId)
}
