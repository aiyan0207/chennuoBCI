import { api } from './api/client.js'
import './styles/purchases.css'

const escape = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const date = seconds => new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false })
const status = { active: '生效中', scheduled: '待生效', expired: '已到期', refunded: '已退款' }
const orderPeriod = order => date(order.starts_at) + ' 至 ' + date(order.expires_at)
const money = value => value == null ? '未记录' : '¥' + Number(value).toFixed(2)
const admin = (path, options) => api('/api/admin/' + path, options)

function orderInput (el) {
  return {
    order_no: el.order_no.value.trim(), user_id: Number(el.user_id.value),
    package_id: Number(el.package_id.value), paid_at: new Date(el.paid_at.value).getTime() / 1000
  }
}

function setupPreview (form, item, plan) {
  const el = form.elements
  const verified = form.querySelector('input[type=checkbox]')
  const panel = form.querySelector('[data-preview]')
  let ticket = 0
  async function refresh () {
    const seq = ++ticket
    verified.disabled = true
    verified.checked = false
    delete form.dataset.preview
    const body = item ? {} : orderInput(el)
    if (!item && (!body.order_no || !body.user_id || !body.package_id || !body.paid_at)) {
      panel.textContent = '填写订单号、购买用户、套餐和付款时间后自动试算。'
      return
    }
    panel.textContent = '正在核对授权时间…'
    try {
      const preview = await admin(item ? 'orders/' + item.id + '/refund-preview' : 'orders/preview',
        { method: 'POST', body: JSON.stringify(body) })
      if (seq !== ticket || !form.isConnected) return
      const order = item ? preview.order : preview
      const lines = [
        '客户 #' + order.user_id + ' · ' + plan(order.plan) + ' · 套餐标价 ' + money(order.price),
        status[order.status] + ' · ' + orderPeriod(order) + '（截止时刻不含）'
      ]
      if (item) {
        if (['active', 'scheduled'].includes(order.status)) {
          lines.push('撤销本单后，该授权空档优先使用' + plan(preview.fallback_plan) + '。账号失效期间不可用。')
          if (preview.manual_expires_at && preview.fallback_plan !== 'basic' && preview.manual_expires_at < order.expires_at) {
            lines.push('手动版于 ' + date(preview.manual_expires_at) + ' 到期，之后回到基础版。')
          }
        }
        if (preview.following) lines.push('后续订单保持原期 · ' + plan(preview.following.plan) + ' · ' + orderPeriod(preview.following))
      } else {
        if (preview.duplicate) lines.push('该订单已登记，确认后返回原订单，不重复开通。')
        if (preview.previous_end) lines.push('已有订单截止 ' + date(preview.previous_end))
        if (preview.status === 'scheduled') lines.push('顺延生效，付款后不会立即替换当前版本。')
        if (preview.status === 'expired') lines.push('本次补录的授权已到期。')
        if (preview.gap) lines.push('购买授权空档 · ' + orderPeriod(preview.gap))
        if (preview.unusable) lines.push('超过账号截止时间，以下区间无法使用 · ' + orderPeriod(preview.unusable) + '。购买不会自动延长账号。')
      }
      panel.replaceChildren(...lines.map(text => {
        const line = document.createElement('div')
        line.textContent = text
        return line
      }))
      if (!item && preview.unusable) {
        const link = document.createElement('a')
        link.href = '#/admin/users'
        link.textContent = '前往用户管理核对账号 #' + order.user_id + ' 的有效期'
        link.onclick = () => form.closest('dialog').close()
        panel.append(link)
      }
      form.dataset.preview = preview.preview_id
      verified.disabled = false
    } catch (error) {
      if (seq !== ticket) return
      panel.textContent = error.message
      const retry = document.createElement('button')
      retry.type = 'button'
      retry.textContent = '重新试算'
      retry.onclick = refresh
      panel.append(retry)
    }
  }
  if (!item) {
    for (const key of ['order_no', 'keyword', 'user_id', 'package_id', 'paid_at']) {
      el[key].addEventListener('input', refresh)
    }
  }
  refresh()
  return refresh
}

