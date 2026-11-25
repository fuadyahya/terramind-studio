#!/usr/bin/env node
/* Execute the real screening-room page JavaScript against recorded API
 * payloads, so the review/approval UI is covered by tests instead of only by
 * a human browser.
 *
 *   node tests/ui/render_harness.cjs <spec.json> <out.json>
 *
 * spec.json:
 *   html    path to production/water/index.html
 *   setup   {elementId: {value|checked|hidden|disabled}} applied before calls
 *   routes  {urlFragment: payload} served by the stubbed fetch()
 *   calls   [{fn, args}] or [{fn, argFrom: urlFragment}] — argFrom passes the
 *           route payload as the single argument (e.g. renderStages(job))
 *
 * out.json: {errors, unstubbed, alerts, elements: {id: {innerHTML,
 *            textContent, hidden, disabled}}, calls_run}
 *
 * No page behaviour is reimplemented here: the harness only provides the
 * minimum DOM/fetch surface a browser would give the page.
 */
const fs = require('fs');

const [, , specPath, outPath] = process.argv;
if (!specPath || !outPath) {
  console.error('usage: render_harness.cjs <spec.json> <out.json>');
  process.exit(2);
}
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
const html = fs.readFileSync(spec.html, 'utf8');
const scriptMatch = /<script>([\s\S]*?)<\/script>/.exec(html);
if (!scriptMatch) {
  console.error('no <script> block found in ' + spec.html);
  process.exit(2);
}
const script = scriptMatch[1];

const errors = [];
const unstubbed = [];
const alerts = [];
const elements = {};

function makeEl(id) {
  const el = {
    id,
    innerHTML: '',
    textContent: '',
    value: '',
    checked: false,
    hidden: false,
    disabled: false,
    src: '',
    style: {},
    dataset: {},
    classList: {add() {}, remove() {}, contains: () => false},
    headers: {get: () => null},
    onclick: null,
    onchange: null,
    oninput: null,
    querySelectorAll: () => [],
    querySelector: () => null,
    appendChild() {},
    addEventListener() {},
  };
  elements[id] = el;
  return el;
}

const el = id => elements[id] || makeEl(id);

// Elements the page addresses as bare globals (browsers expose id'd elements
// on window); the Water v1.0.0 fixture card depends on these.
['s', 'b', 'fv', 'q', 'v'].forEach(id => { global[id] = el(id); });

global.document = {
  getElementById: el,
  querySelector: () => null,
  querySelectorAll: () => [],
  createElement: makeEl,
  body: el('body'),
};

const store = {};
global.localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: k => { delete store[k]; },
};

global.alert = msg => alerts.push(String(msg));
global.setInterval = () => 0;
global.setTimeout = () => 0;
global.clearInterval = () => {};
global.clearTimeout = () => {};
global.window = global;

const routes = spec.routes || {};
function findRoute(url) {
  const clean = String(url).replace(/^\//, '').split('?')[0];
  const keys = Object.keys(routes);
  // longest fragment wins so /api/episodes/JOB/review beats /api/episodes/JOB
  const match = keys
    .filter(k => clean.includes(k.replace(/^\//, '')))
    .sort((a, b) => b.length - a.length)[0];
  return match === undefined ? null : {key: match, payload: routes[match]};
}

global.fetch = async (url, opts) => {
  const hit = findRoute(url);
  if (!hit) {
    unstubbed.push(String(url));
    return {
      ok: false,
      status: 404,
      headers: {get: () => null},
      json: async () => ({error: 'unstubbed route ' + url}),
    };
  }
  // A route payload may carry {"__http_status": 404, "body": {...}} so the
  // page's error branches are exercised with the real status code.
  const body = (hit.payload && typeof hit.payload === 'object'
                && '__http_status' in hit.payload) ? hit.payload.body : hit.payload;
  const code = (hit.payload && typeof hit.payload === 'object'
                && '__http_status' in hit.payload) ? hit.payload.__http_status : 200;
  return {
    ok: code < 400,
    status: code,
    headers: {get: name => (String(name).toLowerCase() === 'content-type'
      ? 'application/json' : null)},
    json: async () => body,
  };
};

process.on('unhandledRejection', reason => {
  errors.push('unhandledRejection: ' + (reason && reason.stack || reason));
});
process.on('uncaughtException', reason => {
  errors.push('uncaughtException: ' + (reason && reason.stack || reason));
});

for (const [id, props] of Object.entries(spec.setup || {})) {
  Object.assign(el(id), props);
}

try {
  // Sloppy-mode direct eval: the page's function declarations land in this
  // module scope so the harness can call the real functions.
  eval(script);
} catch (err) {
  errors.push('bootstrap: ' + (err && err.stack || err));
}

function snapshot() {
  const out = {};
  for (const [id, element] of Object.entries(elements)) {
    out[id] = {
      innerHTML: element.innerHTML,
      textContent: element.textContent,
      hidden: !!element.hidden,
      disabled: !!element.disabled,
      src: element.src || '',
    };
  }
  return out;
}

(async () => {
  let callsRun = 0;
  for (const call of spec.calls || []) {
    let fn = null;
    try {
      fn = eval(`typeof ${call.fn} === 'function' ? ${call.fn} : null`);
    } catch (err) {
      errors.push(`resolve ${call.fn}: ` + (err && err.stack || err));
      continue;
    }
    if (!fn) { errors.push('missing function: ' + call.fn); continue; }
    let args = call.args || [];
    if (call.argFrom) {
      const hit = findRoute(call.argFrom);
      args = [hit ? hit.payload : undefined];
    }
    try {
      await fn(...args);
      callsRun += 1;
    } catch (err) {
      errors.push(call.fn + ': ' + (err && err.stack || err));
    }
  }
  fs.writeFileSync(outPath, JSON.stringify({
    errors, unstubbed, alerts, calls_run: callsRun,
    elements: snapshot(),
  }, null, 1));
})();
