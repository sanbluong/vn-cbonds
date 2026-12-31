// Load a dashboard page in Node with a do-nothing DOM, for tools/dashboard_kpis.js and tests/dashboard_probe.js.
//   load(path, hash) -> {ctx, blobs, errors, html, find}
//     ctx     the page's global object: its functions can be called (ctx.useData, ctx.openLink ...)
//     blobs   {id: text} of the data blocks
//     errors  what the page wrote to console.error
//     html    every text the page put into innerHTML, in order
//     find    find("#id") -> the stand-in of that element, with the properties the page set on it
const fs = require("fs"), vm = require("vm");

const BLOCK = /<script type="application\/json" id="(pulse-data(?:-\w+)?)">([\s\S]*?)<\/script>/g;

exports.load = function load(path, hash = "") {
  const page = fs.readFileSync(path, "utf8");
  const blobs = Object.fromEntries([...page.matchAll(BLOCK)].map(m => [m[1], m[2]]));
  const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
  const main = scripts[scripts.length - 1];               // the page script (the one before it is Chart.js)
  const html = [], errors = [], elements = {};

  // a value that accepts any property, call or assignment
  const stub = () => new Proxy(function () {}, {
    get: (t, k) => k === Symbol.toPrimitive ? () => "" : k === "then" ? undefined : (k in t ? t[k] : (t[k] = stub())),
    set: (t, k, v) => { if (k === "innerHTML") html.push(String(v)); t[k] = v; return true; },
    apply: () => stub(), construct: () => stub(),
  });
  const find = selector => elements[selector] || (elements[selector] = stub());
  const doc = stub();
  doc.getElementById = id => id in blobs ? { textContent: blobs[id] } : id.startsWith("pulse-data") ? null : find("#" + id);
  doc.querySelector = find;
  doc.querySelectorAll = () => [];

  const location = { hash, pathname: "/", search: "" };
  const ctx = {
    document: doc, location, Promise, Math, JSON, Number, String, Array, Object, Set, Map, Float64Array, Symbol, URLSearchParams,
    history: { replaceState: (state, title, url) => { location.hash = url.startsWith("#") ? url : ""; } },
    console: { ...console, error: e => errors.push(String(e && e.stack || e)) },
    matchMedia: () => ({ matches: false, addEventListener() {} }), getComputedStyle: () => ({ color: "" }),
    MutationObserver: class { observe() {} }, Chart: stub(), addEventListener() {},
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(main, ctx);
  return { ctx, blobs, errors, html, find };
};
