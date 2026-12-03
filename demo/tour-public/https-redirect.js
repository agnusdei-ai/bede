// Moves a visitor who opened the demo over plain http:// to the same page
// over https://. The demo API accepts requests only from the https site, so
// on http:// the sign-in failed with "Could not reach server" (an iPad
// typing agnusdei.ai, 2026-12-03). The site's HSTS header only helps after
// a first https visit, and the security policy allows no inline script, so
// this is a file of its own, loaded before anything else on the page.
// Only the public hosts move: local development, test runs and a
// family's own copy are left exactly as they are.
(function () {
  var hosts = ['agnusdei.ai', 'www.agnusdei.ai', 'agnusdei.io', 'www.agnusdei.io', 'bede.ai', 'www.bede.ai'];
  var loc = window.location;
  if (loc.protocol === 'http:' && hosts.indexOf(loc.hostname) !== -1) {
    loc.replace('https://' + loc.host + loc.pathname + loc.search + loc.hash);
  }
})();
