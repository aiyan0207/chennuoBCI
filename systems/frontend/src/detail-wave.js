import { api } from './api/client.js'

const el = id => document.getElementById(id)
const perPage = 12
let record, request, data, observer
function clear () {
  request?.abort()
  observer?.disconnect()
  record = data = null
  el('dwCanvas').hidden = el('dwRetry').hidden = true
  el('dwStatus').textContent = el('dwRange').textContent = ''
  el('dwChannels').replaceChildren()
  el('dwTime').max = 0
  for (const id of ['dwTime','dwPrev','dwNext','dwSpan','dwChannels']) el(id).disabled = true
}
function open (detail) {
  clear()
  record = detail
  const names = detail.metadata.channels
  const channels = el('dwChannels'), span = el('dwSpan'), slider = el('dwTime')
  for (let i=0; i<names.length; i+=perPage) {
    const last = Math.min(names.length,i+perPage)
    channels.add(new Option((i+1)+'–'+last+' / '+names.length, i))
  }
  span.value = '10'
  slider.value = 0
  span.disabled = false
  channels.disabled = names.length <= perPage
  el('dwPrev').onclick = () => load(+slider.value - +span.value)
  el('dwNext').onclick = () => load(+slider.value + +span.value)
  span.onchange = channels.onchange = slider.onchange = el('dwRetry').onclick = () => load(+slider.value)
  observer = new ResizeObserver(draw)
  observer.observe(el('dwCanvas').parentElement)
  load(0)
}
function locate (seconds, channel) {
  if (!record) return
  const index = record.metadata.channels.indexOf(channel)
  if (index >= 0) el('dwChannels').value = Math.floor(index/perPage)*perPage
  load(seconds - Number(el('dwSpan').value)/2)
  el('detailWave').scrollIntoView({block:'start'})
}
async function load (position) {
  if (!record) return
  request?.abort()
  request = new AbortController()
  const { signal } = request
  const meta = record.metadata, span = +el('dwSpan').value
  const slider = el('dwTime'), index = +el('dwChannels').value
  slider.max = Math.max(0,meta.duration_seconds-span)
  slider.value = position
  slider.disabled = +slider.max === 0
  const start = +slider.value, end = Math.min(meta.duration_seconds,start+span)
  el('dwPrev').disabled = start <= 0
  el('dwNext').disabled = start >= +slider.max
  el('dwRange').textContent = start.toFixed(2)+' – '+end.toFixed(2)+' 秒'
  el('dwCanvas').hidden = el('dwRetry').hidden = true
  data = null
  el('dwStatus').textContent = '正在读取原始波形…'
  const names = meta.channels.slice(index,index+perPage)
  const query = new URLSearchParams({start,end,points:10000,reference:'recorded'})
  if (names.some(name=>name.includes(',') || name.trim()!==name)) {
    for (const name of names) query.append('trace_name',name)
  } else query.set('channels',names.join(','))
  try {
    const result = await api('/api/files/'+record.id+'/signal?'+query,{signal})
    if (signal.aborted) return
    if (JSON.stringify(names)!==JSON.stringify(result.channels)) throw Error('通道名称不匹配，请核对服务版本')
    data = result
    el('dwStatus').textContent = data.sampling_rate_hz+' Hz · '+meta.channels.length+' 个 EEG 通道'+
      (data.times_seconds.length < Math.round((end-start)*data.sampling_rate_hz) ? ' · 已抽点显示，峰峰值仅按显示点计算' : '')
    el('dwCanvas').hidden = false
    draw()
  } catch (error) {
    if (signal.aborted) return
    data = null
    el('dwCanvas').hidden = true
    el('dwStatus').textContent = '波形读取失败，'+error.message
    el('dwRetry').hidden = false
  }
}
function draw () {
  if (!data) return
  const canvas = el('dwCanvas'), width = canvas.clientWidth, row = 46
  const height = row*data.traces.length+52, ratio = window.devicePixelRatio || 1
  const left = 85, right = width-115, top = 24
  const start = data.start_seconds, end = data.end_seconds
  const x = time => left + (right-left)*(time-start)/(end-start)
  canvas.style.height = height+'px'
  canvas.width = Math.round(width*ratio)
  canvas.height = Math.round(height*ratio)
  const ctx = canvas.getContext('2d')
  ctx.scale(ratio,ratio)
  ctx.font = '12px sans-serif'
  ctx.fillStyle = '#625b76'
  ctx.textAlign = 'center'
  const ticks = width < 800 ? 5 : 10
  for (let i=0;i<=ticks;i++) {
    const t = start+(end-start)*i/ticks
    ctx.fillText(t.toFixed(2)+' s',x(t),height-7)
    ctx.fillStyle = '#eeeaf5'
    ctx.fillRect(x(t),top,1,height-50)
    ctx.fillStyle = '#625b76'
  }
  const flat = record.quality?.items?.find(item => item.id === 'flat_channels')
  data.traces.forEach(({channel,unit,values},i)=>{
    const y = top+row*(i+.5)
    for (const range of flat?.intervals || []) {
      if (range.channel !== channel || range.end_seconds <= start || range.start_seconds >= end) continue
      const first = x(Math.max(start,range.start_seconds))
      ctx.fillStyle = '#ffaa002e'
      ctx.fillRect(first,y-row/2,x(Math.min(end,range.end_seconds))-first,row)
    }
    ctx.fillStyle = '#eeeaf5'
    ctx.fillRect(left,y,right-left,1)
    const min = Math.min(...values), max = Math.max(...values)
    ctx.fillStyle = '#463859'
    ctx.textAlign = 'right'
    ctx.fillText(channel,left-10,y+4,left-14)
    ctx.textAlign = 'left'
    ctx.fillText(Number((max-min).toPrecision(4))+' '+unit,right+10,y+4,100)
    ctx.strokeStyle = '#394f92'
    ctx.beginPath()
    values.forEach((v,j)=>{
      const px = x(data.times_seconds[j])
      const py = y - (v-(min+max)/2)/(max-min||1)*row*.78
      if (j) ctx.lineTo(px,py)
      else ctx.moveTo(px,py)
    })
    if (values.length === 1) ctx.arc(left,y,1.8,0,Math.PI*2)
    ctx.stroke()
  })
  let edge = left
  for (const event of record.displayed_events || []) {
    const t = event.onset_seconds
    if (t<start || t>=end) continue
    ctx.fillStyle = '#bb3d5577'
    ctx.fillRect(x(t),top,1,height-50)
    if (x(t)<edge) continue
    ctx.fillStyle = '#a92748'
    ctx.fillText(event.label,x(t),16,90)
    edge = x(t)+Math.min(90,ctx.measureText(event.label).width)+10
  }
}
export const detailWave = { open, clear, locate }
