// Open a page once per link and print, as JSON, what it did: [{hash, html, errors, linkmsg, datanote, loading}].
// Used by tests/test_page.py:   node tests/dashboard_probe.js <dashboard_template.html> <links as a JSON list>
const { load } = require("../tools/dashboard_dom.js");
const links = JSON.parse(process.argv[3]), pages = links.map(hash => load(process.argv[2], hash));

const shown = e => e.hidden === false;
setTimeout(() => process.stdout.write(JSON.stringify(pages.map(({ ctx, errors, html, find }) => ({
  hash: ctx.location.hash, html, errors, linkmsg: shown(find("#linkmsg")),
  datanote: shown(find("#datanote")) ? find("#datanote").textContent : "",
  nototal: shown(find("#nototal")) ? find("#nototal-why").textContent : "",
  loading: shown(find("#loading")) ? find("#loading").textContent : "",
})))), 0);
