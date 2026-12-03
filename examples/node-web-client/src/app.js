import { randomBytes, scrypt, scryptSync, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import express from "express";
import { AnyAuthClient, ClientError, hash, randomToken } from "./anyauth.js";
import { Store, publicOperation } from "./store.js";
import { UUID, requireValue } from "./config.js";

const derive = promisify(scrypt);
const same = (a, b) =>
  typeof a === "string" &&
  typeof b === "string" &&
  Buffer.byteLength(a) === Buffer.byteLength(b) &&
  timingSafeEqual(Buffer.from(a), Buffer.from(b));

export async function createApp(config) {
  const client = await AnyAuthClient.create(config);
  const store = new Store(config.databaseFile);
  const identity = hash(
    JSON.stringify([
      config.authOrigin,
      config.clientId,
      config.manifest.issuer,
    ]),
  );
  const oldIdentities = config.subjects.map((subject) =>
    hash(
      JSON.stringify([
        config.authOrigin,
        config.clientId,
        subject.id,
        config.manifest.issuer,
      ]),
    ),
  );
  requireValue(
    !store.setting("identity") ||
      store.setting("identity") === identity ||
      oldIdentities.includes(store.setting("identity")),
    "此数据目录已绑定其他实例或应用；请使用独立 DATA_DIR",
  );
  store.setting("identity", identity);
  const salt =
    store.setting("password_salt") || randomBytes(16).toString("hex");
  store.setting("password_salt", salt);
  const passwordHash = config.password
    ? scryptSync(config.password, salt, 32).toString("hex")
    : null;
  const passwordMode = passwordHash || "no-password";
  if (store.setting("password_hash") !== passwordMode) {
    store.db.prepare("DELETE FROM sessions").run();
    store.setting("password_hash", passwordMode);
  }
  const app = express();
  app.disable("x-powered-by");
  let loginInFlight = 0;
  const refreshes = new Map();
  const cookieName = config.secureCookie
    ? "__Host-anyauth_example"
    : "anyauth_example";
  const cookieOptions = {
    httpOnly: true,
    secure: config.secureCookie,
    sameSite: "strict",
    path: "/",
  };

  app.use((req, res, next) => {
    res.locals.cspNonce = randomBytes(24).toString("base64");
    res.set({
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Referrer-Policy": "no-referrer",
      "Content-Security-Policy": `default-src 'self'; script-src 'self'; style-src 'self' 'nonce-${res.locals.cspNonce}'; style-src-attr 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`,
    });
    if (req.get("host") !== new URL(config.publicOrigin).host) {
      return next(
        new ClientError(
          "INVALID_HOST",
          "请使用 PUBLIC_ORIGIN 指定的访问地址",
          400,
        ),
      );
    }
    const cookies = Object.fromEntries(
      (req.headers.cookie || "").split(";").map((part) => {
        const at = part.indexOf("=");
        return [part.slice(0, at).trim(), part.slice(at + 1).trim()];
      }),
    );
    const token = cookies[cookieName];
    req.session = /^[A-Za-z0-9_-]{43}$/.test(token || "")
      ? store.session(hash(token))
      : null;
    if (
      !["GET", "HEAD"].includes(req.method) &&
      (req.get("origin") !== config.publicOrigin ||
        req.get("x-example-request") !== "browser")
    ) {
      return next(
        new ClientError("CSRF_REJECTED", "请从测试客户端页面提交操作", 403),
      );
    }
    next();
  });
  app.use(express.json({ limit: "32kb", strict: true }));
  app.get("/healthz", (_req, res) => res.json({ status: "ok" }));
  app.get("/", (_req, res) =>
    res
      .type("html")
      .send(
        readFileSync(
          new URL("../public/index.html", import.meta.url),
          "utf8",
        ).replaceAll("__CSP_NONCE__", res.locals.cspNonce),
      ),
  );
  app.use(
    "/assets",
    express.static(fileURLToPath(new URL("../public", import.meta.url)), {
      dotfiles: "deny",
      index: false,
      redirect: false,
    }),
  );
  function issueSession(req, res) {
    if (req.session)
      store.db
        .prepare("DELETE FROM sessions WHERE token_hash=?")
        .run(req.session.token_hash);
    const token = randomToken();
    const csrf = randomToken();
    store.createSession(hash(token), csrf);
    req.session = store.session(hash(token));
    res.cookie(cookieName, token, { ...cookieOptions, maxAge: 28800000 });
    return req.session;
  }
  app.get("/api/session", (req, res) => {
    if (!config.password && !req.session) issueSession(req, res);
    res.json({
      authenticated: Boolean(req.session),
      csrf: req.session?.csrf,
      password_required: Boolean(config.password),
    });
  });
  app.post("/api/login", async (req, res) => {
    if (!passwordHash)
      throw new ClientError("LOGIN_NOT_REQUIRED", "此客户端无需额外登录", 400);
    if (
      !store.allowLogin(req.socket.remoteAddress || "unknown") ||
      loginInFlight >= 2
    ) {
      res.set("Retry-After", "60");
      throw new ClientError(
        "RATE_LIMITED",
        "登录尝试过于频繁，请稍后再试",
        429,
      );
    }
    const password = req.body?.password;
    if (typeof password !== "string" || password.length > 128) {
      throw new ClientError("LOGIN_FAILED", "访问密码错误", 401);
    }
    loginInFlight++;
    let derived;
    try {
      derived = (await derive(password, salt, 32)).toString("hex");
    } finally {
      loginInFlight--;
    }
    if (!same(derived, passwordHash))
      throw new ClientError("LOGIN_FAILED", "访问密码错误", 401);
    const session = issueSession(req, res);
    res.json({ csrf: session.csrf });
  });

  app.use("/api", (req, _res, next) => {
    if (!req.session)
      return next(
        new ClientError(
          "LOGIN_REQUIRED",
          config.password ? "请先输入客户端访问密码" : "会话已过期，请刷新页面",
          401,
        ),
      );
    if (
      req.method !== "GET" &&
      !same(req.get("x-csrf-token"), req.session.csrf)
    ) {
      return next(
        new ClientError("CSRF_REJECTED", "会话已更新，请刷新页面", 403),
      );
    }
    next();
  });
  app.post("/api/logout", (req, res) => {
    store.db
      .prepare("DELETE FROM sessions WHERE token_hash=?")
      .run(req.session.token_hash);
    res.clearCookie(cookieName, cookieOptions).json({ ok: true });
  });
  app.get("/api/config", (_req, res) =>
    res.json({
      auth_url: config.authOrigin,
      subject_id: config.subjectId,
      subjects: config.subjects,
      action: config.action || "notes.delete",
      minimum_level: config.minimumLevel || "confirm",
      authentication_levels: config.authenticationLevels || ["confirm"],
    }),
  );
  app.get("/api/notes", (_req, res) => res.json({ items: store.notes() }));
  app.post("/api/notes", (req, res) => {
    const { title, body = "" } = req.body || {};
    if (
      typeof title !== "string" ||
      !title.trim() ||
      title.length > 100 ||
      typeof body !== "string" ||
      body.length > 4000
    ) {
      throw new ClientError(
        "INVALID_NOTE",
        "标题需为 1–100 字，内容不能超过 4000 字",
      );
    }
    res.status(201).json(store.addNote(title.trim(), body));
  });
  app.post("/api/notes/:id/delete-request", async (req, res) => {
    const note = UUID.test(req.params.id) && store.note(req.params.id);
    if (!note) throw new ClientError("NOT_FOUND", "笔记不存在", 404);
    const subjectId = req.body?.subject_id || config.subjectId;
    if (!config.subjects.some((subject) => subject.id === subjectId)) {
      throw new ClientError(
        "INVALID_SUBJECT",
        "请选择当前应用获准使用的用户",
        403,
      );
    }
    const level = req.body?.required_level || config.minimumLevel || "confirm";
    const ranks = { confirm: 0, password: 1, bio: 2 };
    if (
      !(config.authenticationLevels || ["confirm"]).includes(level) ||
      ranks[level] < ranks[config.minimumLevel || "confirm"]
    ) {
      throw new ClientError(
        "AUTH_LEVEL_TOO_LOW",
        "所选认证等级低于应用要求或服务不支持",
        403,
      );
    }
    const id = store.beginOperation(req.session.token_hash, note);
    try {
      const saved = await client.requestDeletion(note, id, subjectId, level);
      store.saveRequest(id, saved);
      res
        .status(201)
        .json(publicOperation(store.operation(id, req.session.token_hash)));
    } catch (error) {
      store.mark(
        id,
        "failed",
        null,
        "创建审批请求失败，请检查 AnyAuth 用户、设备与应用配置",
      );
      throw error;
    }
  });
  app.get("/api/operations", (req, res) =>
    res.json({
      items: store.operations(req.session.token_hash).map(publicOperation),
    }),
  );

  async function refresh(row) {
    if (row.phase !== "waiting" || Date.now() - row.checked_at < 5000) return;
    if (refreshes.has(row.id)) return refreshes.get(row.id);
    const task = (async () => {
      const status = await client.status(JSON.parse(row.saved));
      // Do not overwrite a concurrently claimed execution or cancellation.
      const latest = store.operation(row.id, row.owner);
      if (latest.phase !== "waiting") return;
      const phase = ["pending", "approved"].includes(status)
        ? "waiting"
        : status === "consumed"
          ? "uncertain"
          : status;
      store.mark(
        row.id,
        phase,
        status,
        status === "consumed" ? "授权已被消费，请核查业务记录" : null,
      );
    })();
    refreshes.set(row.id, task);
    try {
      await task;
    } finally {
      refreshes.delete(row.id);
    }
  }
  app.get("/api/operations/:id", async (req, res) => {
    const row = store.operation(req.params.id, req.session.token_hash);
    await refresh(row);
    res.json(publicOperation(store.operation(row.id, row.owner)));
  });
  app.post("/api/operations/:id/execute", async (req, res) => {
    const row = store.operation(req.params.id, req.session.token_hash);
    if (row.phase === "done") return res.json(publicOperation(row));
    if (!store.claim(row.id, "executing")) {
      throw new ClientError(
        "NOT_EXECUTABLE",
        "操作已处理、正在执行或需重新审批",
        409,
      );
    }
    let consumptionStarted = false;
    try {
      const saved = JSON.parse(row.saved);
      await client.validateSaved(saved);
      const status = await client.status(saved);
      if (status !== "approved") {
        store.mark(
          row.id,
          ["pending", "approved"].includes(status)
            ? "waiting"
            : status === "consumed"
              ? "uncertain"
              : status,
          status,
        );
        throw new ClientError(
          "NOT_APPROVED",
          "尚未批准或请求已结束，未执行删除",
          409,
        );
      }
      consumptionStarted = true;
      const consumed = await client.consume(saved);
      const grant = await client.verifyGrant(consumed.grant_jws, saved);
      store.applyDeletion(row, saved, grant);
      res.json(publicOperation(store.operation(row.id, row.owner)));
    } catch (error) {
      if (consumptionStarted) {
        store.mark(
          row.id,
          "uncertain",
          null,
          "授权消费或执行未确认，不会自动重试；请核查笔记与本地记录后重新审批",
        );
      } else if (store.operation(row.id, row.owner).phase === "executing") {
        store.mark(row.id, "waiting", row.remote_status);
      }
      throw error;
    }
  });
  app.post("/api/operations/:id/cancel", async (req, res) => {
    const row = store.operation(req.params.id, req.session.token_hash);
    if (!store.claim(row.id, "cancelling"))
      throw new ClientError("NOT_CANCELLABLE", "操作不能取消", 409);
    try {
      const saved = JSON.parse(row.saved);
      await client.call(`/api/v1/requests/${saved.request_id}/cancel`, {});
      store.mark(row.id, "cancelled", "cancelled");
      res.json(publicOperation(store.operation(row.id, row.owner)));
    } catch (error) {
      store.mark(row.id, "waiting", row.remote_status);
      throw error;
    }
  });
  app.use((_req, _res, next) =>
    next(new ClientError("NOT_FOUND", "页面或接口不存在", 404)),
  );
  app.use((error, _req, res, _next) => {
    const known = error instanceof ClientError;
    const badBody = ["entity.parse.failed", "entity.too.large"].includes(
      error.type,
    );
    const status = known ? error.status : badBody ? 400 : 500;
    const code = known
      ? error.code
      : badBody
        ? "INVALID_JSON"
        : "OPERATION_FAILED";
    const message = known
      ? error.message
      : badBody
        ? "JSON 请求无效或超过大小限制"
        : "操作未完成，请查看服务端状态";
    if (status === 500)
      console.error(JSON.stringify({ event: "operation.failed", code }));
    res.status(status).json({ error: { code, message } });
  });
  return { app, store };
}
