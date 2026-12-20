export async function api(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  let data = {};
  try { data = await response.json(); } catch { /* non-JSON error response */ }
  if (!response.ok) throw new Error(data.error || data.detail || "请求失败");
  return data;
}
