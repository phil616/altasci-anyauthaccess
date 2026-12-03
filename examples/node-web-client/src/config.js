import { readFileSync } from "node:fs";
import { resolve } from "node:path";

export const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export class ConfigurationError extends Error {}

export function requireValue(condition, message) {
  if (!condition) throw new ConfigurationError(message);
}

export function origin(value, name) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new ConfigurationError(`${name} 缺少或无效`);
  }
  requireValue(
    ["http:", "https:"].includes(url.protocol) &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      url.pathname === "/",
    `${name} 必须是无路径的 HTTP(S) origin`,
  );
  return url.origin;
}

function validateManifest(manifest) {
  requireValue(
    typeof manifest?.issuer === "string" &&
      manifest.issuer.length > 0 &&
      Array.isArray(manifest.keys) &&
      manifest.keys.length >= 1 &&
      manifest.keys.length <= 16,
    "可信公钥清单缺少 issuer 或 keys",
  );
}

export function loadConfig(env = process.env) {
  const credentials = env.ANYAUTH_CLIENT_FILE
    ? JSON.parse(readFileSync(env.ANYAUTH_CLIENT_FILE, "utf8"))
    : {};
  const manifest = env.ANYAUTH_TRUSTED_KEYS_FILE
    ? JSON.parse(readFileSync(env.ANYAUTH_TRUSTED_KEYS_FILE, "utf8"))
    : null;
  const authOrigin = origin(
    env.ANYAUTH_URL || manifest?.public_url,
    "ANYAUTH_URL",
  );
  const allowInsecure = env.ANYAUTH_ALLOW_INSECURE === "true";
  requireValue(
    authOrigin.startsWith("https:") ||
      (allowInsecure &&
        ["localhost", "127.0.0.1", "[::1]"].includes(
          new URL(authOrigin).hostname,
        )),
    "AnyAuth 必须使用 HTTPS；临时本机联调可显式允许回环 HTTP",
  );
  const clientId =
    env.ANYAUTH_CLIENT_ID || credentials.client_id || credentials.id;
  const token = env.ANYAUTH_CLIENT_TOKEN || credentials.client_token;
  requireValue(
    UUID.test(clientId || "") && /^[A-Za-z0-9_-]{43}$/.test(token || ""),
    "请设置有效的 ANYAUTH_CLIENT_ID 和 ANYAUTH_CLIENT_TOKEN",
  );
  const subjectId = env.ANYAUTH_SUBJECT_ID || null;
  requireValue(
    !subjectId || UUID.test(subjectId),
    "ANYAUTH_SUBJECT_ID 必须是用户 UUID",
  );
  if (manifest) {
    validateManifest(manifest);
    requireValue(
      origin(manifest.public_url, "公钥清单 public_url") === authOrigin,
      "AnyAuth 地址与可信公钥清单 public_url 不匹配",
    );
  }
  const publicOrigin = origin(
    env.PUBLIC_ORIGIN || `http://localhost:${env.PORT || 3000}`,
    "PUBLIC_ORIGIN",
  );
  const password = env.WEB_PASSWORD_FILE
    ? readFileSync(env.WEB_PASSWORD_FILE, "utf8").replace(/[\r\n]+$/, "")
    : env.WEB_PASSWORD || null;
  requireValue(
    !password || (password.length >= 15 && password.length <= 128),
    "可选的 WEB_PASSWORD 需要 15–128 字符",
  );
  const port = Number(env.PORT || new URL(publicOrigin).port || 3000);
  requireValue(
    Number.isInteger(port) && port > 0 && port <= 65535,
    "PORT 无效",
  );
  return {
    authOrigin,
    publicOrigin,
    clientId,
    token,
    subjectId,
    manifest,
    password,
    port,
    allowInsecure,
    host: env.HOST || "127.0.0.1",
    databaseFile: resolve(env.DATA_DIR || "var", "business.sqlite3"),
    secureCookie: publicOrigin.startsWith("https:"),
  };
}

export async function resolveConfig(config) {
  // Retain explicit pin/subject files as an optional mode for older servers.
  if (config.manifest && config.subjectId) {
    return {
      ...config,
      subjects: [
        { id: config.subjectId, username: config.subjectId, display_name: "" },
      ],
      action: "notes.delete",
      minimumLevel: "confirm",
      authenticationLevels: ["confirm"],
    };
  }
  let metadata;
  try {
    const response = await fetch(config.authOrigin + "/api/v1/client", {
      headers: {
        Authorization: `Bearer ${config.token}`,
        Accept: "application/json",
      },
      redirect: "error",
      signal: AbortSignal.timeout(10000),
    });
    requireValue(
      response.ok,
      response.status === 404
        ? "服务端缺少自动配置接口，请更新 AnyAuth 服务端镜像"
        : `应用认证失败（HTTP ${response.status}），请核对 ID 和 Token`,
    );
    const text = await response.text();
    requireValue(Buffer.byteLength(text) <= 262144, "服务端应用配置过大");
    metadata = JSON.parse(text);
  } catch (error) {
    if (error instanceof ConfigurationError) throw error;
    throw new ConfigurationError(
      "无法获取应用配置，请检查服务地址、网络和 HTTPS 证书",
    );
  }
  requireValue(
    metadata.client_id === config.clientId,
    "ID 与 Token 不属于同一个应用",
  );
  requireValue(
    Array.isArray(metadata.actions) &&
      metadata.actions.some((action) =>
        ["note.delete", "notes.delete"].includes(action),
      ),
    "请在 AnyAuth Web 的接入应用中允许 note.delete 操作",
  );
  const manifest = config.manifest || metadata.trusted_keys;
  validateManifest(manifest);
  requireValue(
    origin(manifest.public_url, "服务端 public_url") === config.authOrigin ||
      (config.allowInsecure && config.authOrigin.startsWith("http:")),
    "服务端 public_url 与连接地址不一致，请检查 AnyAuth 的 PUBLIC_URL",
  );
  requireValue(
    Array.isArray(metadata.subjects) &&
      metadata.subjects.length > 0 &&
      metadata.subjects.every(
        (subject) =>
          UUID.test(subject.id) && typeof subject.username === "string",
      ),
    "此应用尚未分配可用用户，请在 AnyAuth Web 配置授权用户",
  );
  const subjects = config.subjectId
    ? metadata.subjects.filter((subject) => subject.id === config.subjectId)
    : metadata.subjects;
  requireValue(subjects.length > 0, "指定用户不在应用授权范围内");
  return {
    ...config,
    manifest,
    action: metadata.actions.includes("note.delete")
      ? "note.delete"
      : "notes.delete",
    minimumLevel:
      metadata.action_requirements?.[
        metadata.actions.includes("note.delete")
          ? "note.delete"
          : "notes.delete"
      ] || "confirm",
    authenticationLevels: metadata.authentication_levels || ["confirm"],
    levelProtocol: Array.isArray(metadata.authentication_levels),
    subjects,
    subjectId:
      config.subjectId || (subjects.length === 1 ? subjects[0].id : null),
  };
}
