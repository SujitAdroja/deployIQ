// Minimal browser error reporter for DeployIQ.
// Sends the error message, stack, page path, release commit and the last few API calls
// (method, path, status, host). It never sends request or response bodies, query strings,
// cookies or form contents.
(function () {
  var cfg = window.SHOP_CONFIG || {};
  if (!cfg.deployiqUrl) return;
  var calls = [];
  var generated = /[?&]traffic=generated\b/.test(location.search);
  var origFetch = window.fetch.bind(window);

  function record(method, url, status) {
    if (!url || url.href.indexOf(cfg.deployiqUrl) === 0) return;
    calls.push({ method: method, path: url.pathname, status: status, host: url.host, at: new Date().toISOString() });
    if (calls.length > 5) calls.shift();
  }

  window.fetch = function (input, init) {
    var method = ((init && init.method) || 'GET').toUpperCase();
    var url = null;
    try { url = new URL(typeof input === 'string' ? input : input.url, location.href); } catch (e) { url = null; }
    return origFetch(input, init).then(
      function (res) { record(method, url, res.status); return res; },
      function (err) { record(method, url, 0); throw err; }
    );
  };

  function send(err, kind) {
    var body = {
      message: String((err && err.message) || err).slice(0, 500),
      stack: String((err && err.stack) || '').slice(0, 4000),
      page: location.pathname,
      release: cfg.release || null,
      service: cfg.service || null,
      kind: kind,
      traffic: generated ? 'generated' : 'real',
      recent_calls: calls.slice(),
      occurred_at: new Date().toISOString()
    };
    origFetch(cfg.deployiqUrl + '/api/intake/browser-errors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      keepalive: true
    }).catch(function () {});
  }

  window.addEventListener('error', function (e) { send(e.error || e.message, 'error'); });
  window.addEventListener('unhandledrejection', function (e) { send(e.reason, 'unhandledrejection'); });
})();
