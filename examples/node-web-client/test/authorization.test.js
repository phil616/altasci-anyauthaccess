import assert from "node:assert/strict";
import test from "node:test";
import { randomUUID } from "node:crypto";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { exportSPKI, generateKeyPair, SignJWT } from "jose";
import { AnyAuthClient, hash, randomToken } from "../src/anyauth.js";
import { Store } from "../src/store.js";
import { loadConfig } from "../src/config.js";

test("starts configuration with only service URL, application ID and token", () => {
  const config = loadConfig({
    ANYAUTH_URL: "https://auth.example.test",
    ANYAUTH_CLIENT_ID: randomUUID(),
    ANYAUTH_CLIENT_TOKEN: randomToken(),
  });
  assert.equal(config.manifest, null);
  assert.equal(config.subjectId, null);
  assert.equal(config.password, null);
  assert.equal(config.publicOrigin, "http://localhost:3000");
});

async function fixture() {
  const keys = await generateKeyPair("ES256", { extractable: true });
  const pem = await exportSPKI(keys.publicKey);
  const { createPublicKey } = await import("node:crypto");
  const kid = hash(
    createPublicKey(pem).export({ format: "der", type: "spki" }),
  );
  const config = {
    clientId: randomUUID(),
    subjectId: randomUUID(),
    manifest: { issuer: "anyauth-test", keys: [{ kid, public_key_pem: pem }] },
  };
  const client = await AnyAuthClient.create(config);
  const now = Math.floor(Date.now() / 1000);
  const original = {
    subject_id: config.subjectId,
    action: "notes.delete",
    required_method: "approval",
    required_assurance: "device_key",
    title: "删除笔记",
    description: "确认删除",
    context: { note_id: randomUUID(), revision: 1 },
    client_nonce: randomToken(),
    expires_in: 120,
  };
  const saved = { request_id: randomUUID(), binding_code: "124578", original };
  const { expires_in, ...claims } = original;
  const sign = (payload, header = {}) =>
    new SignJWT(payload)
      .setProtectedHeader({ alg: "ES256", kid, ...header })
      .sign(keys.privateKey);
  saved.request_jws = await sign({
    ...claims,
    typ: "3a.request.v1",
    iss: config.manifest.issuer,
    iat: now,
    exp: now + expires_in,
    request_id: saved.request_id,
    client_id: config.clientId,
    binding_code: saved.binding_code,
  });
  saved.request_hash = hash(saved.request_jws);
  const grant = {
    typ: "3a.grant.v1",
    iss: config.manifest.issuer,
    aud: config.clientId,
    sub: config.subjectId,
    iat: now,
    exp: now + 30,
    jti: randomUUID(),
    device_id: randomUUID(),
    request_id: saved.request_id,
    request_hash: saved.request_hash,
    client_nonce: original.client_nonce,
    action: original.action,
    method: "approval",
    assurance: "device_key",
  };
  return { client, config, saved, grant, sign, kid };
}

test("verifies real ES256 request and exact grant bindings", async () => {
  const f = await fixture();
  assert.equal(
    (await f.client.validateSaved(f.saved)).subject_id,
    f.config.subjectId,
  );
  assert.equal(
    (await f.client.verifyGrant(await f.sign(f.grant), f.saved)).jti,
    f.grant.jti,
  );
});

for (const field of [
  "sub",
  "aud",
  "client_nonce",
  "request_hash",
  "action",
  "method",
  "assurance",
  "auth_level",
]) {
  test(`rejects a correctly signed grant with changed ${field}`, async () => {
    const f = await fixture();
    await assert.rejects(
      f.client.verifyGrant(
        await f.sign({ ...f.grant, [field]: "wrong" }),
        f.saved,
      ),
    );
  });
}

test("rejects changed business parameters and expired authorization", async () => {
  const f = await fixture();
  const changed = structuredClone(f.saved);
  changed.original.context.revision = 2;
  await assert.rejects(f.client.validateSaved(changed));
  await assert.rejects(
    f.client.verifyGrant(
      await f.sign({ ...f.grant, exp: f.grant.iat - 1 }),
      f.saved,
    ),
  );
});

