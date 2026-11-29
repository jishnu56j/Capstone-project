const MAX_BODY_BYTES = 16384;

function respond(res, status, payload) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(payload));
}

function resolveBackendPath(pathname, method) {
  if (pathname === "/api/health" && method === "GET") return "/health";
  if (pathname === "/api/metrics" && method === "GET") return "/metrics";
  if (pathname === "/api/status" && method === "GET") return pathname;
  if (pathname === "/api/events" && ["GET", "POST"].includes(method)) return pathname;
  if (/^\/api\/events\/\d+\/resolve$/.test(pathname) && method === "POST") {
    return pathname;
  }
  if (/^\/api\/events\/\d+$/.test(pathname) && ["PATCH", "DELETE"].includes(method)) {
    return pathname;
  }
  return null;
}

async function readBody(req) {
  if (req.body !== undefined) {
    const body = Buffer.isBuffer(req.body)
      ? req.body
      : Buffer.from(typeof req.body === "string" ? req.body : JSON.stringify(req.body));
    if (body.length > MAX_BODY_BYTES) return null;
    return body;
  }

  const chunks = [];
  let length = 0;
  for await (const chunk of req) {
    const data = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    length += data.length;
    if (length > MAX_BODY_BYTES) return null;
    chunks.push(data);
  }
  return Buffer.concat(chunks);
}

module.exports = async function handler(req, res) {
  const method = req.method || "GET";
  const incomingUrl = new URL(req.url || "/", "http://vercel.local");
  const backendPath = resolveBackendPath(incomingUrl.pathname, method);
  if (!backendPath) {
    respond(res, 404, { error: "not found" });
    return;
  }

  const backendApiUrl = process.env.BACKEND_API_URL;
  const backendApiToken = process.env.BACKEND_API_TOKEN;
  if (!backendApiUrl || !backendApiToken) {
    respond(res, 503, { error: "backend proxy is not configured" });
    return;
  }

  let backendOrigin;
  try {
    backendOrigin = new URL(backendApiUrl);
  } catch {
    respond(res, 500, { error: "BACKEND_API_URL must be a valid HTTPS origin" });
    return;
  }
  const localHttp = backendOrigin.protocol === "http:"
    && ["localhost", "127.0.0.1"].includes(backendOrigin.hostname);
  if (
    (backendOrigin.protocol !== "https:" && !localHttp)
    || backendOrigin.username
    || backendOrigin.password
    || backendOrigin.pathname !== "/"
    || backendOrigin.search
    || backendOrigin.hash
  ) {
    respond(res, 500, { error: "BACKEND_API_URL must be an HTTPS origin" });
    return;
  }

  let body;
  if (["POST", "PATCH"].includes(method)) {
    try {
      body = await readBody(req);
    } catch {
      respond(res, 400, { error: "invalid request body" });
      return;
    }
    if (body === null) {
      respond(res, 413, { error: "request body too large" });
      return;
    }
  }

  const headers = { Authorization: `Bearer ${backendApiToken}` };
  if (req.headers["content-type"]) {
    headers["Content-Type"] = req.headers["content-type"];
  }

  try {
    const upstream = await fetch(
      new URL(`${backendPath}${incomingUrl.search}`, backendOrigin),
      { method, headers, body },
    );
    res.statusCode = upstream.status;
    res.setHeader("Content-Type", upstream.headers.get("content-type") || "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(Buffer.from(await upstream.arrayBuffer()));
  } catch (error) {
    console.error("Backend API proxy request failed:", error);
    respond(res, 502, { error: "backend service unavailable" });
  }
};
