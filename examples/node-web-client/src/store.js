import { chmodSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { randomUUID } from "node:crypto";
import { ClientError, hash } from "./anyauth.js";

export class Store {
  constructor(filename) {
    mkdirSync(dirname(filename), { recursive: true, mode: 0o700 });
    this.db = new DatabaseSync(filename);
    chmodSync(filename, 0o600);
    this.db.exec(`
      PRAGMA journal_mode=WAL;
      PRAGMA busy_timeout=5000;
      CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires_at INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS login_attempts (
        bucket TEXT NOT NULL, minute INTEGER NOT NULL, count INTEGER NOT NULL,
        PRIMARY KEY(bucket, minute));
      CREATE TABLE IF NOT EXISTS notes (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
        revision INTEGER NOT NULL, created_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS operations (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, note_id TEXT NOT NULL,
        title TEXT NOT NULL, phase TEXT NOT NULL, remote_status TEXT,
        saved TEXT, result TEXT, error TEXT, checked_at INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL);
      CREATE UNIQUE INDEX IF NOT EXISTS one_active_deletion ON operations(note_id)
        WHERE phase IN ('creating','waiting','executing','cancelling');
      CREATE TABLE IF NOT EXISTS grant_uses (
        jti TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
        operation_id TEXT NOT NULL UNIQUE, used_at TEXT NOT NULL);
      UPDATE operations SET phase='uncertain', error='执行期间进程中断，请检查本地记录并重新审批'
        WHERE phase='executing';
      UPDATE operations SET phase='failed', error='创建请求期间进程中断，请重新发起'
        WHERE phase='creating';
      UPDATE operations SET phase='waiting' WHERE phase='cancelling';
    `);
  }

  transaction(callback) {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const value = callback();
      this.db.exec("COMMIT");
      return value;
    } catch (error) {
      this.db.exec("ROLLBACK");
      throw error;
    }
  }

  setting(key, value) {
    if (value !== undefined)
      this.db
        .prepare(
          "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        )
        .run(key, value);
    return this.db.prepare("SELECT value FROM settings WHERE key=?").get(key)
      ?.value;
  }

  allowLogin(peer) {
    const minute = Math.floor(Date.now() / 60000);
    this.db
      .prepare("DELETE FROM login_attempts WHERE minute < ?")
      .run(minute - 2);
    return Boolean(
      this.db
        .prepare(
          `INSERT INTO login_attempts VALUES (?,?,1)
      ON CONFLICT(bucket,minute) DO UPDATE SET count=count+1 WHERE count < 5 RETURNING count`,
        )
        .get(hash(peer), minute),
    );
  }

  session(tokenHash) {
    return this.db
      .prepare("SELECT * FROM sessions WHERE token_hash=? AND expires_at>?")
      .get(tokenHash, Date.now());
  }

  createSession(tokenHash, csrf) {
    this.db.prepare("DELETE FROM sessions WHERE expires_at<=?").run(Date.now());
    this.db
      .prepare("INSERT INTO sessions VALUES (?,?,?)")
      .run(tokenHash, csrf, Date.now() + 28800000);
  }

  notes() {
    return this.db
      .prepare("SELECT * FROM notes ORDER BY created_at DESC")
      .all();
  }
  note(id) {
    return this.db.prepare("SELECT * FROM notes WHERE id=?").get(id);
  }

  addNote(title, body) {
    if (this.db.prepare("SELECT COUNT(*) AS n FROM notes").get().n >= 100) {
      throw new ClientError(
        "NOTE_LIMIT",
        "最多保留 100 条测试笔记，请审批删除后再创建",
        409,
      );
    }
    const note = {
      id: randomUUID(),
      title,
      body,
      revision: 1,
      created_at: new Date().toISOString(),
    };
    this.db
      .prepare("INSERT INTO notes VALUES (?,?,?,?,?)")
      .run(note.id, title, body, note.revision, note.created_at);
    return note;
  }

  beginOperation(owner, note) {
    // A logged-out session must not block a note after its signed request expires.
    for (const row of this.db
      .prepare("SELECT id,saved FROM operations WHERE phase='waiting'")
      .all()) {
      const saved = JSON.parse(row.saved);
      const payload = JSON.parse(
        Buffer.from(saved.request_jws.split(".")[1], "base64url"),
      );
      if (payload.exp <= Math.floor(Date.now() / 1000))
        this.mark(row.id, "expired", "expired");
    }
    const id = randomUUID();
    try {
      this.db
        .prepare(
          `INSERT INTO operations
        (id,owner,note_id,title,phase,created_at) VALUES (?,?,?,?,'creating',?)`,
        )
        .run(id, owner, note.id, note.title, new Date().toISOString());
    } catch (error) {
      if (error.code === "ERR_SQLITE_ERROR" && error.errcode === 2067) {
        throw new ClientError(
          "ALREADY_PENDING",
          "这条笔记已有待处理的审批，请先完成或取消",
          409,
        );
      }
      throw error;
    }
    return id;
  }

  operation(id, owner) {
    const row = this.db
      .prepare("SELECT * FROM operations WHERE id=? AND owner=?")
      .get(id, owner);
    if (!row) throw new ClientError("NOT_FOUND", "未找到此会话的操作", 404);
    return row;
  }

  operations(owner) {
    return this.db
      .prepare(
        "SELECT * FROM operations WHERE owner=? ORDER BY created_at DESC LIMIT 30",
      )
      .all(owner);
  }

  saveRequest(id, saved) {
    this.db
      .prepare(
        `UPDATE operations SET phase='waiting', remote_status='pending', saved=? WHERE id=?`,
      )
      .run(JSON.stringify(saved), id);
  }

  mark(id, phase, remoteStatus = null, error = null) {
    this.db
      .prepare(
        "UPDATE operations SET phase=?,remote_status=?,error=?,checked_at=? WHERE id=?",
      )
      .run(phase, remoteStatus, error, Date.now(), id);
  }

  claim(id, phase) {
    return (
      this.db
        .prepare("UPDATE operations SET phase=? WHERE id=? AND phase='waiting'")
        .run(phase, id).changes === 1
    );
  }

  applyDeletion(operation, saved, grant) {
    return this.transaction(() => {
      const context = saved.original.context;
      const note = this.note(operation.note_id);
      if (
        !note ||
        context.operation_id !== operation.id ||
        note.id !== context.note_id ||
        note.title !== context.title ||
        note.revision !== context.revision ||
        hash(note.body) !== context.body_sha256
      ) {
        throw new ClientError(
          "NOTE_CHANGED",
          "笔记已变化，未执行删除；需要重新审批",
          409,
        );
      }
      const usedAt = new Date().toISOString();
      this.db
        .prepare("INSERT INTO grant_uses VALUES (?,?,?,?)")
        .run(grant.jti, saved.request_id, operation.id, usedAt);
      this.db
        .prepare("DELETE FROM notes WHERE id=? AND revision=?")
        .run(note.id, note.revision);
      const result = {
        note_id: note.id,
        title: note.title,
        deleted_at: usedAt,
        grant_id: grant.jti,
      };
      this.db
        .prepare(
          "UPDATE operations SET phase='done',remote_status='consumed',result=?,error=NULL WHERE id=?",
        )
        .run(JSON.stringify(result), operation.id);
      return result;
    });
  }

  close() {
    this.db.close();
  }
}

export function publicOperation(row) {
  const saved = row.saved ? JSON.parse(row.saved) : null;
  const payload = saved
    ? JSON.parse(Buffer.from(saved.request_jws.split(".")[1], "base64url"))
    : null;
  return {
    id: row.id,
    title: row.title,
    phase: row.phase,
    status: row.remote_status,
    request_id: saved?.request_id,
    binding_code: saved?.binding_code,
    expires_at: payload?.exp,
    required_level: payload?.required_level || "confirm",
    created_at: row.created_at,
    error: row.error,
    result: row.result ? JSON.parse(row.result) : null,
  };
}
