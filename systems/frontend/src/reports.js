import {api} from './api/client.js'
import {navigateTo} from './router.js'
import './styles/reports.css'

const $ = id => document.getElementById(id)
const root = '/api/reports'
const uri = encodeURIComponent
const item = id => '/items/' + uri(id)
const read = path => api(root + path, {cache:'no-store'})
const date = value => value ? new Date(value * 1000).toLocaleString('zh-CN') : '—'
const types = {quality:'数据质量报告',preprocessing:'预处理报告',resting:'静息态脑电报告',erp:'ERP 分析报告',comprehensive:'综合分析报告',custom:'自定义科研报告'}
const statuses = {queued:'排队中',generating:'生成中',ready:'可用',failed:'失败'}
const chapters = {basic:'数据基本信息',quality:'数据质量评估',preprocessing:'预处理过程',ica:'ICA 分析',erp:'ERP 分析',psd:'功率谱密度',bandpower:'频带功率',topomap:'脑地形图'}
const pending = r => ['queued','generating'].includes(r.status)
const summary = s => [date(s.finished_at), s.derived_version, typeof s.summary === 'string' ? s.summary : Object.values(s.summary || {}).join(' · ')].filter(Boolean).join(' · ')
const listOptions = (select, values) => {
  const previous = select.value
  select.length = 1
  for (const [key,name] of Object.entries(values)) select.add(new Option(name,key))
  if (Object.hasOwn(values,previous)) select.value = previous
}

async function file(path, options = {}, mime = 'application/pdf') {
  const res = await fetch(root+path,{...options,cache:'no-store'})
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new Event('session-expired'))
    if (res.status === 403) window.dispatchEvent(new Event('permissions-changed'))
    const error = await res.json().catch(()=>({}))
    throw Error(error.detail?.reason || error.detail || error.error || '文件暂时不可用，请稍后重试')
  }
  if (!res.headers.get('content-type')?.startsWith(mime)) throw Error('文件格式异常')
  const encoded = res.headers.get('content-disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  return {blob:await res.blob(), name:encoded && decodeURIComponent(encoded)}
}
async function download(path, fallback, mime) {
  const {blob,name} = await file(path,{},mime)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name || fallback
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),60000)
}