function setupUserSearch (form) {
  const { keyword, user_id: select } = form.elements
  const note = form.querySelector('[data-search-note]')
  let ticket = 0
  let timer
  async function search () {
    const current = ++ticket
    try {
      const data = await admin('users?' + new URLSearchParams({ q: keyword.value.trim(), status: 'active', page_size: '100' }))
      if (current !== ticket || !form.isConnected) return
      const users = data.items.filter(u => u.role === 'user')
      for (const u of users) select.add(new Option(u.username + ' · #' + u.id, u.id))
      note.textContent = data.total > 100 ? '仅展示前 100 条中的普通用户，请缩小搜索范围。' :
        users.length ? '' : '未找到已启用的普通用户，请更换关键词。'
    } catch (error) {
      if (current === ticket) note.textContent = error.message
    }
  }
  keyword.oninput = () => {
    ticket++
    clearTimeout(timer)
    select.replaceChildren(new Option('请选择购买用户', ''))
    note.textContent = '正在查找账号…'
    timer = setTimeout(search, 200)
  }
  keyword.oninput()
}

export function renderPurchases (tab, host) {
  const orders = tab === 'orders'
  let plans = []
  const plan = code => plans.find(p => p.id === code)?.name ?? code
  const createTitle = orders ? '录入已付款订单' : '新增套餐'
  host.innerHTML = `<div class="admin-bar"><h2>${orders ? '购买记录' : '套餐管理'}</h2>
    <div class="admin-inline"><button data-refresh>刷新</button><button class="primary" data-add>${createTitle}</button></div></div>
    <p class="admin-note">${orders
      ? '仅录入已核实付款的订单。首单从付款时间起算，续费和更换套餐排在已有授权之后。时间按本地时区显示。'
      : '套餐绑定软件版本等级和有效天数。修改版本功能会影响已购买用户。'}</p>
    ${orders ? '<form class="admin-filters"><input name="q" maxlength="128" aria-label="搜索购买记录" placeholder="搜索订单号或用户名"><button class="primary">查询</button><button type="reset">重置</button></form>' : ''}
    <div class="admin-flash" role="status"></div><div data-list aria-live="polite"></div>
    <dialog aria-labelledby="purchase-title"></dialog>`
  const list = host.querySelector('[data-list]')
  const flash = host.querySelector('.admin-flash')
  const filter = host.querySelector('form')
  const dialog = host.querySelector('dialog')
  let page = 1
  let ticket = 0
  let query = ''
  host.querySelector('[data-refresh]').onclick = () => load(page)
  host.querySelector('[data-add]').onclick = () => open()
  if (filter) {
    filter.onsubmit = event => { event.preventDefault(); query = filter.elements.q.value.trim(); load(1) }
    filter.onreset = () => { query = ''; load(1) }
  }
  dialog.onclose = () => { if (!dialog.open) dialog.replaceChildren() }
  load(1)

  async function load (next) {
    const current = ++ticket
    list.textContent = '加载中…'
    try {
      const [data, versions] = await Promise.all([
        admin(orders ? 'orders?' + new URLSearchParams({ page: next, q: query }) : 'packages'), admin('plans')
      ])
      if (current !== ticket || !list.isConnected) return
      plans = versions
      page = next
      if (!data.items.length && page > 1) return load(1)
      if (!data.items.length) {
        list.innerHTML = '<div class="admin-empty">' + (orders ? '暂无匹配的购买记录' : '暂无套餐，请新增套餐。') + '</div>'
        return
      }
      const headers = orders ? ['订单号 / 用户', '套餐 / 版本', '授权起止时间', '状态', '操作'] : ['套餐名称', '价格（元）', '软件版本等级', '时长', '状态', '操作']
      const rows = data.items.map((item, i) => orders
        ? `<tr><td class="admin-wrap"><b>${escape(item.order_no)}</b><div class="sub">${escape(item.username)} · #${item.user_id}</div></td>
          <td class="admin-wrap">${escape(item.package_name)}<div class="sub">${escape(plan(item.plan))} · ${money(item.price)}</div></td>
          <td>${date(item.starts_at)}<div class="sub">至 ${date(item.expires_at)}</div></td>
          <td><span class="purchase-status" data-active="${item.status === 'active'}">${status[item.status]}</span>
          ${item.account_state !== 'active' ? '<div class="sub">账号不可用</div>' : ''}
          ${item.unusable && item.status !== 'refunded' ? '<div class="sub">超出账号期限 · ' + orderPeriod(item.unusable) + '</div>' : ''}</td>
          <td>${item.status === 'refunded' ? '—' : `<button class="admin-danger" data-index="${i}">登记退款</button>`}</td></tr>`
        : `<tr><td class="admin-wrap"><b>${escape(item.name)}</b></td><td class="admin-wrap">${money(item.price)}</td>
          <td>${escape(plan(item.plan))}</td><td>${item.days} 天</td><td><span class="purchase-status" data-active="${!!item.active}">${item.active ? '已上架' : '已下架'}</span></td>
          <td><button data-index="${i}" ${!item.active && !plans.some(p => p.id === item.plan && p.active) ? 'disabled' : ''}>${item.active ? '下架' : '上架'}</button></td></tr>`)
      list.innerHTML = `<div class="tablewrap"><table><thead><tr>${headers.map(h => '<th>' + h + '</th>').join('')}</tr></thead>
        <tbody>${rows.join('')}</tbody></table></div>` + (orders ? `<div class="admin-page">共 ${data.total} 条
        <button data-prev ${page === 1 ? 'disabled' : ''}>上一页</button>${page} / ${Math.ceil(data.total / 15)}
        <button data-next ${page * 15 >= data.total ? 'disabled' : ''}>下一页</button></div>` : '')
      for (const button of list.querySelectorAll('[data-index]')) button.onclick = () => open(data.items[button.dataset.index])
      if (orders) {
        list.querySelector('[data-prev]').onclick = () => load(page - 1)
        list.querySelector('[data-next]').onclick = () => load(page + 1)
      }
    } catch (error) {
      if (current === ticket) list.textContent = error.message + '，请刷新重试。'
    }
  }

  async function open (item) {
    flash.textContent = ''
    const title = !item ? createTitle : orders ? '登记退款' : item.active ? '下架套餐' : '上架套餐'
    dialog.innerHTML = `<div class="admin-bar"><h2 id="purchase-title">${title}</h2><button data-close>关闭</button></div><div data-fields>加载中…</div>`
    dialog.querySelector('[data-close]').onclick = () => dialog.close()
    dialog.showModal()
    const fields = dialog.querySelector('[data-fields]')
    try {
      const [data, choices] = item ? [] : await Promise.all([admin(orders ? 'packages' : 'permissions'), admin('plans')])
      if (!fields.isConnected || !dialog.open) return
      const options = orders ? data?.items.filter(o => o.active && o.plan_active) : choices?.filter(p => p.active)
      if (!item && !options.length) {
        fields.innerHTML = orders ? '<p>暂无可用套餐，请先在套餐管理中上架套餐。</p>' : '<p>请先启用一个软件版本。</p>'
        return
      }
      const content = item ? orders
        ? `<p>订单 ${escape(item.order_no)} · ${escape(item.username)} · ${escape(item.package_name)}</p><p>${orderPeriod(item)}</p>
           <p class="admin-note">请确认已在收款渠道完成退款。本操作只撤销该订单对应的授权区间，不会退回资金或移动后续订单的时间。</p>`
        : `<p>${escape(item.name)} · ${escape(plan(item.plan))} · ${item.days} 天</p><p class="admin-note">上下架只影响新订单，已有订单继续按原授权时间执行。</p>`
        : orders
          ? `<label>付款渠道订单号<input name="order_no" required maxlength="128" autocomplete="off"></label>
             <label>查找用户<input name="keyword" placeholder="输入用户名或编号" autocomplete="off"></label>
             <div data-search-note class="sub" role="status"></div><label>购买用户<select name="user_id" required></select></label>
             <label>已购套餐<select name="package_id" required><option value="">请选择套餐</option></select></label>
             <label>实际付款时间（本地时间）<input name="paid_at" type="datetime-local" step="1" required></label>
             <div class="sub">同一用户的多笔订单请按付款时间从早到晚录入。</div>`
          : `<label>套餐名称<input name="name" required maxlength="64"></label>
             <label>价格（元）<input name="price" type="number" required min="0" step="0.01"></label>
             <label>软件版本等级<select name="plan" required></select></label>
             <div class="sub" data-access aria-live="polite"></div>
             <label>有效天数<input name="days" type="number" required min="1" max="3650" step="1"></label>`
      fields.innerHTML = `<form>${content}<label>操作原因<textarea name="reason" rows="2" maxlength="300" required></textarea></label>
        ${orders ? `<div class="admin-note" data-preview aria-live="polite"></div><label class="purchase-verified"><input type="checkbox" required>${item ? '确认已在外部退款并撤销授权' : '已核实付款、购买用户和套餐，确认开通'}</label>` : ''}
        <div class="admin-error" role="alert"></div><div class="admin-actions">
        <button type="submit" class="${orders && item ? 'admin-danger' : 'primary'}">确认${title}</button><button type="button">取消</button></div></form>`
      const form = fields.querySelector('form')
      const el = form.elements
      if (!item) {
        if (orders) {
          for (const o of options) {
            const version = choices.find(p => p.id === o.plan)?.name ?? o.plan
            el.package_id.add(new Option([o.name, version, o.days + ' 天', money(o.price)].join(' · '), o.id))
          }
          setupUserSearch(form)
        } else {
          for (const p of options) el.plan.add(new Option(p.name, p.id))
          el.plan.onchange = () => {
            const version = options.find(p => p.id === el.plan.value)
            form.querySelector('[data-access]').textContent = version.grants.length
              ? '套餐开放功能为' + version.grants.map(key => data.catalog[key]).join('、') : '该版本未开放任何功能'
          }
          el.plan.onchange()
        }
      }
      form.querySelector('[type=button]').onclick = () => dialog.close()
      const refreshPreview = orders ? setupPreview(form, item, plan) : null
      form.onsubmit = async event => {
        event.preventDefault()
        const error = form.querySelector('[role=alert]')
        const body = { reason: el.reason.value.trim() }
        if (!body.reason) { error.textContent = '请填写操作原因'; return }
        if (item && !orders) Object.assign(body, { revision: item.revision, active: !item.active })
        if (!item && orders) {
          const order = orderInput(el)
          if (!/^\S+$/.test(order.order_no) || !Number.isFinite(order.paid_at)) {
            error.textContent = '请填写订单号和有效的已付款时间'
            return
          }
          Object.assign(body, order)
        } else if (!item) {
          const name = el.namedItem('name').value.trim()
          if (!name) { error.textContent = '请填写套餐名称'; return }
          Object.assign(body, { name, price: Number(el.price.value), plan: el.plan.value, days: Number(el.days.value) })
        }
        if (orders) {
          if (!form.dataset.preview || !form.querySelector('input[type=checkbox]').checked) {
            error.textContent = '请核对试算结果并确认'
            return
          }
          body.preview_id = form.dataset.preview
        }
        const controls = dialog.querySelectorAll('button,input,textarea,select')
        controls.forEach(c => { c.disabled = true })
        dialog.oncancel = event => event.preventDefault()
        try {
          const path = item ? tab + '/' + item.id + (orders ? '/refund' : '') : tab
          const saved = await admin(path, { method: item && !orders ? 'PATCH' : 'POST', body: JSON.stringify(body) })
          dialog.close()
          flash.textContent = orders && !item
            ? (saved.duplicate ? '该订单已存在，未重复开通。' : '订单已录入。') + status[saved.status] + ' · ' + orderPeriod(saved)
            : title + '已完成'
          if (!item && filter) filter.reset()
          else load(page)
        } catch (err) { error.textContent = err.message } finally {
          controls.forEach(c => { c.disabled = false })
          dialog.oncancel = null
          if (dialog.open && refreshPreview) refreshPreview()
        }
      }
    } catch (err) { fields.textContent = err.message + '，请关闭后重试。' }
  }
}
