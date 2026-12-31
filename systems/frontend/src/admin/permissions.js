import { escape, table, loadMeta } from './shared.js'

export function mountPermissions ({ list, refresh }) {
  let seq = 0
  let perms
  let plans = []
  let labels = codes => codes.join('、') || '无'
  let endpointMode = false
  let endpointSearch = ''

  async function load () {
    const ticket = ++seq
    list.textContent = '加载中…'
    try {
      const meta = await loadMeta()
      if (ticket !== seq || !list.isConnected) return
      perms = meta.perms
      plans = meta.plans
      labels = meta.labels
      list.innerHTML = `<div class="admin-filters">
        <button type="button" data-features>功能权限列表</button>
        <button type="button" data-endpoints>API 接口列表</button>
        <input type="search" aria-label="搜索接口或功能" placeholder="搜索功能、编码或路径">
        </div><div data-catalog></div>`
      const features = list.querySelector('[data-features]')
      const endpoints = list.querySelector('[data-endpoints]')
      const search = list.querySelector('input')
      search.value = endpointSearch
      function renderCatalog () {
        features.classList.toggle('primary', !endpointMode)
        endpoints.classList.toggle('primary', endpointMode)
        const match = text =>
          text.toLowerCase().includes(endpointSearch.trim().toLowerCase())
        const rows = endpointMode
          ? perms.endpoints
              .filter(e =>
                match([e.method, e.path, ...e.codes, labels(e.codes),
                  ...perms.items.filter(i => e.codes.includes(i.code)).map(i => i.module)].join(' '))
              )
              .map(
                e =>
                  `<tr><td><strong>${escape(
                    e.method
                  )}</strong></td><td class="admin-wrap">${escape(
                    e.path
                  )}</td>
            <td class="admin-wrap">${escape(labels(e.codes))}
            <details><summary>前置功能和授权版本</summary>${e.codes.map(code =>
              `<p>${escape(code)} · 依赖 ${escape(labels(perms.dependencies[code] || []))}<br>
              已选版本　${escape(plans.filter(p => p.grants.includes(code)).map(p => p.name).join('、') || '无')}</p>`).join('')}</details></td></tr>`
              )
          : perms.items
              .filter(i =>
                match([i.module, i.name, i.code, ...i.resources].join(' '))
              )
              .map(item => {
                const parents = perms.dependencies[item.code] || []
                return `<tr><td>${escape(
                  item.module
                )}</td><td class="admin-wrap">${escape(
                  item.name
                )}<div class="sub">${escape(item.code)}</div></td>
              <td>${
                item.resources.length
                  ? `<details><summary>${item.resources.length} 条</summary>${item.resources.map(r => `<p class="admin-wrap">${escape(r)}</p>`).join('')}</details>`
                  : '界面操作'
              }</td><td class="admin-wrap">${
                  parents.length ? escape(labels(parents)) : '—'
                }</td>
              ${plans
                .map(
                  p =>
                    `<td>${
                      p.grants.includes(item.code)
                        ? '<span class="badge">已选</span>'
                        : '—'
                    }</td>`
                )
                .join('')}</tr>`
              })
        const columns = endpointMode
          ? ['方法', '接口路径', '关联功能']
          : [
              '模块',
              '功能',
              '关联接口数',
              '依赖功能',
              ...plans.map(p => escape(p.name) + (p.active ? '' : '（停用）'))
            ]
        list.querySelector('[data-catalog]').innerHTML = rows.length
          ? table(columns, rows.join(''))
          : '暂无匹配记录'
      }
      features.onclick = () => {
        endpointMode = false
        renderCatalog()
      }
      endpoints.onclick = () => {
        endpointMode = true
        renderCatalog()
      }
      search.oninput = () => {
        endpointSearch = search.value
        renderCatalog()
      }
      renderCatalog()
    } catch (err) {
      if (ticket === seq)
        list.innerHTML = `<p class="admin-error">${escape(
          err.message
        )}，请刷新重试。</p>`
    }
  }

  refresh.onclick = () => load()
  load()
}
