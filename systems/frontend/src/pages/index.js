import overview from "./overview.html?raw";
import recordings from "./recordings.html?raw";
import upload from "./upload.html?raw";
import quality from "./quality.html?raw";
import paradigms from "./paradigms.html?raw";
import processing from "./processing.html?raw";
import results from "./results.html?raw";
import reports from "./reports.html?raw";
import recording from "./recording.html?raw";

const pageTemplates = [overview, recordings, upload, paradigms, quality, processing, results, reports, recording];

export function mountPages() {
  const host = document.getElementById("routePages");
  if (!host) throw new Error("缺少页面挂载节点 #routePages");
  host.innerHTML = pageTemplates.join("\n");
}