export function createReports({can,esc,user,hasAnalysis}) {
  const generate = () => can('report.read') && can('report.generate') && can('analysis.read')
  const form = $('rpFilters'), filters = form.elements, dialog = $('rpDialog'), viewer = $('rpViewer')
  const chartDialog = $('rpChartDialog')
  let timer, pdfUrl, revision = 0, cursors = [''], next, search = '', focusId
  const option = (id,text) => '<option value="'+esc(id)+'">'+esc(text)+'</option>'
  const message = text => { $('reportMsg').textContent = text }
  listOptions(filters.status,statuses)
  listOptions(filters.category,types)
  function action(host,label,run,style='') {
    const btn = document.createElement('button')
    btn.type='button'
    btn.className=style
    btn.textContent=label
    btn.onclick=async () => {
      btn.disabled=true
      try { await run() } catch (e) { alert(e.message) } finally { btn.disabled=false }
    }
    host.append(btn)
    return btn
  }
  function table(host,headers,rows,render,empty) {
    if (!rows.length) {host.textContent=empty;return}
    host.innerHTML='<table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody></tbody></table>'
    for (const row of rows) render(host.querySelector('tbody').insertRow(),row)
  }
  function sources(host,rows,legacy=false) {
    table(host,['脑电记录','分析时间与处理版本','操作'],rows,(tr,s)=>{
      tr.insertCell().textContent=s.name
      tr.insertCell().textContent=summary(s)
      if (!legacy) return action(tr.insertCell(),'生成报告',()=>open(s.file_id,s.job_id))
      const cell = tr.insertCell()
      if (s.ready_report_id && can('report.download')) {
        action(cell,'下载已有 PDF',()=>download(item(s.ready_report_id)+'/pdf','脑电分析报告.pdf'))
      } else if (generate() && can('report.download')) {
        action(cell,'生成并下载内置版 PDF',()=>download('/'+uri(s.job_id)+'/pdf','脑电分析报告.pdf'))
      } else cell.textContent = s.ready_report_id ? '报告已生成' : '尚未生成报告'
    },'暂无成功的分析，请先运行数据预处理。')
  }
  $('rpLegacy').ontoggle=async e=>{
    if (!e.target.open || !can('analysis.read')) return
    const host=$('rpLegacyRows')
    try { sources(host,await read(''),true) } catch(e) {host.textContent=e.message}
  }
  async function charts(id,host) {
    host.innerHTML='<div class="rp-actions"><h2>报告图表</h2></div><p role="status">正在加载图表…</p>'
    const bar=host.firstChild, body=host.lastChild
    if (host===chartDialog) action(bar,'关闭',()=>host.close())
    try {
      const data=await read(item(id)+'/charts')
      if (!body.isConnected) return
      body.textContent=data.charts.length?'':'暂无可用图表'
      if (can('report.zip_download') && data.charts.some(c=>c.available))
        action(bar,'下载全部图表 ZIP',()=>download(item(id)+'/charts.zip','报告图表.zip','application/zip'))
      for (const c of data.charts) {
        const row=document.createElement('div')
        row.className='rp-chart'
        row.innerHTML='<span>'+esc([c.group,c.name,c.variant_label].filter(Boolean).join(' · '))+'</span>'
        if (!c.available) row.append(c.reason || '数据不足')
        else for (const fmt of c.formats) {
          const params=new URLSearchParams({format:fmt})
          if (c.variant!=null) params.set('variant',c.variant)
          action(row,fmt.toUpperCase(),()=>download(item(id)+'/charts/'+uri(c.id)+'?'+params,c.id+'.'+fmt,fmt==='png'?'image/png':'image/svg+xml'))
        }
        body.append(row)
      }
    } catch(e) { body.textContent=e.message;action(body,'重试',()=>charts(id,host)) }
  }
  function pdfButton(host,r) {
    if(can('report.download')) action(host,'下载 PDF',()=>download(item(r.report_id)+'/pdf',r.report_no+'.pdf'))
  }
  function renderRow(tr,r) {
    const id=r.report_id
    tr.innerHTML='<td><b>'+esc(r.title)+'</b><small>'+esc(r.report_no)+'</small></td><td>'+esc(types[r.category]||r.category)+'</td><td>'+esc(r.subject_code)+'</td><td>'+esc(r.template_name)+' · v'+esc(r.template_version)+'</td><td>'+date(r.created_at)+'</td><td><span class="status '+(r.status==='ready'?'good':'warn')+'">'+esc(statuses[r.status]||r.status)+'</span><small>'+esc(r.error_message||r.error_code||'')+'</small></td><td><div class="rp-actions"></div></td>'
    const bar=tr.querySelector('.rp-actions')
    if (String(focusId)===String(id)) {tr.classList.add('selected');tr.scrollIntoView({block:'nearest'});focusId=null}
    if(r.status==='ready') {
      const preview=action(bar,'预览',()=>window.open('#/reports/view/'+uri(id),'_blank','noopener'))
      if(!can('report.preview')) { preview.disabled=true;preview.title='需要在线预览权限' }
      pdfButton(bar,r)
      if(can('report.chart_download')) action(bar,'图表',()=>{chartDialog.showModal();return charts(id,chartDialog)})
    }
    if(generate()) {
      if(r.status==='failed') action(bar,'重试',async()=>{await api(root+item(id)+'/retry',{method:'POST'});load()})
      action(bar,'另生成一份',async()=>{const d=await read(item(id));await open(d.file_id,d.job_id,d.template_id)})
    }
    if(can('report.delete')) action(bar,'删除',async()=>{
      if(!confirm('确定删除报告 '+r.report_no+' 及缓存？分析结果与原始脑电不会删除。')) return
      await api(root+item(id),{method:'DELETE'})
      cursors=[''];load()
    },'rp-danger')
  }
  function stop() {
    ++revision
    clearTimeout(timer)
    if(pdfUrl) URL.revokeObjectURL(pdfUrl)
    pdfUrl=null
    viewer.replaceChildren()
  }
  async function preview(id,seq) {
    viewer.innerHTML='<div class="pagehead"><h1>报告预览</h1><button>返回报告列表</button></div><div class="card"><div class="rp-actions"></div><div role="status">正在加载…</div><div class="rp-media"></div></div><div class="card" hidden></div>'
    viewer.querySelector('button').onclick=()=>navigateTo('reports')
    const [bar,state,media]=viewer.children[1].children
    try {
      if (!can('report.preview')) throw Error('当前版本没有报告预览权限')
      const r=await read(item(id))
      if(seq!==revision) return
      viewer.querySelector('h1').textContent=r.title
      bar.append(r.report_no+' · '+r.template_name+' v'+r.template_version)
      if(pending(r)) {
        state.textContent=statuses[r.status]+'，完成后自动显示报告'
        timer=setTimeout(load,2000);return
      }
      if(r.status!=='ready') throw Error(r.error_message||'生成失败，请返回报告列表重试')
      pdfButton(bar,r)
      if(can('report.chart_download')) {
        viewer.lastChild.hidden=false
        charts(id,viewer.lastChild)
      }
      const {blob}=await file(item(id)+'/preview')
      if(seq!==revision) return
      state.textContent=can('report.download')?'':'仅供预览，当前版本不能下载 PDF'
      pdfUrl=URL.createObjectURL(blob)
      media.innerHTML='<iframe title="脑电分析报告预览" src="'+pdfUrl+'"></iframe><a target="_blank" rel="noopener" href="'+pdfUrl+'">无法显示？在浏览器中打开 PDF</a>'
    } catch(e) { state.textContent=e.message;action(state,'重新加载',load) }
  }
  async function load() {
    stop()
    const seq=revision,id=location.hash.split('/view/')[1]
    viewer.hidden=!id
    $('reportHome').hidden=!!id
    if(id) return preview(id,seq)
    $('reportExtras').hidden=!hasAnalysis()
    message('')
    if(generate()) {
      Promise.all([read('/sources'),read('/templates')]).then(([rows,templates])=>{
        if(seq!==revision) return
        $('rpSourceCount').textContent=rows.length
        sources($('rpSources'),rows)
        listOptions(filters.file_id,Object.fromEntries(rows.map(s=>[s.file_id,s.name])))
        listOptions(filters.template_id,Object.fromEntries(templates.map(t=>[t.id,t.name+' v'+t.version])))
      }).catch(e=>{if(seq===revision)$('rpSources').textContent=e.message})
    }
    filters.file_id.hidden=filters.template_id.hidden=!generate()
    $('rpPager').hidden=true
    try {
      const params=new URLSearchParams(search)
      if(cursors.at(-1)) params.set('cursor',cursors.at(-1))
      const data=await read('/items?'+params)
      if(seq!==revision) return
      $('reportCount').textContent=data.total+' 份'
      table($('reportList'),['报告名称','报告类型','受试者编号','模板版本','生成时间','状态','操作'],data.items,renderRow,search?'没有符合筛选条件的报告。':'暂无报告。')
      next=data.next_cursor
      $('rpPrev').disabled=cursors.length===1
      $('rpNext').disabled=!next
      $('rpPage').textContent='第 '+cursors.length+' 页'
      $('rpPager').hidden=!next && cursors.length===1
      if(data.items.some(pending)) timer=setTimeout(load,3000)
    } catch(e) {if(seq===revision) {message('加载失败，'+e.message);$('reportList').replaceChildren()}}
  }
  $('rpNext').onclick=()=>{if(next){cursors.push(next);load()}}
  $('rpPrev').onclick=()=>{if(cursors.length>1){cursors.pop();load()}}
  $('refreshReports').onclick=load
  $('rpCreate').onclick=()=>open()
  form.onsubmit=e=>{
    e.preventDefault()
    if(filters.from.value && filters.to.value && filters.from.value>filters.to.value) return message('开始时间不能晚于结束时间')
    search=new URLSearchParams([...new FormData(form)].filter(([,v])=>v)).toString()
    cursors=[''];load()
  }
  form.onreset=()=>{search='';cursors=[''];load()}

  async function open(fileId,jobId,templateId) {
    if(!generate() || dialog.open) return
    dialog.innerHTML='<h2 id="rpTitle">生成报告</h2><div role="status">正在加载可用分析和模板…</div>'
    action(dialog,'取消',()=>dialog.close())
    dialog.showModal()
    const heading=dialog.firstChild
    try {
      const [rows,templates]=await Promise.all([read('/sources'),read('/templates')])
      if(!heading.isConnected || !dialog.open) return
      const chosen=rows.find(s=>jobId ? s.job_id===jobId : !fileId || String(s.file_id)===String(fileId))
      if(!chosen) throw Error('暂无对应的成功分析，请先运行分析。')
      if(!templates.length) throw Error('暂无可用模板')
      const files=new Map(rows.map(s=>[s.file_id,s.name]))
      const fields={project_name:['项目名称',40],experiment_name:['实验名称',40],institution:['研究机构',60],age:['年龄',3],sex:['性别',['女','男','其他','未说明']],group:['分组',24],device:['采集设备',40],recorded_at:['采集时间',16],paradigm:['实验范式',40],eyes_state:['睁闭眼状态',['睁眼','闭眼','混合','未说明']],event_types:['事件类型',80],analyst:['分析人员',24]}
      dialog.innerHTML=`<h2 id="rpTitle">生成报告</h2>
        <form><fieldset>
        <label>脑电记录<select name="record">${[...files].map(([id,name])=>option(id,name)).join('')}</select></label>
        <label>成功分析<select name="job"></select></label>
        <label>报告模板<select name="tpl">${templates.map(t=>option(t.id,t.name+' · v'+t.version+' · '+(types[t.category]||t.category)+(t.is_default?'（默认）':''))).join('')}</select></label>
        <div class="rp-grid"><label>报告名称<input required name="title" maxlength="80"></label>
        <label>受试者编号<input name="subject_code" required maxlength="24"></label></div>
        <div class="sub">请勿填写姓名、证件号等个人身份信息。生成时间由系统自动记录。</div>
        <h3>报告内容</h3><div id="rpChapters" class="rp-grid"></div><div class="sub" id="rpHint"></div>
        <label>研究人员备注<textarea name="notes" rows="2" maxlength="500"></textarea></label>
        <details><summary>项目、受试者与实验信息（选填）</summary><div class="rp-grid">
        ${Object.entries(fields).map(([key,[label,limit]])=>'<label>'+label+(Array.isArray(limit)?'<select name="'+key+'"><option value="">请选择</option>'+limit.map(v=>option(v,v)).join('')+'</select>':'<input name="'+key+'" maxlength="'+limit+'" '+(key==='age'?'type="number" min="0" max="120"':key==='recorded_at'?'placeholder="YYYY-MM-DD HH:MM"':'')+'>')+'</label>').join('')}
        </div></details></fieldset>
        <p role="alert" class="rp-error"></p><div class="dialog-actions"><button type="button">取消</button>
        <button type="submit" name="draft">预览报告</button><button type="submit" name="create" class="primary">生成报告</button></div></form>`
      const editor=dialog.querySelector('form'), el=editor.elements, error=editor.querySelector('[role=alert]')
      editor.querySelector('button').onclick=()=>dialog.close()
      el.draft.hidden=!can('report.preview')
      el.analyst.value=(user().username||'').slice(0,24)
      el.record.value=chosen.file_id
      const preferred=templates.find(t=>String(t.id)===String(templateId))
      el.tpl.value=(preferred || templates.find(t=>t.is_default) || templates[0]).id
      if(templateId && !preferred) error.textContent='原模板已不可选，请核对当前默认模板。'
      const getSource=()=>rows.find(r=>String(r.job_id)===el.job.value)
      const getTemplate=()=>templates.find(t=>String(t.id)===el.tpl.value)
      const selected=()=>[...editor.querySelectorAll('input[type=checkbox]:checked')].map(i=>i.value)
      let busy=false,defaultTitle='',key,previousBody
      function buttons() {
        const empty=!selected().length
        el.create.disabled=el.draft.disabled=busy||empty
        $('rpHint').textContent=empty?'请至少选择一项报告内容，备注不计入章节。':''
      }
      function update() {
        const s=getSource(),t=getTemplate()
        if(!el.title.value||el.title.value===defaultTitle) {
          defaultTitle=s.subject_code+'-'+(types[t.category]||t.category)
          el.title.value=defaultTitle
        }
        const old=selected()
        $('rpChapters').innerHTML=Object.entries(chapters).map(([id,name])=>{
          const reason=!t.sections_supported.includes(id)?'模板不支持该章节':!s.sections_available.includes(id)?s.section_reasons?.[id]||'当前分析不含此内容':''
          return '<label class="rp-choice"><input type="checkbox" value="'+id+'" '+(reason?'disabled':t.chapter_presets.includes(id)?'checked':'')+'><span>'+name+'<small>'+esc(reason)+'</small></span></label>'
        }).join('')
        buttons()
        if(old.some(id=>!selected().includes(id))) $('rpHint').textContent+=' 已按当前分析与模板重置章节，请核对。'
      }
      function setJobs(first) {
        el.job.innerHTML=rows.filter(s=>String(s.file_id)===el.record.value).map(s=>option(s.job_id,summary(s))).join('')
        if(first) el.job.value=chosen.job_id
        el.subject_code.value=getSource().subject_code
        update()
      }
      el.record.onchange=()=>setJobs(false)
      el.job.onchange=el.tpl.onchange=update
      $('rpChapters').onchange=buttons
      setJobs(true)
      editor.onsubmit=async event=>{
        event.preventDefault()
        if(busy || !selected().length) return
        const draft=event.submitter===el.draft
        if(draft && !can('report.preview')) return
        const {record,job,tpl,notes,...cover}=Object.fromEntries(new FormData(editor))
        const body=JSON.stringify({job_id:job,template_id:Number(tpl),notes,cover,sections:selected()})
        const tab=can('report.preview') ? window.open('about:blank','_blank') : null
        if(tab) {tab.opener=null;tab.document.body.textContent='正在准备报告…'}
        error.textContent=''
        busy=true
        editor.querySelector('fieldset').disabled=true
        buttons()
        try {
          if(draft) {
            const {blob}=await file('/preview',{method:'POST',headers:{'Content-Type':'application/json'},body})
            const url=URL.createObjectURL(blob)
            if(tab && !tab.closed) tab.location.replace(url)
            else {
              const a=document.createElement('a')
              a.href=url;a.target='_blank';a.rel='noopener';a.textContent='点击打开草稿预览'
              error.append(a)
            }
            setTimeout(()=>URL.revokeObjectURL(url),300000)
            return
          }
          if(body!==previousBody) {
            key=Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
            previousBody=body
          }
          const result=await api(root+'/items',{method:'POST',headers:{'Idempotency-Key':key},body})
          focusId=result.report_id
          if(tab && !tab.closed) tab.location.replace(new URL('#/reports/view/'+uri(focusId),location.href).href)
          dialog.close()
          search='';cursors=['']
          for(const field of form.querySelectorAll('input,select')) field.value=''
          navigateTo('reports')
        } catch(e) {
          if(tab && !tab.closed) tab.close()
          error.textContent=e.message
        } finally {
          busy=false
          editor.querySelector('fieldset').disabled=false
          buttons()
        }
      }
    } catch(e) {
      if(heading.isConnected) dialog.querySelector('[role=status]').textContent=e.message
    }
  }
  return {load,open,stop,generate}
}
