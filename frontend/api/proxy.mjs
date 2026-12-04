const HOP_BY_HOP_HEADERS = [
  "connection",
  "content-encoding",
  "content-length",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
];

function errorResponse(status, detail) {
  return Response.json({ detail }, { status });
}

export default {
  async fetch(request) {
    const requestUrl = new URL(request.url);
    const forwardParams = new URLSearchParams(requestUrl.searchParams);

    let backendPath = requestUrl.pathname;
    if (forwardParams.has("__proxy_path")) {
      const rawSubpath = forwardParams.get("__proxy_path") || "";
      forwardParams.delete("__proxy_path");
      backendPath = `/api/${rawSubpath.replace(/^\/+/, "")}`;
    } else if (backendPath === "/api/proxy") {
      return errorResponse(404, "Not found.");
    }

    if (!backendPath.startsWith("/api/")) {
      return errorResponse(404, "Not found.");
    }

    const configuredBackendUrl = process.env.BACKEND_API_URL;
    if (!configuredBackendUrl) {
      return errorResponse(500, "BACKEND_API_URL is not configured.");
    }

    let backendUrl;
    try {
      backendUrl = new URL(configuredBackendUrl);
    } catch {
      return errorResponse(500, "BACKEND_API_URL must be a valid HTTPS origin.");
    }
    if (
      backendUrl.protocol !== "https:" ||
      backendUrl.username ||
      backendUrl.password ||
      !["", "/"].includes(backendUrl.pathname) ||
      backendUrl.search ||
      backendUrl.hash
    ) {
      return errorResponse(500, "BACKEND_API_URL must be a valid HTTPS origin.");
    }

    const method = request.method.toUpperCase();
    if (!["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"].includes(method)) {
      return errorResponse(405, "Method not allowed.");
    }

    const queryString = forwardParams.toString();
    const backendRequestUrl = new URL(
      queryString ? `${backendPath}?${queryString}` : backendPath,
      backendUrl,
    );
    const headers = new Headers(request.headers);
    for (const header of HOP_BY_HOP_HEADERS) {
      headers.delete(header);
    }
    headers.delete("host");
    headers.set("x-forwarded-host", requestUrl.host);
    headers.set("x-forwarded-proto", requestUrl.protocol.slice(0, -1));

    const requestOptions = {
      method,
      headers,
      redirect: "manual",
    };
    if (method !== "GET" && method !== "HEAD") {
      requestOptions.body = request.body;
      requestOptions.duplex = "half";
    }

    try {
      const backendResponse = await fetch(backendRequestUrl, requestOptions);
      const setCookies = typeof backendResponse.headers.getSetCookie === "function"
        ? backendResponse.headers.getSetCookie()
        : [];
      const responseHeaders = new Headers(backendResponse.headers);
      for (const header of HOP_BY_HOP_HEADERS) {
        responseHeaders.delete(header);
      }
      if (setCookies.length > 0) {
        responseHeaders.delete("set-cookie");
        for (const cookie of setCookies) {
          responseHeaders.append("set-cookie", cookie);
        }
      }

      return new Response(backendResponse.body, {
        status: backendResponse.status,
        statusText: backendResponse.statusText,
        headers: responseHeaders,
      });
    } catch (error) {
      console.error("Backend API proxy request failed.", error);
      return errorResponse(502, "Backend API is unavailable.");
    }
  },
};
