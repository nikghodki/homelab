// ops.nghodki.ai corner mascot: wobnimo's "pip" — the songbird (real-time 3D, SDF ray-marched
// in the browser, ~25 KB engine, zero dependencies). Loaded by Homepage from the config dir
// (custom.js is supported since Homepage v0.6.30; this stack runs v2.8.0).
//
// External dependency: cdn.jsdelivr.net, pinned to wobnimo@0.2. If the CDN is unreachable the
// dashboard is unaffected (the import fails quietly — console warning only). The mascot is
// pointer-events:none, so it never intercepts a click; it honours prefers-reduced-motion and
// sleeps when the tab is hidden (both built into the engine).
//
// Character source: https://github.com/Pouryaak/wobnimo (MIT). Cast + states: see llms.txt at
// https://pouryaak.github.io/wobnimo/llms.txt — swap MASCOT/STATE below to change the bird.
(function () {
  var CDN = "https://cdn.jsdelivr.net/npm/wobnimo@0.2/dist/wobnimo.js";
  var MASCOT = "pip";
  var STATE = "idle";
  var SIZE = 150; // px, bottom-right corner

  function mount() {
    var holder = document.createElement("div");
    holder.id = "wobnimo-mascot";
    holder.title = "pip — the homelab songbird (wobnimo)";
    holder.style.cssText =
      "position:fixed;right:16px;bottom:8px;width:" + SIZE + "px;height:" + SIZE + "px;" +
      "z-index:2147483000;pointer-events:none;opacity:0.96;";
    var el = document.createElement("wobnimo-mascot");
    el.setAttribute("character", MASCOT);
    el.setAttribute("state", STATE);
    el.style.cssText = "width:100%;height:100%;display:block;";
    holder.appendChild(el);
    document.body.appendChild(holder);
  }

  function whenReady(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  import(CDN).then(function () {
    whenReady(mount);
  }).catch(function (err) {
    console.warn("[wobnimo] mascot unavailable (CDN unreachable?):", err);
  });
})();
