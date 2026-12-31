import './styles/event-alignment.css'

const number = value => Number.isFinite(value) ? String(Number(value.toPrecision(9))) : '—'

export function alignmentEditor (host, invalidate) {
  host.innerHTML = `
    <summary>高级设置 · 事件时间对齐</summary>
    <p class="sub">可填写同一同步标记在事件日志和 EEG 中的秒数。只使用勾选为可靠的同步点。单点用于核对固定偏移，至少两个时间分离的可靠点才能估算漂移。预览只采用手动填写的固定偏移，不自动校正漂移。</p>
    <div class="ev-points"></div>
    <button type="button">＋ 添加同步点</button>`
  const points = host.querySelector('.ev-points')
  host.lastElementChild.onclick = () => {
    const row = document.createElement('div')
    row.className = 'ev-point'
    row.innerHTML = `
      <label>事件日志（秒）<input type="number" step="any"></label>
      <label>EEG 记录（秒）<input type="number" step="any"></label>
      <label class="event-confirm-label"><input type="checkbox">可靠同步点</label>
      <button type="button">移除</button>`
    row.lastElementChild.onclick = () => { row.remove(); invalidate() }
    points.append(row)
    invalidate()
    row.querySelector('input').focus()
  }
  return {
    clear () { points.replaceChildren() },
    read () {
      return Array.from(points.children, (row, i) => {
        const [source, eeg, reliable] = row.querySelectorAll('input')
        for (const field of [source, eeg]) {
          if (!Number.isFinite(field.valueAsNumber)) {
            host.open = true
            field.focus()
            throw Error('请补齐第 ' + (i + 1) + ' 个同步点的时间，或移除该点。')
          }
        }
        return { source_seconds: source.valueAsNumber, eeg_seconds: eeg.valueAsNumber, reliable: reliable.checked }
      })
    }
  }
}

export function renderAlignment (host, result, title) {
  host.replaceChildren()
  if (!result) return
  const heading = document.createElement('strong')
  heading.textContent = title
  const points = result.sync_points || []
  const reliable = points.filter(p => p.reliable).length
  const stats = document.createElement('p')
  const estimate = result.status === 'estimated' && result.range_seconds
    ? '估算漂移 ' + number(result.drift_ppm) + ' ppm，适用日志范围 ' + result.range_seconds.map(number).join(' 至 ') + ' 秒，最大拟合残差 ' + number(result.max_abs_fit_residual_ms) + ' ms。未应用漂移校正。'
    : '未能评估漂移，需至少两个时间分离的可靠同步点。'
  stats.textContent = '可靠同步点 ' + reliable + ' / ' + points.length + '。' +
    (Number.isFinite(result.max_abs_residual_ms) ? '最大固定偏移残差 ' + number(result.max_abs_residual_ms) + ' ms。' : '') + estimate
  host.append(heading, stats)
  if (!points.length) return
  const table = document.createElement('table')
  table.innerHTML = '<thead><tr><th>日志秒</th><th>EEG 秒</th><th>可靠</th><th>固定偏移残差 (ms)</th><th>拟合残差 (ms)</th></tr></thead>'
  const body = table.createTBody()
  for (const p of points) {
    const row = body.insertRow()
    for (const value of [number(p.source_seconds), number(p.eeg_seconds), p.reliable ? '是' : '否',
      number(p.residual_ms), number(p.fit_residual_ms)]) row.insertCell().textContent = value
  }
  host.append(table)
}
