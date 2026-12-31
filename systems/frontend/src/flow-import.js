export function mountFlowImport (panel, api, url, apply) {
  const box = document.createElement('section')
  box.className = 'flow-import'
  box.innerHTML = `
    <div class="pg-shortcut"><b>从录音或文件识别流程</b>
      <button type="button" class="primary">选择文件并识别</button></div>
    <input hidden type="file" accept=".wav,.mp3,.m4a,.aac,.ogg,.opus,.flac,.webm,.wma,.txt,.md,.csv,.tsv,.json,.docx">
    <p class="sub">普通话录音（WAV、MP3、M4A 等，限 50 MiB、30 分钟）或 TXT、MD、Word（DOCX）、CSV、TSV、JSON（限 5 MiB）。仅在本机服务识别。</p>
    <div class="sub">例如“准备两秒，动作提示一秒，左手运动四秒，休息三秒，重复六十次”。表格可使用列名「阶段名称、时长(秒)、重复次数」。</div>
    <p role="status"></p>
    <div hidden class="flow-preview">
      <label>识别文本或文档摘录（最多 4000 字）<textarea rows="3"></textarea></label>
      <button type="button" data-reparse>按上方文字重新识别</button>
      <ol></ol><p class="flow-notes"></p>
      <div class="pg-buttons"><label>时间零点<select></select></label>
        <button type="button" class="primary" data-use>确认导入草稿</button>
        <button type="button" data-cancel>取消</button></div>
    </div>`
  panel.before(box)
  const el = s => box.querySelector(s)
  const file = el('input'), choose = el('button'), preview = el('.flow-preview')
  const status = el('[role=status]'), source = el('textarea'), lock = el('select')
  const use = el('[data-use]'), reparse = el('[data-reparse]')
  let name, result
  choose.onclick = () => file.click()
  file.onchange = () => {
    const selected = file.files[0]
    if (!selected) return
    file.value = ''
    name = selected.name.replace(/\.[^.]+$/, '').slice(0,80)
    read(selected)
  }
  source.oninput = () => { use.disabled = true; status.textContent = '文本已修改，请重新识别后导入。' }
  reparse.onclick = () => read(new File([source.value], '流程.txt'), true)
  el('[data-cancel]').onclick = () => {
    result = null
    preview.hidden = true
    source.value = status.textContent = ''
  }
  use.onclick = () => {
    if (lock.value === '') { status.textContent = '请选择作为时间零点的阶段。'; lock.focus(); return }
    if (apply({name:name || '导入流程', stages:result.stages, repeats:result.repeats, lock_stage:Number(lock.value)})) {
      el('[data-cancel]').click()
      status.textContent = '已填入草稿。请核对分析目标、阶段、重复次数和事件映射，再保存正式方案。'
    }
  }
  async function read (upload, edited=false) {
    preview.hidden = !edited
    choose.disabled = reparse.disabled = use.disabled = source.disabled = true
    el('[data-cancel]').disabled = true
    status.textContent = '正在识别 ' + upload.name + '，长录音可能需要几分钟…'
    const body = new FormData()
    body.append('file', upload)
    try {
      result = await api(url+'/recognize',{method:'POST',body})
      if (!box.isConnected) return
      source.value = result.text
      status.textContent = name+' · '+result.stages.length+' 个阶段 · 重复次数 '+(result.repeats ?? '待填写')
      lock.replaceChildren(new Option('请选择阶段起点',''))
      el('ol').replaceChildren(...result.stages.map((s,i) => {
        lock.add(new Option((i+1)+' · '+s.name,i))
        const li = document.createElement('li')
        li.textContent = s.name+' · '+(s.duration == null ? '待补时长' : s.duration+' 秒')
        return li
      }))
      el('.flow-notes').textContent = result.warnings.join(' ')
      use.disabled = !result.stages.length
      preview.hidden = false
    } catch (error) {
      status.textContent = error.message
    } finally {
      choose.disabled = reparse.disabled = source.disabled = el('[data-cancel]').disabled = false
    }
  }
}