test("rejects remote key headers and unknown signing pins", async () => {
  const f = await fixture();
  for (const header of [
    { kid: "unknown" },
    { jku: "https://untrusted.invalid/keys" },
  ]) {
    await assert.rejects(
      f.client.verifyGrant(await f.sign(f.grant, header), f.saved),
    );
  }
  await assert.rejects(
    AnyAuthClient.create({
      ...f.config,
      manifest: {
        ...f.config.manifest,
        keys: [{ ...f.config.manifest.keys[0], kid: "wrong" }],
      },
    }),
  );
});

test("local note deletion, unique grant and receipt commit atomically", () => {
  const directory = mkdtempSync(join(tmpdir(), "anyauth-node-store-"));
  const store = new Store(join(directory, "business.sqlite3"));
  try {
    const note = store.addNote("真实笔记", "持久化内容");
    const id = store.beginOperation("owner", note);
    const saved = {
      request_id: randomUUID(),
      original: {
        context: {
          operation_id: id,
          note_id: note.id,
          title: note.title,
          revision: 1,
          body_sha256: hash(note.body),
        },
      },
    };
    const grant = { jti: randomUUID() };
    store.db.exec(
      "CREATE TRIGGER reject_delete BEFORE DELETE ON notes BEGIN SELECT RAISE(ABORT, 'test rollback'); END",
    );
    assert.throws(() =>
      store.applyDeletion(store.operation(id, "owner"), saved, grant),
    );
    assert.equal(store.notes().length, 1);
    assert.equal(
      store.db.prepare("SELECT COUNT(*) AS n FROM grant_uses").get().n,
      0,
    );
    store.db.exec("DROP TRIGGER reject_delete");
    store.applyDeletion(store.operation(id, "owner"), saved, grant);
    assert.equal(store.notes().length, 0);
    assert.equal(store.operation(id, "owner").phase, "done");
    assert.equal(
      store.db.prepare("SELECT COUNT(*) AS n FROM grant_uses").get().n,
      1,
    );
    assert.throws(() =>
      store.applyDeletion(store.operation(id, "owner"), saved, grant),
    );
    assert.equal(
      store.db.prepare("SELECT COUNT(*) AS n FROM grant_uses").get().n,
      1,
    );
  } finally {
    store.close();
    rmSync(directory, { recursive: true, force: true });
  }
});

test("rejects duplicate pending deletions and hides another session operation", () => {
  const directory = mkdtempSync(join(tmpdir(), "anyauth-node-owner-"));
  const store = new Store(join(directory, "business.sqlite3"));
  try {
    const note = store.addNote("笔记", "内容");
    const id = store.beginOperation("first", note);
    assert.throws(() => store.beginOperation("first", note), {
      code: "ALREADY_PENDING",
    });
    assert.throws(() => store.operation(id, "second"), { code: "NOT_FOUND" });
  } finally {
    store.close();
    rmSync(directory, { recursive: true, force: true });
  }
});

for (const [level, method] of [
  ["password", "password"],
  ["bio", "biometric"],
]) {
  test(`verifies ${level} grant and rejects a signed downgrade`, async () => {
    const f = await fixture();
    f.saved.original.required_level = level;
    f.saved.original.required_method = method;
    const payload = JSON.parse(
      Buffer.from(f.saved.request_jws.split(".")[1], "base64url"),
    );
    f.saved.request_jws = await f.sign({
      ...payload,
      required_level: level,
      required_method: method,
    });
    f.saved.request_hash = hash(f.saved.request_jws);
    const grant = {
      ...f.grant,
      request_hash: f.saved.request_hash,
      method,
      auth_level: level,
    };
    assert.equal(
      (await f.client.verifyGrant(await f.sign(grant), f.saved)).auth_level,
      level,
    );
    await assert.rejects(
      f.client.verifyGrant(
        await f.sign({ ...grant, auth_level: "confirm" }),
        f.saved,
      ),
    );
  });
}
