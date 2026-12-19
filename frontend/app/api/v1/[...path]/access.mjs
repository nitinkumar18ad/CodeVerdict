import {
  createHash,
  createHmac,
  randomBytes,
  timingSafeEqual,
} from "node:crypto";

const digest = (value, format = "hex") =>
  createHash("sha256").update(value).digest(format);
const tag = (secret, value) =>
  createHmac("sha256", secret)
    .update("codeverdict/cookie/v1/" + value)
    .digest("hex");
const noStore = { "Cache-Control": "private, no-store" };

export function sealCookie(header, secret, now = Date.now()) {
  return header.replace(
    /^(codeverdict_(?:oauth|session))=([A-Za-z0-9_-]+);/,
    (_, key, value) => {
      const expires = now + (key === "codeverdict_oauth" ? 600 : 28800) * 1000;
      const data = key + "=" + value + "." + expires;
      return data + "." + tag(secret, data) + ";";
    },
  );
}
function verified(cookie, secret) {
  const [original, expires, signature, extra] = cookie.split(".");
  if (
    extra !== undefined ||
    !/^[a-f0-9]{64}$/.test(signature || "") ||
    !(Number(expires) > Date.now())
  )
    return "";
  const expected = tag(secret, original + "." + expires);
  return timingSafeEqual(Buffer.from(signature), Buffer.from(expected))
    ? original
    : "";
}

// Stay asleep during anonymous visits. Start the VM only for a matching callback
// or a session issued by this deployment. FastAPI still checks state, CSRF and ownership.
export function access(request, url, cookies, env) {
  const path = url.pathname;
  const secret = env.GITHUB_CLIENT_SECRET;
  const site = env.APP_ORIGIN;
  const configured = Boolean(
    env.GITHUB_CLIENT_ID &&
    secret &&
    /^https:\/\/[a-z0-9.-]+$/.test(site || ""),
  );
  const signed = configured
    ? cookies.map((c) => verified(c, secret)).filter(Boolean)
    : [];
  const session = signed.find((c) => c.startsWith("codeverdict_session="));
  const get = request.method === "GET";
  const error = (message, status) =>
    Response.json({ message }, { status, headers: noStore });
  if (
    get &&
    path === "/api/v1/auth/session" &&
    (!session || url.origin !== site)
  )
    return Response.json({ login: null, configured }, { headers: noStore });
  if (!configured) return error("GitHub sign-in is being configured.", 503);
  if (get && path === "/api/v1/auth/github") {
    if (url.origin !== site) return Response.redirect(site + path, 302);
    // Match codeverdict_api.auth.github's PKCE and state protocol.
    const verifier = randomBytes(48).toString("base64url");
    const params = new URLSearchParams({
      client_id: env.GITHUB_CLIENT_ID,
      redirect_uri: site + path + "/callback",
      state: digest("state/" + verifier),
      code_challenge: digest(verifier, "base64url"),
      code_challenge_method: "S256",
      scope: "read:user",
    });
    return new Response(null, {
      status: 302,
      headers: {
        ...noStore,
        location: "https://github.com/login/oauth/authorize?" + params,
        "set-cookie": sealCookie(
          "codeverdict_oauth=" +
            verifier +
            "; HttpOnly; Max-Age=600; Path=/api/v1/auth; SameSite=Lax; Secure",
          secret,
        ),
      },
    });
  }
  if (url.origin !== site) return error("Use the production site.", 403);
  if (get && path === "/api/v1/auth/github/callback") {
    const oauth = signed.find((c) => c.startsWith("codeverdict_oauth="));
    if (
      !oauth ||
      !url.searchParams.get("code") ||
      url.searchParams.get("state") !== digest("state/" + oauth.split("=")[1])
    )
      return Response.redirect(site + "/?signin=retry", 303);
  } else if (!session) return error("Sign in to continue.", 401);
  return signed;
}
