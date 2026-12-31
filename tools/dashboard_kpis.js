// Run the script of a dashboard page (output/dashboard.html) in Node (tools/dashboard_dom.js) and print, as JSON:
//   kpis           pulseKpis(q) of the page for every quarter q (the headline indicators, default filters)
//   self_check     the page's own self-check (pulseSelfCheck: last quarter vs the values computed in Python)
//   render_errors  errors the page logged while drawing (charts are stubs: none is expected)
//   views          {name: [pulseKpis(q) ...]} for every market view the page holds (private = pulse-data,
//                  public / all = pulse-data-<name>; not one with no total), each loaded with the page's own useData()
// Used by tools/check_dashboard.py:   node tools/dashboard_kpis.js <dashboard_template.html>
const { load } = require("./dashboard_dom.js");
const { ctx, blobs, errors } = load(process.argv[2]);

setTimeout(() => {
  const views = {};
  for (const [id, text] of Object.entries(blobs)) {
    const d = JSON.parse(text);
    if (d.disabled) continue;                               // no whole-market total: nothing to compute
    ctx.useData(d);
    views[id === "pulse-data" ? "private" : id.slice("pulse-data-".length)] = d.quarters.map((_, q) => ctx.pulseKpis(q));
  }
  process.stdout.write(JSON.stringify({ kpis: views.private, self_check: ctx.pulseSelfCheck || null, render_errors: errors, views }));
}, 0);
