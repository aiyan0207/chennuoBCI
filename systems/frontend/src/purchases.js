import { api } from './api/client.js'
import './styles/purchases.css'

const escape = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const date = seconds => new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false })
const status = { active: '生效中', scheduled: '待生效', expired: '已到期', refunded: '已退款' }
const orderPeriod = order => date(order.starts_at) + ' 至 ' + date(order.expires_at)
const admin = (path, options) => api('/api/admin/' + path, options)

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
      : '套餐绑定业务角色和软件版本等级。购买期间只开放两者共同允许的功能。修改角色或版本功能会影响已购买用户。'}</p>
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
        list.innerHTML = '<div class="admin-empty">' + (orders ? '暂无匹配的购买记录' : '暂无套餐，请先创建角色并新增套餐。') + '</div>'
        return
      }
      const headers = orders ? ['订单号 / 用户', '套餐 / 角色', '授权起止时间', '状态', '操作'] : ['套餐名称', '业务角色', '软件版本等级', '时长', '状态', '操作']
      const rows = data.items.map((item, i) => orders
        ? `<tr><td class="admin-wrap"><b>${escape(item.order_no)}</b><div class="sub">${escape(item.username)} · #${item.user_id}</div></td>
          <td class="admin-wrap">${escape(item.package_name)}<div class="sub">${escape(item.role_name)} · ${escape(plan(item.plan))}</div></td>
          <td>${date(item.starts_at)}<div class="sub">至 ${date(item.expires_at)}</div></td>
          <td><span class="purchase-status" data-active="${item.status === 'active'}">${status[item.status]}</span></td>
          <td>${item.status === 'refunded' ? '—' : `<button class="admin-danger" data-index="${i}">登记退款</button>`}</td></tr>`
        : `<tr><td class="admin-wrap"><b>${escape(item.name)}</b></td><td class="admin-wrap">${escape(item.role_name || '角色已删除')}</td>
          <td>${escape(plan(item.plan))}</td><td>${item.days} 天</td><td><span class="purchase-status" data-active="${!!item.active}">${item.active ? '已上架' : '已下架'}</span></td>
          <td><button data-index="${i}" ${!item.active && !item.role_name ? 'disabled' : ''}>${item.active ? '下架' : '上架'}</button></td></tr>`)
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
      const [data, choices] = item ? [] : await Promise.all([admin(orders ? 'packages' : 'roles'), admin('plans')])
      if (!fields.isConnected || !dialog.open) return
      const options = data?.items.filter(o => !orders || o.active)
      if (!item && !options.length) {
        fields.innerHTML = orders ? '<p>暂无可用套餐，请先在套餐管理中上架套餐。</p>' : '<p>请先在角色管理中新增角色。</p>'
        return
      }
      const content = item ? orders
        ? `<p>订单 ${escape(item.order_no)} · ${escape(item.username)} · ${escape(item.package_name)}</p><p>${orderPeriod(item)}</p>
           <p class="admin-note">请确认已在收款渠道完成退款。本操作只撤销该订单对应的授权区间，不会退回资金或移动后续订单的时间。</p>`
        : `<p>${escape(item.name)} · ${escape(item.role_name)} · ${item.days} 天</p><p class="admin-note">上下架只影响新订单，已有订单继续按原授权时间执行。</p>`
        : orders
          ? `<label>付款渠道订单号<input name="order_no" required maxlength="128" autocomplete="off"></label>
             <label>查找用户<input name="keyword" placeholder="输入用户名或编号" autocomplete="off"></label>
             <div data-search-note class="sub" role="status"></div><label>购买用户<select name="user_id" required></select></label>
             <label>已购套餐<select name="package_id" required><option value="">请选择套餐</option></select></label>
             <label>实际付款时间（本地时间）<input name="paid_at" type="datetime-local" step="1" required></label>
             <div class="sub">同一用户的多笔订单请按付款时间从早到晚录入。</div>`
          : `<label>套餐名称<input name="name" required maxlength="64"></label>
             <label>业务角色<select name="permission_id" required><option value="">请选择角色</option></select></label>
             <label>软件版本等级<select name="plan" required></select></label>
             <div class="sub" data-access aria-live="polite"></div>
             <label>有效天数<input name="days" type="number" required min="1" max="3650" step="1"></label>`
      fields.innerHTML = `<form>${content}<label>操作原因<textarea name="reason" rows="2" maxlength="300" required></textarea></label>
        ${orders ? `<label class="purchase-verified"><input type="checkbox" required>${item ? '已核实退款完成，确认撤销本单授权' : '已核实付款、购买用户和套餐，确认开通'}</label>` : ''}
        <div class="admin-error" role="alert"></div><div class="admin-actions">
        <button type="submit" class="${orders && item ? 'admin-danger' : 'primary'}">确认${title}</button><button type="button">取消</button></div></form>`
      const form = fields.querySelector('form')
      const el = form.elements
      if (!item) {
        const select = orders ? el.package_id : el.permission_id
        for (const o of options) select.add(new Option(orders ? [o.name, o.role_name, choices.find(p => p.id === o.plan)?.name ?? o.plan, o.days + ' 天'].join(' · ') : o.name, o.id))
        if (orders) setupUserSearch(form)
        else {
          for (const p of choices) el.plan.add(new Option(p.name, p.id))
          el.plan.value = 'basic'
          select.onchange = el.plan.onchange = () => {
            const group = options.find(o => o.id === Number(select.value))
            const version = choices.find(p => p.id === el.plan.value)
            const effective = group?.grants.filter(key => version?.grants.includes(key)) ?? []
            form.querySelector('[data-access]').textContent = !group ? '' : effective.length
              ? '套餐开放功能：' + effective.map(key => data.catalog[key]).join('、') : '该角色与版本没有共同开放的功能'
          }
        }
      }
      form.querySelector('[type=button]').onclick = () => dialog.close()
      form.onsubmit = async event => {
        event.preventDefault()
        const error = form.querySelector('[role=alert]')
        const body = { reason: el.reason.value.trim() }
        if (!body.reason) { error.textContent = '请填写操作原因'; return }
        if (item && !orders) Object.assign(body, { revision: item.revision, active: !item.active })
        if (!item && orders) {
          const paid = new Date(el.paid_at.value).getTime()
          if (!/^\S+$/.test(el.order_no.value.trim()) || !Number.isFinite(paid) || paid > Date.now()) {
            error.textContent = '请填写订单号和有效的已付款时间'
            return
          }
          Object.assign(body, { order_no: el.order_no.value.trim(), user_id: Number(el.user_id.value), package_id: Number(el.package_id.value), paid_at: paid / 1000 })
        } else if (!item) {
          const name = el.namedItem('name').value.trim()
          if (!name) { error.textContent = '请填写套餐名称'; return }
          Object.assign(body, { name, permission_id: Number(el.permission_id.value), plan: el.plan.value, days: Number(el.days.value) })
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
        }
      }
    } catch (err) { fields.textContent = err.message + '，请关闭后重试。' }
  }
}
