// ops.nghodki.ai corner mascot: wobnimo's "pip" — the songbird (real-time 3D, SDF ray-marched
// in the browser, ~25 KB engine, zero dependencies). Loaded by Homepage from the config dir
// (custom.js is supported since Homepage v0.6.30; this stack runs v2.8.0, which injects
// /api/config/custom.js client-side).
//
// Behaviour: pip perches bottom-right and hops between four perches every 20-40 s with a
// parabolic arc, flipping to face its direction of travel. The engine's own procedural life
// (blink, breath, head snap, seeded randomness) runs inside the element the whole time.
//
// External dependency: cdn.jsdelivr.net, pinned to wobnimo@0.2. If the CDN is unreachable the
// dashboard is unaffected (the import fails quietly — console warning only). The holder is
// pointer-events:none, so it never intercepts a click; prefers-reduced-motion parks pip at
// home and the engine sleeps with the tab.
//
// Character source: https://github.com/Pouryaak/wobnimo (MIT). Cast + states: see llms.txt at
// https://pouryaak.github.io/wobnimo/llms.txt — swap MASCOT/STATE below to change the bird.
// Tunables: SIZE, HOP_MIN_MS/HOP_MAX_MS, GLIDE_MS, perches().
(function () {
  var CDN = "https://cdn.jsdelivr.net/npm/wobnimo@0.2/dist/wobnimo.js";
  var MASCOT = "pip";
  var STATE = "idle";
  var SIZE = 150;            // px
  var HOP_MIN_MS = 20000;    // wait between hops
  var HOP_MAX_MS = 40000;
  var GLIDE_MS = 2200;       // one hop's air time

  function perches() {
    var w = window.innerWidth, h = window.innerHeight, m = 16, s = SIZE;
    return [
      { x: w - s - m, y: h - s - 8 },             // home: bottom-right
      { x: m, y: h - s - 8 },                     // bottom-left
      { x: w - s - m, y: Math.round(h * 0.38) },  // mid-right
      { x: m, y: Math.round(h * 0.30) }           // mid-left
    ];
  }

  function mount() {
    var holder = document.createElement("div");
    holder.id = "wobnimo-mascot";
    holder.title = "pip — the homelab songbird (wobnimo)";
    holder.style.cssText =
      "position:fixed;left:0;top:0;width:" + SIZE + "px;height:" + SIZE + "px;" +
      "z-index:2147483000;pointer-events:none;opacity:0.96;will-change:transform;";
    var el = document.createElement("wobnimo-mascot");
    el.setAttribute("character", MASCOT);
    el.setAttribute("state", STATE);
    el.style.cssText = "width:100%;height:100%;display:block;";
    holder.appendChild(el);
    document.body.appendChild(holder);

    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var home = perches()[0];
    var cur = { x: home.x, y: home.y };
    var gen = 0; // resize token: aborts an in-flight glide

    function apply(p, flip) {
      holder.style.transform =
        "translate(" + p.x + "px," + p.y + "px)" + (flip ? " scaleX(-1)" : "");
    }
    apply(cur, false);

    function glide(from, to) {
      var myGen = gen;
      var t0 = null;
      var flip = to.x < from.x;
      var lift = Math.min(90, Math.abs(to.x - from.x) * 0.18 + 30);
      function frame(ts) {
        if (myGen !== gen) return; // resized mid-flight; the listener re-anchors
        if (t0 === null) t0 = ts;
        var p = Math.min(1, (ts - t0) / GLIDE_MS);
        var e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2; // easeInOutQuad
        var x = from.x + (to.x - from.x) * e;
        var y = from.y + (to.y - from.y) * e - Math.sin(Math.PI * p) * lift;
        apply({ x: x, y: y }, flip);
        if (p < 1) requestAnimationFrame(frame);
        else cur = { x: to.x, y: to.y };
      }
      requestAnimationFrame(frame);
    }

    function schedule() {
      setTimeout(function hop() {
        if (document.hidden) { schedule(); return; } // rAF is paused anyway; try again later
        var list = perches();
        var from = cur;
        var to = list[Math.floor(Math.random() * list.length)];
        if (to.x === from.x && to.y === from.y) to = list[(list.indexOf(to) + 1) % list.length];
        glide(from, to);
        schedule();
      }, HOP_MIN_MS + Math.random() * (HOP_MAX_MS - HOP_MIN_MS));
    }

    var resizeTimer = null;
    window.addEventListener("resize", function () {
      gen++;                      // abort any glide
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        cur = perches()[0];       // re-anchor home
        apply(cur, false);
      }, 300);
    });

    if (!reduce) schedule();      // reduced motion: pip stays home, the engine freezes it too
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
