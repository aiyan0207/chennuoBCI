const routes = [
  { name: "admin", pattern: /^#\/admin(?:\/(users|roles|permissions|plans|packages|orders|audit))?$/ },
  { name: "overview", pattern: /^#\/(?:home)?$/ },
  { name: "recordings", pattern: /^#\/recordings$/ },
  { name: "quality", pattern: /^#\/quality$/ },
  { name: "processing", pattern: /^#\/processing$/ },
  { name: "results", pattern: /^#\/results$/ },
  { name: "reports", pattern: /^#\/reports$/ },
  { name: "upload", pattern: /^#\/upload$/ },
  { name: "recording", pattern: /^#\/files\/(\d+)$/, fileParam: true },
  { name: "recordings", pattern: /^#\/projects\/(\d+)$/, projectParam: true },
  { name: "upload", pattern: /^#\/projects\/(\d+)\/upload$/, projectParam: true },
];

export function resolveRoute(hash = window.location.hash || "#/home") {
  for (const route of routes) {
    const match = hash.match(route.pattern);
    if (match && route.name === "admin") return { name: "admin", tab: match[1] || "users" };
    if (match) return { name: route.name, projectId: route.projectParam ? Number(match[1]) : null,
      fileId: route.fileParam ? Number(match[1]) : null };
  }
  return { name: "overview", projectId: null, invalid: true };
}

export function initRouter(onRoute) {
  const dispatch = () => {
    const route = resolveRoute();
    if (route.invalid) window.history.replaceState(null, "", `${location.pathname}${location.search}#/home`);
    onRoute(route);
  };
  window.addEventListener("hashchange", dispatch);
  return dispatch;
}

export function navigateTo(path) {
  const hash = path.startsWith("#/") ? path : `#/${path.replace(/^\//, "")}`;
  if (window.location.hash === hash) window.dispatchEvent(new HashChangeEvent("hashchange"));
  else window.location.hash = hash;
}
