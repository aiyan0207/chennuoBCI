import './styles/flow-canvas.css'

const kinds = {
  prepare: '准备', cue: '提示', action: '任务', rest: '休息', custom: '自定义'
}
const maxStages = 128
const format = value => Number(value.toPrecision(10)).toString()

function legacyKind (name) {
  if (/提示|cue/i.test(name)) return 'cue'
  return ({ 准备: 'prepare', 运动执行: 'action', 运动想象: 'action', 静息: 'rest', 休息: 'rest' })[name] || 'custom'
}

function numberOrNull (input) {
  return Number.isFinite(input.valueAsNumber) ? input.valueAsNumber : null
}

export function createFlowCanvas (host, onChange) {
  host.classList.add('flow-canvas')
  host.innerHTML = `
    <div class="flow-bar">
      <label>完整流程重复 <input type="number" name="repeats" min="1" max="1000000" step="1" required> 次</label>
      <output class="flow-total"></output>
      <button type="button" data-flow="add">＋ 添加阶段</button>
    </div>
    <div class="flow-hint">拖动卡片顶部或点击箭头排序。选择某个阶段的起点作为时间零点，不改变原始事件时间。</div>
    <ol class="flow-line" aria-label="阶段顺序"></ol>
    <div class="flow-axis">
      <div class="flow-track"></div>
      <div class="flow-limits"><span></span><b>单次流程 · 相对时间（秒）</b><span></span></div>
    </div>
    <div class="flow-warning" role="status"></div>`
  const line = host.querySelector('.flow-line')
  const track = host.querySelector('.flow-track')
  const axis = host.querySelector('.flow-axis')
  const limits = host.querySelector('.flow-limits')
  const repeats = host.querySelector('[name=repeats]')
  const add = host.querySelector('[data-flow=add]')
  const total = host.querySelector('.flow-total')
  const warning = host.querySelector('.flow-warning')
  let stages = []
  let origin, dragging

  function update () {
    const edges = [0]
    for (const step of stages) edges.push(edges.at(-1) + step.duration)
    const length = edges.at(-1)
    const zero = edges[stages.indexOf(origin)]
    const valid = stages.length && stages.every(s => s.duration > 0 && s.duration <= 86400)
    const count = numberOrNull(repeats)
    const countOK = Number.isInteger(count) && count > 0 && count <= 1000000
    warning.textContent = !valid ? '每个阶段的时长须大于 0 秒且不超过 86400 秒。'
      : !countOK ? '完整流程重复次数须为 1 至 1000000 的整数。'
        : stages.some(s => !s.name.trim()) ? '请填写每个阶段的名称。' : ''
    total.textContent = stages.length + ' 个阶段　单次 ' + (valid ? format(length) : '—') +
      ' 秒　预计总时长 ' + (valid && countOK ? format(length * count) : '—') + ' 秒'
    axis.hidden = !valid
    add.disabled = stages.length >= maxStages
    add.title = add.disabled ? '最多添加 128 个阶段' : ''
    if (valid) {
      limits.firstElementChild.textContent = format(-zero)
      limits.lastElementChild.textContent = format(length - zero)
    }
    for (const [i, stage] of stages.entries()) {
      const card = line.children[i]
      const segment = track.children[i]
      const range = valid ? format(edges[i] - zero) + ' 至 ' + format(edges[i+1] - zero) + ' 秒' : '—'
      card.dataset.kind = segment.dataset.kind = stage.kind
      card.querySelector('.flow-range').textContent = range
      segment.title = stage.name + ' · ' + range
      segment.style.width = valid ? stage.duration / length * 100 + '%' : '0'
      segment.textContent = valid && stage.duration / length >= 0.08 ? i + 1 : ''
    }
  }

  function changed () {
    update()
    onChange()
  }
  function redraw (focus, action) {
    render()
    const card = line.children[stages.indexOf(focus)]
    const control = action && card.querySelector('[data-flow=' + action + ']')
    const target = control && !control.disabled ? control : card.querySelector('input')
    target.focus({ preventScroll: true })
    card.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    onChange()
  }
  function move (stage, to) {
    const from = stages.indexOf(stage)
    if (from === to || from < 0 || to < 0 || to >= stages.length) return
    stages.splice(from, 1)
    stages.splice(to, 0, stage)
    redraw(stage, to < from ? 'prev' : 'next')
  }

  function render () {
    dragging = null
    line.replaceChildren()
    track.replaceChildren()
    stages.forEach((stage, i) => {
      const isOrigin = stage === origin
      const card = document.createElement('li')
      const segment = document.createElement('span')
      line.append(card)
      track.append(segment)
      card.className = 'flow-step'
      card.classList.toggle('flow-origin', isOrigin)
      segment.classList.toggle('flow-zero', isOrigin)
      card.innerHTML = `
        <div class="flow-handle" draggable="true" title="拖动调整阶段顺序">
          <b>⠿　阶段 ${String(i+1).padStart(2,'0')}</b><span class="flow-range"></span>
        </div>
        <label>阶段名称<input name="stage_name" required maxlength="120"></label>
        <div class="flow-pair">
          <label>类型<select name="kind"></select></label>
          <label>时长（秒）<input name="duration" type="number" step="any" min="0" max="86400" required></label>
        </div>
        <button type="button" data-flow="lock" aria-pressed="${isOrigin}">${isOrigin ? '✓ 起点为零点' : '设起点为零点'}</button>
        <div class="flow-tools">
          <button type="button" data-flow="prev" aria-label="前移阶段" title="前移">←</button>
          <button type="button" data-flow="next" aria-label="后移阶段" title="后移">→</button>
          <button type="button" data-flow="duplicate">复制</button>
          <button type="button" data-flow="delete">删除</button>
        </div>`
      const name = card.querySelector('[name=stage_name]')
      const duration = card.querySelector('[name=duration]')
      const kind = card.querySelector('[name=kind]')
      for (const [value, label] of Object.entries(kinds)) kind.add(new Option(label, value))
      name.value = stage.name
      duration.value = stage.duration ?? ''
      kind.value = stage.kind
      name.oninput = () => { stage.name = name.value; changed() }
      duration.oninput = () => { stage.duration = numberOrNull(duration); changed() }
      kind.onchange = () => { stage.kind = kind.value; changed() }
      const button = key => card.querySelector('[data-flow=' + key + ']')
      button('prev').disabled = i === 0
      button('next').disabled = i === stages.length - 1
      button('duplicate').disabled = stages.length >= maxStages
      button('delete').disabled = isOrigin || stages.length === 1
      if (isOrigin) button('delete').title = '请先将零点设在其他阶段'
      button('lock').onclick = () => {
        if (isOrigin) return
        origin = stage
        redraw(stage, 'lock')
      }
      button('prev').onclick = () => move(stage, i - 1)
      button('next').onclick = () => move(stage, i + 1)
      button('duplicate').onclick = () => {
        const copy = {...stage}
        stages.splice(i+1, 0, copy)
        redraw(copy)
      }
      button('delete').onclick = () => {
        stages.splice(i, 1)
        redraw(stages[i] || stages[i-1])
      }
      const handle = card.querySelector('.flow-handle')
      handle.ondragstart = event => {
        if (name.matches(':disabled')) return event.preventDefault()
        dragging = stage
        event.dataTransfer.effectAllowed = 'move'
        event.dataTransfer.setData('text/plain', String(i+1))
      }
      handle.ondragend = () => {
        dragging = null
        for (const el of line.children) el.classList.remove('flow-drop')
      }
      card.ondragover = event => {
        if (!dragging || dragging === stage || name.matches(':disabled')) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
        card.classList.add('flow-drop')
      }
      card.ondragleave = event => {
        if (!card.contains(event.relatedTarget)) card.classList.remove('flow-drop')
      }
      card.ondrop = event => {
        if (!dragging) return
        event.preventDefault()
        if (!name.matches(':disabled')) move(dragging, i)
      }
    })
    update()
  }

  repeats.oninput = changed
  add.onclick = () => {
    const stage = { name: '新阶段', kind: 'custom', duration: 1 }
    stages.push(stage)
    if (!origin) origin = stage
    redraw(stage)
  }
  return {
    set (config) {
      stages = config.stages.map(({ name='', duration=null, kind }) => ({name, duration, kind: kind ?? legacyKind(name)}))
      origin = stages[config.lock_stage] ?? stages[0]
      repeats.value = config.repeats === undefined ? 1 : config.repeats ?? ''
      render()
    },
    get () {
      return {
        stages: stages.map(stage => ({ ...stage, name: stage.name.trim() })),
        lock_stage: origin ? stages.indexOf(origin) : null,
        repeats: numberOrNull(repeats)
      }
    }
  }
}
