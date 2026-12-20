// A stand-in for the GitHub Codespaces private-port proxy, for the try-it e2e.
// Like the real one it authenticates the browser with its own cookie: a request without the
// cookie never reaches V.E.C.T.O.R. (top-level navigations are sent through a login redirect
// that sets it; fetches and WebSockets without it get 401). This is the case that broke the
// owner's real Codespace when the HUD sent API calls with credentials: "omit".
const http = require("http");
const net = require("net");

const COOKIE = "cs_tunnel_auth";

function hasCookie(req) {
  return (req.headers.cookie || "").split(/;\s*/).some((c) => c === `${COOKIE}=ok`);
}

function startProxy(target, port = 0) {
  const t = new URL(target);
  const stats = { forwarded: 0, rejected: 0, rejectedApi: 0 };
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://proxy");
    if (url.pathname === "/__cs_login") {
      res.writeHead(302, { "Set-Cookie": `${COOKIE}=ok; Path=/; HttpOnly; SameSite=Lax`, Location: url.searchParams.get("next") || "/" });
      return res.end();
    }
    if (!hasCookie(req)) {
      stats.rejected += 1;
      if (url.pathname.startsWith("/api/")) stats.rejectedApi += 1;
      if (req.headers["sec-fetch-mode"] === "navigate") {
        res.writeHead(302, { Location: `/__cs_login?next=${encodeURIComponent(req.url)}` });
      } else {
        res.writeHead(401, { "Content-Type": "text/plain" });
      }
      return res.end("codespaces proxy: not signed in");
    }
    stats.forwarded += 1;
    const headers = { ...req.headers }; // Host stays the browser's, as behind the real proxy
    delete headers.cookie; // the proxy consumes its cookie; V.E.C.T.O.R. never sees it
    const up = http.request({ host: t.hostname, port: t.port, method: req.method, path: req.url, headers }, (r) => {
      res.writeHead(r.statusCode, r.headers);
      r.pipe(res);
    });
    up.on("error", () => { res.writeHead(502); res.end(); });
    req.pipe(up);
  });
  server.on("upgrade", (req, socket, head) => {
    if (!hasCookie(req)) {
      stats.rejected += 1;
      socket.end("HTTP/1.1 401 Unauthorized\r\n\r\n");
      return;
    }
    stats.forwarded += 1;
    const up = net.connect(Number(t.port), t.hostname, () => {
      const lines = [`${req.method} ${req.url} HTTP/1.1`];
      for (let i = 0; i < req.rawHeaders.length; i += 2) {
        const k = req.rawHeaders[i];
        if (k.toLowerCase() === "cookie") continue;
        lines.push(`${k}: ${req.rawHeaders[i + 1]}`);
      }
      up.write(lines.join("\r\n") + "\r\n\r\n");
      if (head && head.length) up.write(head);
      up.pipe(socket);
      socket.pipe(up);
    });
    up.on("error", () => socket.destroy());
    socket.on("error", () => up.destroy());
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve({ server, stats, url: `http://127.0.0.1:${server.address().port}` })));
}

module.exports = { startProxy };
