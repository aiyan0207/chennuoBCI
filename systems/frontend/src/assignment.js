import { api } from './api/client.js'

export async function mountAssignment(id, folders, files, can, refresh) {
  const card = document.createElement('section')
  card.className = 'card recording-details-card'
  document.getElementById('assignmentDetail').replaceChildren(card)
  card.innerHTML = '<h2>采集归属</h2><p role="status">正在读取归属…</p>'
  const status = card.querySelector('p')
  const url = '/api/files/' + id + '/assignment'
  const projectName = key => folders.find(f => f.id === key)?.name || '未选择项目'
  const path = a => a?.subject ? [projectName(a.project), a.subject, a.session, a.batch].join(' / ') : '待归属'
  try {
    const state = await api(url)
    if (!card.isConnected) return
    const current = state.history[0]
    status.textContent = path(current) + (current?.subject ? '' : ' · 可单独分析，暂不计入受试者统计')
    if (state.history.length) {
      const history = document.createElement('details')
      history.innerHTML = '<summary>归属变更记录</summary>'
      for (const row of state.history) {
        const p = document.createElement('p')
        p.textContent = '#' + row.revision + ' · ' + new Date(row.confirmed_at*1000).toLocaleString() +
          ' · ' + path(row) + ' · ' + row.reason
        history.append(p)
      }
      card.append(history)
    }
    if (!can('recording.upload')) return
    if (!folders.length) {
      status.textContent += '。请先在项目管理中新建项目。'
      return
    }
    const form = document.createElement('form')
    form.innerHTML = `<fieldset style="border:0;padding:0;min-width:0">
      <div class="formgrid"><label>项目<select name="project" required></select></label></div>
      <p class="sub">请勿填写姓名。编号可用字母、数字、下划线和短横线，统一转为大写。同项目下相同编号路径合并统计。</p>
      <label>操作原因<input name="reason" required maxlength="200" placeholder="填写核对依据或更正原因"></label>
      <p class="sub" role="note"></p>
      <label style="display:flex;align-items:center;gap:6px"><input style="width:auto" type="checkbox" required name="confirmed">已核实本次操作及影响</label>
      <button class="primary" type="submit">保存归属</button>
      <button type="submit" value="clear">撤销归属</button>
      <p role="alert"></p></fieldset>`
    card.append(form)
    const fields = form.elements
    fields.project.add(new Option('请选择项目',''))
    for (const f of folders) fields.project.add(new Option(f.name, f.id))
    fields.project.value = state.project || ''
    form.querySelector('[value="clear"]').hidden = !current?.subject
    const names = ['subject','session','batch']
    const lists = names.map((key,i) => {
      const label = document.createElement('label')
      label.textContent = ['匿名受试者编号','实验会话编号','采集批次编号'][i]
      const input = document.createElement('input')
      const list = document.createElement('datalist')
      list.id = 'assignment-' + key
      input.setAttribute('list',list.id)
      input.name = key
      input.maxLength = 40
      input.pattern = '[a-zA-Z0-9_\\-]+'
      input.value = current?.[key] || ''
      input.required = true
      label.append(input,list)
      form.querySelector('.formgrid').append(label)
      return list
    })
    function preview() {
      fields.confirmed.checked = false
      let matches = files.filter(f => f.folder === Number(fields.project.value) && f.assignment)
      names.forEach((key,i) => {
        lists[i].replaceChildren(...Array.from(new Set(matches.map(f => f.assignment[key])), v => new Option(v,v)))
        matches = matches.filter(f => f.assignment[key] === fields[key].value.toUpperCase())
      })
      form.querySelector('[role=note]').textContent = '保存将更新当前记录及项目统计。目标批次已有 ' +
        matches.length + ' 条记录。撤销仅解除受试者、会话和批次关联，保留所在项目。历史快照 ' +
        state.snapshots + ' 份和原始文件保持不变。'
    }
    preview()
    form.oninput = e => { if (e.target !== fields.confirmed) preview() }
    form.onsubmit = async e => {
      e.preventDefault()
      const clear = e.submitter?.value === 'clear'
      const body = { project:clear ? state.project : Number(fields.project.value), revision:state.revision,
        reason:fields.reason.value.trim(), confirmed:fields.confirmed.checked, clear }
      if (!clear) for (const key of names) body[key] = fields[key].value
      if (clear && !window.confirm('确认解除当前记录的采集归属？')) return
      fields[0].disabled = true
      let saved = false
      try {
        await api(url,{method:'PUT',body:JSON.stringify(body)})
        saved = true
        const updated = await refresh()
        if (card.isConnected) await mountAssignment(id,folders,updated,can,refresh)
      } catch (error) {
        fields[0].disabled = saved
        form.querySelector('[role=alert]').textContent = saved ? '已保存，请刷新页面查看。' : error.message
      }
    }
  } catch (error) { status.textContent = error.message }
}
