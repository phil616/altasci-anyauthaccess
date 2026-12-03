import { createHash, createPublicKey, randomBytes } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { decodeProtectedHeader, importSPKI, jwtVerify } from "jose";
import { UUID, requireValue } from "./config.js";

export const hash = (value) =>
  createHash("sha256").update(value).digest("base64url");
export const randomToken = () => randomBytes(32).toString("base64url");

export class ClientError extends Error {
  constructor(code, message, status = 400) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

export class AnyAuthClient {
  static async create(config) {
    const keys = new Map();
    for (const entry of config.manifest.keys) {
      const publicKey = createPublicKey(entry.public_key_pem);
      requireValue(
        publicKey.asymmetricKeyType === "ec" &&
          publicKey.asymmetricKeyDetails.namedCurve === "prime256v1",
        "只支持 P-256 公钥",
      );
      const kid = hash(publicKey.export({ format: "der", type: "spki" }));
      requireValue(
        kid === entry.kid && !keys.has(kid),
        "可信公钥指纹无效或重复",
      );
      keys.set(kid, await importSPKI(entry.public_key_pem, "ES256"));
    }
    return new AnyAuthClient(config, keys);
  }

  constructor(config, keys) {
    this.config = config;
    this.keys = keys;
  }

  async call(path, body) {
    let response;
    try {
      response = await fetch(this.config.authOrigin + path, {
        method: body === undefined ? "GET" : "POST",
        redirect: "manual",
        signal: AbortSignal.timeout(10000),
        headers: {
          Authorization: `Bearer ${this.config.token}`,
          Accept: "application/json",
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const chunks = [];
      let size = 0;
      for await (const chunk of response.body) {
        size += chunk.length;
        if (size > 524288) throw new Error("Response too large");
        chunks.push(chunk);
      }
      let data;
      try {
        data = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      } catch {
        throw new ClientError(
          "UPSTREAM_FORMAT",
          "AnyAuth 未返回 JSON，请检查地址和反代路径",
          502,
        );
      }
      if (!response.ok) {
        const code = /^[A-Z_]{1,64}$/.test(data?.error?.code)
          ? data.error.code
          : "UPSTREAM_FAILED";
        throw new ClientError(
          code,
          `AnyAuth HTTP ${response.status} / ${code}`,
          502,
        );
      }
      return data;
    } catch (error) {
      if (error instanceof ClientError) throw error;
      throw new ClientError(
        "AUTH_UNAVAILABLE",
        "无法访问 AnyAuth，请检查网络、证书和服务地址",
        502,
      );
    }
  }

  async verify(token, type, audience) {
    try {
      const header = decodeProtectedHeader(token);
      requireValue(
        header.alg === "ES256" &&
          this.keys.has(header.kid) &&
          !["jku", "jwk", "x5u", "crit"].some((key) => key in header),
        "不受信任的签名头",
      );
      const { payload } = await jwtVerify(token, this.keys.get(header.kid), {
        algorithms: ["ES256"],
        issuer: this.config.manifest.issuer,
        requiredClaims: ["iat", "exp", "typ"],
        ...(audience ? { audience } : {}),
      });
      requireValue(
        payload.typ === type &&
          Number.isInteger(payload.iat) &&
          Number.isInteger(payload.exp) &&
          payload.exp > payload.iat &&
          payload.iat <= Math.floor(Date.now() / 1000) + 5,
        "签名类型或时间无效",
      );
      if (audience) requireValue(payload.aud === audience, "授权受众不匹配");
      return payload;
    } catch {
      throw new ClientError(
        "INVALID_SIGNATURE",
        "AnyAuth 签名、可信公钥或有效期检查失败",
        403,
      );
    }
  }

  async validateSaved(saved) {
    const payload = await this.verify(saved.request_jws, "3a.request.v1");
    const { expires_in, ...original } = saved.original;
    const expected = {
      ...original,
      request_id: saved.request_id,
      client_id: this.config.clientId,
      binding_code: saved.binding_code,
    };
    for (const [key, value] of Object.entries(expected)) {
      requireValue(
        isDeepStrictEqual(payload[key], value),
        "请求签名与原始业务参数不一致",
      );
    }
    requireValue(
      UUID.test(saved.request_id) &&
        /^\d{6}$/.test(saved.binding_code) &&
        hash(saved.request_jws) === saved.request_hash &&
        payload.exp - payload.iat <= expires_in,
      "请求摘要或有效期无效",
    );
    return payload;
  }

  async requestDeletion(
    note,
    operationId,
    subjectId = this.config.subjectId,
    level = this.config.minimumLevel || "confirm",
  ) {
    const original = {
      subject_id: subjectId,
      action: this.config.action || "notes.delete",
      required_method: {
        confirm: "approval",
        password: "password",
        bio: "biometric",
      }[level],
      ...(this.config.levelProtocol || level !== "confirm"
        ? { required_level: level }
        : {}),
      required_assurance: "device_key",
      title: `删除笔记：${note.title}`,
      description:
        "删除 Node.js 测试客户端中真实保存的这条笔记，请核对标题和版本。",
      context: {
        note_id: note.id,
        title: note.title,
        revision: note.revision,
        body_sha256: hash(note.body),
        operation_id: operationId,
      },
      client_nonce: randomToken(),
      expires_in: 120,
    };
    const response = await this.call("/api/v1/requests", original);
    const saved = { ...response, original };
    await this.validateSaved(saved);
    return saved;
  }

  async status(saved) {
    const status = await this.call(`/api/v1/requests/${saved.request_id}`);
    requireValue(
      status.request_id === saved.request_id &&
        status.request_hash === saved.request_hash &&
        [
          "pending",
          "approved",
          "denied",
          "cancelled",
          "expired",
          "consumed",
        ].includes(status.status),
      "AnyAuth 返回了不匹配的请求状态",
    );
    return status.status;
  }

  async consume(saved) {
    return this.call(`/api/v1/requests/${saved.request_id}/consume`, {
      request_hash: saved.request_hash,
      client_nonce: saved.original.client_nonce,
    });
  }

  async verifyGrant(token, saved) {
    const request = await this.validateSaved(saved);
    const payload = await this.verify(
      token,
      "3a.grant.v1",
      this.config.clientId,
    );
    const original = saved.original;
    const expected = {
      sub: original.subject_id,
      request_id: saved.request_id,
      request_hash: saved.request_hash,
      client_nonce: original.client_nonce,
      action: original.action,
      method: original.required_method,
      assurance: original.required_assurance,
    };
    for (const [key, value] of Object.entries(expected)) {
      requireValue(payload[key] === value, "授权与原始业务请求不匹配");
    }
    requireValue(
      (payload.auth_level || "confirm") ===
        (original.required_level || "confirm"),
      "授权认证等级不匹配",
    );
    requireValue(
      UUID.test(payload.jti) &&
        UUID.test(payload.device_id) &&
        payload.exp <= request.exp &&
        payload.exp - payload.iat <= 60 &&
        payload.iat >= request.iat,
      "授权期限或唯一标识无效",
    );
    return payload;
  }
}
