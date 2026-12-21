export async function api(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  if (response.status === 401 && !["/api/login", "/api/register"].includes(url)) {
    window.dispatchEvent(new Event("session-expired"));
  }
  if (response.status === 403 && url !== "/api/me") {
    window.dispatchEvent(new Event("permissions-changed"));
  }
  let data = {};
  try { data = await response.json(); } catch { /* non-JSON error response */ }
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map(item => item.msg).join("，") : data.detail;
    throw new Error(data.error || detail || "请求失败");
  }
  return data;
}
