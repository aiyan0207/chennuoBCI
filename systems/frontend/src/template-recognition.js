import { api } from './api/client.js'
import './styles/template-recognition.css'

const base = '/api/paradigm-recognitions'
const post = (id, action, body = {}) => api(base+'/'+id+'/'+action, {method:'POST',body:JSON.stringify(body)})
const sensitive = /姓名|身份证|手机号|联系方式|1[3-9]\d{9}|\d{17}[\dXx]|[\w.-]+@[\w.-]+\.\w+/

export function mountRecognition(host,onApply) {
  const root = document.createElement('section')
  root.className = 'tr-import'
  host.append(root)
  root.innerHTML = `
    <strong>从文件或录音识别实验流程</strong>
    <p class="sub">本地识别，不向外部服务发送。普通话音频 WAV、MP3、M4A 等限 50 MiB、30 分钟。语音请用秒描述，毫秒时长建议上传文字稿。TXT、MD、DOCX、CSV、TSV、JSON 限 5 MiB。仅上传去标识的流程说明。</p>
    <div class="tr-actions">
      <input hidden type="file" accept=".txt,.md,.csv,.tsv,.docx,.json,.wav,.mp3,.m4a,.aac,.ogg,.opus,.flac,.webm,.wma">
      <button type="button" data-pick>选择文件并识别</button>
      <label><input type="checkbox" data-keep> 保留本次原文件</label>
      <button type="button" hidden data-stop>取消识别</button>
      <button type="button" hidden data-retry>查询原任务</button>
    </div>
    <p class="sub">默认处理后清理原件。勾选保留后，即使取消也需单独删除。关闭将丢弃候选，异常退出的候选满 24 小时后按访问清理。</p>
    <details><summary>本人保留的原件</summary><div data-files></div></details>
    <p role="status"></p>
    <div hidden data-review>
      <div class="tr-columns">
        <div><label>原文或转写摘录（最多 4000 字）<textarea rows="6" maxlength="64000"></textarea></label>
          <button type="button" data-parse>按修改内容重新识别</button>
          <p data-warning></p>
        </div>
        <div><b>候选阶段与时长（秒）</b><ol></ol>
          <label>整套流程重复次数<input data-repeat type="number" min="1" step="1" max="1000000" placeholder="待补填"></label>
        </div>
      </div>
      <label><input data-check type="checkbox"> 已核对单位、顺序、次数与敏感信息，识别时长不作为实际事件时间</label>
      <button type="button" class="primary" data-apply disabled>预览并替换阶段</button>
    </div>`
  const el = s => root.querySelector(s)
  const status = el('[role=status]'), file = el('[type=file]'), stop = el('[data-stop]')
  const retry = el('[data-retry]'), review = el('[data-review]'), source = el('textarea')
  const check = el('[data-check]'), apply = el('[data-apply]'), parse = el('[data-parse]')
  const repeats = el('[data-repeat]'), keep = el('[data-keep]')
  let task, timer, closed=false, edited=false
  const active = t => !closed && root.isConnected && task === t
  async function list() {
    const box = el('[data-files]')
    if (!el('details').open) return
    try {
      const originals = await api(base)
      box.textContent = originals.length ? '' : '没有保留的原件'
      for (const f of originals) {
        const row = document.createElement('p'), remove = document.createElement('button')
        row.textContent = new Date(f.created*1000).toLocaleString() + ' · ' + f.ext +
          ' · ' + f.size + ' 字节 · ' + f.id.slice(0,8) + ' '
        remove.type='button'
        remove.textContent='删除原件'
        remove.onclick=async()=>{
          if(!window.confirm('删除此原件？已采纳的实验阶段不会改变。')) return
          try { await api(base+'/'+f.id+'/source',{method:'DELETE'}); list() }
          catch(e){ status.textContent=e.message }
        }
        row.append(remove)
        box.append(row)
      }
    } catch(e) { box.textContent=e.message }
  }
  el('details').ontoggle=list
  function cancel() {
    const prev = task
    task = null
    clearTimeout(timer)
    if (prev?.id && !prev.accepted) post(prev.id,'cancel').catch(()=>{
      if (!closed && !task) status.textContent='本页已丢弃候选，服务器清理未确认。'
    })
    retry.hidden=review.hidden=stop.hidden=true
    edited=check.checked=false
    apply.disabled=true
    parse.disabled=source.disabled=false
    source.value=repeats.value=status.textContent=''
    el('ol').replaceChildren()
    el('[data-warning]').textContent=''
  }
  stop.onclick=()=>{ cancel(); status.textContent='已取消，原流程保持不变。' }
  el('[data-pick]').onclick=()=>file.click()
  file.onchange=async()=>{
    const selected=file.files[0]
    if (!selected) return
    file.value=''
    cancel()
    const retain=keep.checked
    keep.checked=false
    const limit=/\.(txt|md|csv|tsv|docx|json)$/i.test(selected.name)?5:50
    if (!selected.size || selected.size>limit*1024*1024) {
      status.textContent='请选择非空文件，最大 '+limit+' MiB。'
      return
    }
    const t=task={name:selected.name}
    status.textContent='正在上传 '+t.name
    stop.hidden=false
    const body=new FormData()
    body.set('file',selected)
    body.set('retain',String(retain))
    try {
      const job=await api(base,{method:'POST',body})
      list()
      if (!active(t)) { await post(job.id,'cancel'); return }
      t.id=job.id
      poll(t)
    } catch(e) { if(active(t)) status.textContent=e.message }
  }
  retry.onclick=()=>poll(task)
  async function poll(t) {
    if (!active(t)) return
    retry.hidden=true
    status.textContent='正在本地识别 '+t.name
    try {
      const job=await api(base+'/'+t.id)
      if (!active(t)) return
      t.revision=job.revision
      if (job.state==='running') { timer=setTimeout(()=>poll(t),700); return }
      source.disabled=parse.disabled=false
      if (job.state!=='review') {
        status.textContent=(job.message||'候选已失效')+' 可重新选择文件或手工编排。'
        return
      }
      const result=job.candidate
      source.value=result.text
      edited=check.checked=false
      apply.disabled=true
      review.hidden=false
      repeats.value=result.repeats??''
      el('ol').replaceChildren(...result.stages.map((s,i)=>{
        const row=document.createElement('li')
        const name=document.createElement('input'), seconds=document.createElement('input')
        name.value=s.name
        name.maxLength=80
        name.setAttribute('aria-label','阶段 '+(i+1)+' 名称')
        seconds.type='number'
        seconds.step='any'
        seconds.placeholder='待补填'
        seconds.setAttribute('aria-label','阶段 '+(i+1)+' 秒数')
        seconds.value=s.duration??''
        if (s.duration==null || sensitive.test(s.name)) row.className='tr-uncertain'
        row.append(name,seconds)
        return row
      }))
      el('[data-warning]').textContent=(result.sensitive?'检测到疑似个人信息，请删除或替换后复核。 ':'')+result.warnings.join(' ')
      status.textContent=t.name+' · 第 '+job.revision+' 次识别 · '+result.stages.length+' 个阶段待核对'
    } catch(e) {
      if(active(t)) { status.textContent=e.message; retry.hidden=false }
    }
  }
  review.oninput=e=>{
    if(e.target!==check) check.checked=false
    if(e.target===source) {
      edited=true
      status.textContent='文本已修改，需重新识别，旧候选不可采用。'
    }
    apply.disabled=edited || !check.checked || !el('li')
  }
  parse.onclick=async()=>{
    const t=task
    apply.disabled=parse.disabled=source.disabled=edited=true
    check.checked=false
    try {
      await post(t.id,'reparse',{revision:t.revision,text:source.value})
      poll(t)
    } catch(e) {
      if(active(t)) { source.disabled=parse.disabled=false; status.textContent=e.message }
    }
  }
  apply.onclick=async()=>{
    const t=task
    if (!active(t) || edited || !check.checked) return
    const stages=Array.from(el('ol').children,row=>({name:row.firstChild.value.trim(),seconds:Number(row.lastChild.value)}))
    const count=Number(repeats.value)
    if (!stages.length || stages.some(s=>!s.name || sensitive.test(s.name) || !(s.seconds>0 && s.seconds<=86400)) ||
        !Number.isInteger(count) || count<1 || count>1000000) {
      status.textContent='请补齐阶段名称、正数秒数和正整数重复次数，并移除疑似个人信息。'
      return
    }
    apply.disabled=true
    try {
      await post(t.id,'accept',{revision:t.revision})
      if(!active(t)) return
      t.accepted=true
      if(onApply({stages,repeats:count})!==false) cancel()
      else apply.disabled=false
    } catch(e) { if(active(t)){ status.textContent=e.message; apply.disabled=false } }
  }
  return ()=>{ closed=true;cancel();root.remove() }
}
