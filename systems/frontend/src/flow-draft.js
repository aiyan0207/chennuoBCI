// Serialize writes per recording. A late response can only advance its own revision.
const queues = new Map()
let current

export function flushDraft () {
  return current?.flush()
}

window.addEventListener('beforeunload', event => {
  if (![...queues.values()].some(q => q.dirty)) return
  event.preventDefault()
  event.returnValue = true
})

export async function waitForDraft (url) {
  const previous = queues.get(url)
  if (!previous) return
  await previous.flush()
  if (previous.dirty) return previous
}

export function draftWriter (url, api, revision, notify) {
  let timer, pending, running
  const writer = {
    dirty: false,
    change (config, event_version_id) {
      pending = {config, event_version_id}
      writer.dirty = true
      queues.set(url, writer)
      notify('等待自动保存…')
      clearTimeout(timer)
      timer = setTimeout(writer.flush, 450)
    },
    flush () {
      clearTimeout(timer)
      if (running) return running
      if (!pending) return
      running = (async () => {
        while (pending) {
          const snapshot = pending
          notify('正在保存草稿…')
          try {
            const saved = await api(url + '/draft', {
              method: 'PUT', body: JSON.stringify({...snapshot, revision})
            })
            revision = saved.revision
            if (snapshot !== pending) continue
            pending = null
            writer.dirty = false
            queues.delete(url)
            notify('已自动保存 · 草稿 ' + revision, null, saved)
          } catch (error) {
            notify('草稿未保存 · ' + error.message, error)
            return
          }
        }
      })().finally(() => { running = null })
      return running
    },
    discard () { clearTimeout(timer); queues.delete(url) },
    get pending () { return pending }
  }
  current = writer
  return writer
}
