var Dataroost = (function(exports) {
  "use strict";
  class DataroostError extends Error {
    constructor(code, message, details = {}) {
      super(message);
      this.name = "DataroostError";
      this.code = code;
      this.details = details;
    }
  }
  class DataroostHttpError extends DataroostError {
    constructor(status, code, message, details = {}, retryAfter = null, retryable = false) {
      super(code, message, details);
      this.name = "DataroostHttpError";
      this.status = status;
      this.retryAfter = retryAfter;
      this.retryable = retryable;
    }
  }
  class DataroostNetworkError extends DataroostError {
    constructor(code, message, retryable = true) {
      super(code, message, {});
      this.name = "DataroostNetworkError";
      this.retryable = retryable;
    }
  }
  function toDataroostError(error) {
    if (error instanceof DataroostError) return error;
    if (error instanceof Error) return new DataroostError("internal_error", error.message);
    return new DataroostError("internal_error", String(error));
  }
  const STATE_VERSION = 1;
  const MAX_RECORD_ID_BYTES = 200;
  function nowIso() {
    return (/* @__PURE__ */ new Date()).toISOString();
  }
  function cloneJson(value) {
    if (value === void 0) return value;
    return JSON.parse(JSON.stringify(value));
  }
  function cloneState(state) {
    if (typeof structuredClone === "function") {
      try {
        return structuredClone(state);
      } catch (e) {
      }
    }
    return JSON.parse(JSON.stringify(state));
  }
  function emptyState() {
    return {
      version: STATE_VERSION,
      records: {},
      outbox: [],
      cursors: {},
      meta: { editSeq: 0 }
    };
  }
  function normalizeState(raw) {
    if (!raw || typeof raw !== "object") return emptyState();
    const state = emptyState();
    state.version = STATE_VERSION;
    if (raw.records && typeof raw.records === "object") {
      for (const [key, value] of Object.entries(raw.records)) {
        if (!value || typeof value !== "object") continue;
        if (typeof value.collection !== "string" || typeof value.id !== "string") continue;
        state.records[key] = {
          collection: value.collection,
          id: value.id,
          payload: value.payload === void 0 ? null : value.payload,
          deleted: Boolean(value.deleted),
          rev: Number.isFinite(value.rev) ? Number(value.rev) : 0,
          seq: Number.isFinite(value.seq) ? Number(value.seq) : 0,
          updated_at: typeof value.updated_at === "string" ? value.updated_at : "",
          updated_by: typeof value.updated_by === "string" ? value.updated_by : "",
          ...value.pending ? { pending: true } : {},
          ...value.failed ? { failed: true } : {},
          ...typeof value.updated_locally_at === "string" ? { updated_locally_at: value.updated_locally_at } : {}
        };
      }
    }
    if (Array.isArray(raw.outbox)) {
      for (const item of raw.outbox) {
        if (!item || typeof item !== "object") continue;
        if (typeof item.mutation_id !== "string" || typeof item.collection !== "string" || typeof item.id !== "string" || item.op !== "put" && item.op !== "delete") {
          continue;
        }
        state.outbox.push({
          mutation_id: item.mutation_id,
          collection: item.collection,
          id: item.id,
          op: item.op,
          base_rev: Number.isFinite(item.base_rev) ? Number(item.base_rev) : 0,
          ...item.op === "put" ? { payload: item.payload === void 0 ? null : item.payload } : {},
          created_at: typeof item.created_at === "string" ? item.created_at : "",
          local_edit_seq: Number.isFinite(item.local_edit_seq) ? Number(item.local_edit_seq) : 0,
          ...item.failed ? { failed: true } : {}
        });
      }
    }
    if (raw.cursors && typeof raw.cursors === "object") {
      for (const [name, cursor] of Object.entries(raw.cursors)) {
        if (!cursor || typeof cursor !== "object") continue;
        state.cursors[name] = {
          since: Number.isFinite(cursor.since) ? Number(cursor.since) : 0,
          initialized: Boolean(cursor.initialized)
        };
      }
    }
    if (raw.meta && typeof raw.meta === "object" && Number.isFinite(raw.meta.editSeq)) {
      state.meta.editSeq = Number(raw.meta.editSeq);
    }
    return state;
  }
  function recordKey(collection, id) {
    return `${collection}\0${id}`;
  }
  function hasPendingMutation(state, collection, id) {
    return state.outbox.some((item) => item.collection === collection && item.id === id);
  }
  function utf8ByteLength(text) {
    if (typeof TextEncoder !== "undefined") {
      return new TextEncoder().encode(text).length;
    }
    let bytes = 0;
    for (const char of text) {
      const code = char.codePointAt(0);
      if (code <= 127) bytes += 1;
      else if (code <= 2047) bytes += 2;
      else if (code <= 65535) bytes += 3;
      else bytes += 4;
    }
    return bytes;
  }
  const CONTROL_RE = /[\u0000-\u001f\u007f-\u009f]/;
  function isValidRecordId(id) {
    if (typeof id !== "string" || id.length === 0) return false;
    if (id.includes("/")) return false;
    if (CONTROL_RE.test(id)) return false;
    if (utf8ByteLength(id) > MAX_RECORD_ID_BYTES) return false;
    return true;
  }
  function assertValidRecordId(id) {
    if (typeof id !== "string" || !isValidRecordId(id)) {
      throw new DataroostError(
        "invalid_id",
        `无效的记录 ID：必须为 1-200 UTF-8 字节，不含 '/' 和控制字符`,
        { id }
      );
    }
  }
  function normalizePayload(value) {
    validateJson(value, "$", /* @__PURE__ */ new Set());
    return cloneJson(value);
  }
  function validateJson(value, path, active) {
    if (value === null) return;
    const type = typeof value;
    if (type === "string" || type === "boolean") return;
    if (type === "number") {
      if (!Number.isFinite(value)) {
        throw new DataroostError("invalid_payload", `${path} 不是有限数字（不允许 NaN/Infinity）`);
      }
      return;
    }
    if (type !== "object") {
      throw new DataroostError("invalid_payload", `${path} 不是合法 JSON 值（${type}）`);
    }
    const objectValue = value;
    if (active.has(objectValue)) {
      throw new DataroostError("invalid_payload", `${path} 存在循环引用，无法序列化为 JSON`);
    }
    active.add(objectValue);
    try {
      if (Array.isArray(objectValue)) {
        objectValue.forEach((item, index2) => validateJson(item, `${path}[${index2}]`, active));
        return;
      }
      const proto = Object.getPrototypeOf(objectValue);
      if (proto !== Object.prototype && proto !== null) {
        throw new DataroostError("invalid_payload", `${path} 必须是普通对象或数组`);
      }
      for (const [key, item] of Object.entries(objectValue)) {
        validateJson(item, `${path}.${key}`, active);
      }
    } finally {
      active.delete(objectValue);
    }
  }
  function canonicalJson(value) {
    if (value === void 0) return "null";
    if (value === null || typeof value !== "object") return JSON.stringify(value);
    if (Array.isArray(value)) {
      return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
    }
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(",")}}`;
  }
  function jsonPayloadEqual(a, b) {
    return canonicalJson(a) === canonicalJson(b);
  }
  function bytesToBase64Url(bytes) {
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    const base64 = typeof btoa === "function" ? btoa(binary) : Buffer.from(bytes).toString("base64");
    return base64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }
  function textBytes(text) {
    if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(text);
    return Uint8Array.from(Buffer.from(text, "utf8"));
  }
  const KV_ENCODED_PREFIX = "k_";
  const KV_HASHED_PREFIX = "h_";
  const SHA256_K = new Uint32Array([
    1116352408,
    1899447441,
    3049323471,
    3921009573,
    961987163,
    1508970993,
    2453635748,
    2870763221,
    3624381080,
    310598401,
    607225278,
    1426881987,
    1925078388,
    2162078206,
    2614888103,
    3248222580,
    3835390401,
    4022224774,
    264347078,
    604807628,
    770255983,
    1249150122,
    1555081692,
    1996064986,
    2554220882,
    2821834349,
    2952996808,
    3210313671,
    3336571891,
    3584528711,
    113926993,
    338241895,
    666307205,
    773529912,
    1294757372,
    1396182291,
    1695183700,
    1986661051,
    2177026350,
    2456956037,
    2730485921,
    2820302411,
    3259730800,
    3345764771,
    3516065817,
    3600352804,
    4094571909,
    275423344,
    430227734,
    506948616,
    659060556,
    883997877,
    958139571,
    1322822218,
    1537002063,
    1747873779,
    1955562222,
    2024104815,
    2227730452,
    2361852424,
    2428436474,
    2756734187,
    3204031479,
    3329325298
  ]);
  function rotr(value, bits) {
    return value >>> bits | value << 32 - bits;
  }
  function sha256Bytes(data) {
    const bitLength = data.length * 8;
    const paddedLength = data.length + 9 + 63 >> 6 << 6 >>> 0;
    const padded = new Uint8Array(paddedLength);
    padded.set(data);
    padded[data.length] = 128;
    const view = new DataView(padded.buffer);
    view.setUint32(paddedLength - 8, Math.floor(bitLength / 4294967296), false);
    view.setUint32(paddedLength - 4, bitLength >>> 0, false);
    const hash = new Uint32Array([
      1779033703,
      3144134277,
      1013904242,
      2773480762,
      1359893119,
      2600822924,
      528734635,
      1541459225
    ]);
    const w = new Uint32Array(64);
    for (let offset = 0; offset < paddedLength; offset += 64) {
      for (let i = 0; i < 16; i += 1) {
        w[i] = view.getUint32(offset + i * 4, false);
      }
      for (let i = 16; i < 64; i += 1) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ w[i - 15] >>> 3;
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ w[i - 2] >>> 10;
        w[i] = w[i - 16] + s0 + w[i - 7] + s1 >>> 0;
      }
      let [a, b, c, d, e, f, g, h] = hash;
      for (let i = 0; i < 64; i += 1) {
        const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const ch = e & f ^ ~e & g;
        const temp1 = h + s1 + ch + SHA256_K[i] + w[i] >>> 0;
        const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const maj = a & b ^ a & c ^ b & c;
        const temp2 = s0 + maj >>> 0;
        h = g;
        g = f;
        f = e;
        e = d + temp1 >>> 0;
        d = c;
        c = b;
        b = a;
        a = temp1 + temp2 >>> 0;
      }
      hash[0] = hash[0] + a >>> 0;
      hash[1] = hash[1] + b >>> 0;
      hash[2] = hash[2] + c >>> 0;
      hash[3] = hash[3] + d >>> 0;
      hash[4] = hash[4] + e >>> 0;
      hash[5] = hash[5] + f >>> 0;
      hash[6] = hash[6] + g >>> 0;
      hash[7] = hash[7] + h >>> 0;
    }
    const out = new Uint8Array(32);
    const outView = new DataView(out.buffer);
    for (let i = 0; i < 8; i += 1) outView.setUint32(i * 4, hash[i], false);
    return out;
  }
  function isEncodedKvId(id) {
    return id.startsWith(KV_ENCODED_PREFIX) || id.startsWith(KV_HASHED_PREFIX);
  }
  function encodeKvKey(key) {
    if (!key.startsWith(KV_ENCODED_PREFIX) && !key.startsWith(KV_HASHED_PREFIX) && isValidRecordId(key)) {
      return { id: key, wrapped: false };
    }
    const bytes = textBytes(key);
    const encoded = KV_ENCODED_PREFIX + bytesToBase64Url(bytes);
    if (utf8ByteLength(encoded) <= MAX_RECORD_ID_BYTES) {
      return { id: encoded, wrapped: true };
    }
    return { id: KV_HASHED_PREFIX + bytesToBase64Url(sha256Bytes(bytes)), wrapped: true };
  }
  function randomBytes(length) {
    const bytes = new Uint8Array(length);
    const cryptoApi = globalThis.crypto;
    if (cryptoApi && typeof cryptoApi.getRandomValues === "function") {
      cryptoApi.getRandomValues(bytes);
    } else {
      for (let i = 0; i < length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
    }
    return bytes;
  }
  function hex(bytes) {
    let out = "";
    for (const byte of bytes) out += byte.toString(16).padStart(2, "0");
    return out;
  }
  function makeMutationId() {
    return `m_${hex(randomBytes(16))}`;
  }
  function randomSuffix(length = 5) {
    return hex(randomBytes(3)).slice(0, length);
  }
  function truncateUtf8(text, maxBytes) {
    let result = "";
    let used = 0;
    for (const char of text) {
      const size = utf8ByteLength(char);
      if (used + size > maxBytes) break;
      result += char;
      used += size;
    }
    return result;
  }
  function makeConflictCopyId(originalId, existingIds) {
    const base = truncateUtf8(originalId, 120) || "record";
    for (let attempt = 0; attempt < 20; attempt += 1) {
      const suffix = `~conflict~${Date.now().toString(36)}-${randomSuffix(5)}`;
      const candidate = `${base}${suffix}`;
      if (isValidRecordId(candidate) && !existingIds.has(candidate)) return candidate;
    }
    for (let attempt = 0; attempt < 20; attempt += 1) {
      const candidate = `conflict-${Date.now().toString(36)}-${randomSuffix(8)}`;
      if (isValidRecordId(candidate) && !existingIds.has(candidate)) return candidate;
    }
    throw new DataroostError("internal_error", "无法生成唯一的冲突副本 ID");
  }
  function outboxForCollection(state, collection) {
    return state.outbox.filter((item) => item.collection === collection);
  }
  function recordsForCollection(state, collection) {
    return Object.values(state.records).filter((record) => record.collection === collection);
  }
  function memoryAdapter(options = {}) {
    let stored = options.initial ? cloneState(options.initial) : null;
    return {
      name: options.name ? `memory:${options.name}` : "memory",
      async read() {
        return stored ? cloneState(stored) : null;
      },
      async write(state) {
        stored = cloneState(state);
      }
    };
  }
  function localStorageAdapter(options = {}) {
    var _a, _b;
    const name = (_a = options.name) != null ? _a : "default";
    const prefix = (_b = options.prefix) != null ? _b : "dataroost:";
    const key = `${prefix}${name}:state`;
    function resolveStorage() {
      var _a2;
      const storage = (_a2 = options.storage) != null ? _a2 : typeof globalThis !== "undefined" ? globalThis.localStorage : void 0;
      if (!storage) {
        throw new DataroostError("storage_error", "localStorage 在当前环境不可用");
      }
      return storage;
    }
    return {
      name: `localStorage:${name}`,
      async read() {
        const storage = resolveStorage();
        let raw;
        try {
          raw = storage.getItem(key);
        } catch (error) {
          throw new DataroostError("storage_error", `读取 localStorage 失败: ${String(error)}`);
        }
        if (!raw) return null;
        try {
          return cloneState(JSON.parse(raw));
        } catch (error) {
          throw new DataroostError("storage_error", `本地同步状态损坏，无法解析 JSON: ${String(error)}`);
        }
      },
      async write(state) {
        const storage = resolveStorage();
        const serialized = JSON.stringify(state);
        try {
          storage.setItem(key, serialized);
        } catch (error) {
          throw new DataroostError(
            "storage_error",
            `写入 localStorage 失败（可能超出容量限制）: ${String(error)}`
          );
        }
      }
    };
  }
  const STORE_NAMES = ["records", "outbox", "cursors", "meta"];
  function requestToPromise(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => {
        var _a;
        return reject((_a = request.error) != null ? _a : new Error("IndexedDB request failed"));
      };
    });
  }
  function transactionDone(tx) {
    return new Promise((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onerror = () => {
        var _a;
        return reject((_a = tx.error) != null ? _a : new Error("IndexedDB transaction failed"));
      };
      tx.onabort = () => {
        var _a;
        return reject((_a = tx.error) != null ? _a : new Error("IndexedDB transaction aborted"));
      };
    });
  }
  function wrapStorageError(error, action) {
    if (error instanceof DataroostError) return error;
    const message = error instanceof Error ? error.message : String(error);
    return new DataroostError("storage_error", `IndexedDB ${action}失败: ${message}`);
  }
  function indexedDBAdapter(options = {}) {
    var _a;
    const name = (_a = options.name) != null ? _a : "default";
    const dbName = `dataroost:${name}`;
    let dbPromise = null;
    function openDb() {
      var _a2;
      if (dbPromise) return dbPromise;
      const factory = (_a2 = options.indexedDB) != null ? _a2 : typeof globalThis !== "undefined" ? globalThis.indexedDB : void 0;
      if (!factory) {
        return Promise.reject(new DataroostError("storage_error", "当前环境不支持 IndexedDB"));
      }
      dbPromise = new Promise((resolve, reject) => {
        let request;
        try {
          request = factory.open(dbName, 1);
        } catch (error) {
          reject(wrapStorageError(error, "打开数据库"));
          return;
        }
        request.onupgradeneeded = () => {
          const db = request.result;
          for (const store of STORE_NAMES) {
            if (!db.objectStoreNames.contains(store)) {
              db.createObjectStore(store);
            }
          }
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(wrapStorageError(request.error, "打开数据库"));
        request.onblocked = () => reject(new DataroostError("storage_error", "IndexedDB 打开被阻塞，请关闭其他标签页后重试"));
      }).catch((error) => {
        dbPromise = null;
        throw wrapStorageError(error, "打开数据库");
      });
      return dbPromise;
    }
    async function readState() {
      var _a2, _b;
      const db = await openDb();
      try {
        const tx = db.transaction([...STORE_NAMES], "readonly");
        const done = transactionDone(tx);
        const metaReq = tx.objectStore("meta").get("meta");
        const recordsReq = tx.objectStore("records").getAll();
        const outboxReq = tx.objectStore("outbox").getAll();
        const cursorsReq = tx.objectStore("cursors").getAll();
        const [metaRow, recordRows, outboxRows, cursorRows] = await Promise.all([
          requestToPromise(metaReq),
          requestToPromise(recordsReq),
          requestToPromise(outboxReq),
          requestToPromise(cursorsReq)
        ]);
        await done;
        if (!metaRow) return null;
        const raw = {
          version: (_a2 = metaRow.version) != null ? _a2 : 1,
          records: {},
          outbox: [],
          cursors: {},
          meta: { editSeq: (_b = metaRow.editSeq) != null ? _b : 0 }
        };
        for (const record of recordRows) {
          if (!record) continue;
          raw.records[`${record.collection}\0${record.id}`] = record;
        }
        raw.outbox = outboxRows.filter((item) => Boolean(item)).sort((a, b) => a.local_edit_seq - b.local_edit_seq);
        for (const cursor of cursorRows) {
          if (!cursor) continue;
          raw.cursors[cursor.collection] = {
            since: cursor.since,
            initialized: cursor.initialized
          };
        }
        return normalizeState(cloneState(raw));
      } catch (error) {
        throw wrapStorageError(error, "读取数据");
      }
    }
    async function writeState(state) {
      const db = await openDb();
      try {
        const tx = db.transaction([...STORE_NAMES], "readwrite");
        const done = transactionDone(tx);
        for (const store of STORE_NAMES) {
          tx.objectStore(store).clear();
        }
        const recordStore = tx.objectStore("records");
        for (const [key, record] of Object.entries(state.records)) {
          recordStore.put(record, key);
        }
        const outboxStore = tx.objectStore("outbox");
        for (const mutation of state.outbox) {
          outboxStore.put(mutation, mutation.mutation_id);
        }
        const cursorStore = tx.objectStore("cursors");
        for (const [collection, cursor] of Object.entries(state.cursors)) {
          cursorStore.put(
            { collection, since: cursor.since, initialized: cursor.initialized },
            collection
          );
        }
        tx.objectStore("meta").put(
          { version: state.version, editSeq: state.meta.editSeq },
          "meta"
        );
        await done;
      } catch (error) {
        throw wrapStorageError(error, "写入数据");
      }
    }
    return {
      name: `indexedDB:${name}`,
      read: readState,
      write: writeState
    };
  }
  function areaGet(area, keys, chromeApi) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finish = (fn) => {
        if (settled) return;
        settled = true;
        fn();
      };
      const callback = (items) => {
        var _a;
        const lastError = (_a = chromeApi == null ? void 0 : chromeApi.runtime) == null ? void 0 : _a.lastError;
        if (lastError) {
          finish(() => {
            var _a2;
            return reject(new Error((_a2 = lastError.message) != null ? _a2 : "chrome.storage get failed"));
          });
        } else {
          finish(() => resolve(items != null ? items : {}));
        }
      };
      try {
        const maybe = area.get(keys, callback);
        if (maybe && typeof maybe.then === "function") {
          ;
          maybe.then(
            (items) => finish(() => resolve(items != null ? items : {})),
            (error) => finish(() => reject(error))
          );
        }
      } catch (error) {
        finish(() => reject(error));
      }
    });
  }
  function areaSet(area, items, chromeApi) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const finish = (fn) => {
        if (settled) return;
        settled = true;
        fn();
      };
      const callback = () => {
        var _a;
        const lastError = (_a = chromeApi == null ? void 0 : chromeApi.runtime) == null ? void 0 : _a.lastError;
        if (lastError) {
          finish(() => {
            var _a2;
            return reject(new Error((_a2 = lastError.message) != null ? _a2 : "chrome.storage set failed"));
          });
        } else {
          finish(() => resolve());
        }
      };
      try {
        const maybe = area.set(items, callback);
        if (maybe && typeof maybe.then === "function") {
          ;
          maybe.then(
            () => finish(() => resolve()),
            (error) => finish(() => reject(error))
          );
        }
      } catch (error) {
        finish(() => reject(error));
      }
    });
  }
  function chromeStorageAdapter(options = {}) {
    var _a, _b;
    const name = (_a = options.name) != null ? _a : "default";
    const prefix = (_b = options.prefix) != null ? _b : "dataroost:";
    const key = `${prefix}${name}:state`;
    function resolveArea() {
      var _a2, _b2, _c;
      const chromeApi = (_a2 = options.chrome) != null ? _a2 : typeof globalThis !== "undefined" ? globalThis.chrome : void 0;
      const area = (_c = options.area) != null ? _c : (_b2 = chromeApi == null ? void 0 : chromeApi.storage) == null ? void 0 : _b2.local;
      if (!area) {
        throw new DataroostError(
          "storage_error",
          "chrome.storage.local 不可用（请确认扩展已声明 storage 权限）"
        );
      }
      return { area, chromeApi };
    }
    return {
      name: `chromeStorage:${name}`,
      async read() {
        const { area, chromeApi } = resolveArea();
        let items;
        try {
          items = await areaGet(area, [key], chromeApi);
        } catch (error) {
          throw new DataroostError("storage_error", `读取 chrome.storage.local 失败: ${String(error)}`);
        }
        const raw = items[key];
        if (raw === void 0 || raw === null) return null;
        try {
          const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
          return cloneState(parsed);
        } catch (error) {
          throw new DataroostError("storage_error", `本地同步状态损坏，无法解析 JSON: ${String(error)}`);
        }
      },
      async write(state) {
        const { area, chromeApi } = resolveArea();
        try {
          await areaSet(area, { [key]: JSON.stringify(state) }, chromeApi);
        } catch (error) {
          throw new DataroostError("storage_error", `写入 chrome.storage.local 失败: ${String(error)}`);
        }
      }
    };
  }
  const index = /* @__PURE__ */ Object.freeze(/* @__PURE__ */ Object.defineProperty({
    __proto__: null,
    chromeStorage: chromeStorageAdapter,
    chromeStorageAdapter,
    indexedDB: indexedDBAdapter,
    indexedDBAdapter,
    localStorage: localStorageAdapter,
    localStorageAdapter,
    memory: memoryAdapter,
    memoryAdapter
  }, Symbol.toStringTag, { value: "Module" }));
  const PROTOCOL_VERSION = 1;
  const SDK_VERSION = "0.1.0";
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }
  function buildUrl(baseUrl, path, query) {
    const base = baseUrl.replace(/\/+$/, "");
    let url = `${base}${path}`;
    if (query) {
      const params = [];
      for (const [key, value] of Object.entries(query)) {
        if (value === void 0) continue;
        params.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`);
      }
      if (params.length > 0) url += `?${params.join("&")}`;
    }
    return url;
  }
  function parseJsonSafe(text) {
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch (e) {
      return null;
    }
  }
  class Transport {
    constructor(config) {
      this.meta = null;
      this.config = config;
    }
    getMetaCached() {
      return this.meta;
    }
    async ensureMeta() {
      if (!this.meta) return this.fetchMeta();
      return this.meta;
    }
    /** Always request fresh server metadata (updating the cached head/limits). */
    async fetchMeta() {
      var _a, _b;
      const meta = await this.request("GET", "/api/v1/meta");
      if (!meta || meta.protocol_version !== PROTOCOL_VERSION) {
        throw new DataroostError(
          "protocol_mismatch",
          `服务端同步协议版本 ${(_a = meta == null ? void 0 : meta.protocol_version) != null ? _a : "unknown"} 与 SDK 支持的协议版本 ${PROTOCOL_VERSION} 不兼容`,
          { server_protocol: (_b = meta == null ? void 0 : meta.protocol_version) != null ? _b : null, sdk_protocol: PROTOCOL_VERSION }
        );
      }
      this.meta = meta;
      return meta;
    }
    limits() {
      var _a, _b, _c, _d, _e;
      const limits = (_b = (_a = this.meta) == null ? void 0 : _a.limits) != null ? _b : {};
      const maxBatchItems = Math.max(1, Math.min(100, (_c = limits.max_batch_items) != null ? _c : 100));
      const pageMax = Math.max(1, (_d = limits.pull_page_size_max) != null ? _d : 1e3);
      const pageDefault = Math.max(1, (_e = limits.pull_page_size) != null ? _e : 500);
      return { maxBatchItems, pullPageSize: Math.min(pageMax, pageDefault) };
    }
    async putCollection(name, mode) {
      const data = await this.request(
        "PUT",
        `/api/v1/collections/${encodeURIComponent(name)}`,
        { body: { mode } }
      );
      return data.collection;
    }
    async getChanges(name, params) {
      return this.request(
        "GET",
        `/api/v1/collections/${encodeURIComponent(name)}/changes`,
        {
          query: {
            since: params.since,
            until: params.until,
            limit: params.limit
          }
        }
      );
    }
    async batch(mutations) {
      var _a;
      const data = await this.request("POST", "/api/v1/batch", {
        body: { mutations }
      });
      return (_a = data.results) != null ? _a : [];
    }
    async request(method, path, options = {}) {
      var _a, _b, _c, _d, _e, _f;
      const url = buildUrl(this.config.baseUrl, path, options.query);
      const headers = {
        Accept: "application/json",
        Authorization: `Bearer ${this.config.token}`,
        "X-Dataroost-SDK": SDK_VERSION
      };
      let body;
      if (options.body !== void 0) {
        headers["Content-Type"] = "application/json";
        body = JSON.stringify(options.body);
      }
      const totalAttempts = Math.max(0, this.config.maxRetries) + 1;
      let lastError = null;
      for (let attempt = 0; attempt < totalAttempts; attempt += 1) {
        if (attempt > 0) {
          await sleep(this.retryDelay(attempt, lastError));
        }
        let response;
        try {
          response = await this.fetchWithTimeout(url, { method, headers, body });
        } catch (error) {
          if (error instanceof DataroostNetworkError) {
            lastError = error;
            if (!error.retryable || attempt + 1 >= totalAttempts) throw error;
            continue;
          }
          lastError = new DataroostNetworkError("network_error", "网络请求失败", true);
          if (attempt + 1 >= totalAttempts) throw lastError;
          continue;
        }
        const text = await response.text();
        const payload = parseJsonSafe(text);
        if (response.ok) {
          return payload != null ? payload : null;
        }
        const envelope = payload;
        const status = response.status;
        const retryAfterHeader = response.headers.get("retry-after");
        const parsedRetryAfter = retryAfterHeader ? Number(retryAfterHeader) : NaN;
        const retryAfter = Number.isFinite(parsedRetryAfter) ? parsedRetryAfter : null;
        const retryable = status === 429 || status >= 500;
        const httpError = new DataroostHttpError(
          status,
          (_b = (_a = envelope == null ? void 0 : envelope.error) == null ? void 0 : _a.code) != null ? _b : `http_${status}`,
          (_d = (_c = envelope == null ? void 0 : envelope.error) == null ? void 0 : _c.message) != null ? _d : `请求失败（HTTP ${status}）`,
          (_f = (_e = envelope == null ? void 0 : envelope.error) == null ? void 0 : _e.details) != null ? _f : {},
          retryAfter,
          retryable
        );
        lastError = httpError;
        if (retryable && attempt + 1 < totalAttempts) {
          if (retryAfter !== null) await sleep(Math.min(retryAfter * 1e3, 1e4));
          continue;
        }
        throw httpError;
      }
      throw lastError != null ? lastError : new DataroostError("internal_error", "请求失败");
    }
    retryDelay(attempt, lastError) {
      const base = Math.max(0, this.config.retryBaseDelayMs);
      if (lastError instanceof DataroostHttpError && lastError.retryAfter !== null) {
        return Math.min(lastError.retryAfter * 1e3, 1e4);
      }
      return base * Math.pow(2, attempt - 1);
    }
    async fetchWithTimeout(url, init) {
      const controller = typeof AbortController !== "undefined" ? new AbortController() : void 0;
      const timeoutMs = this.config.timeoutMs;
      let timer;
      let timedOut = false;
      if (controller && timeoutMs > 0) {
        timer = setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, timeoutMs);
      }
      try {
        const response = await this.config.fetchImpl(url, {
          method: init.method,
          headers: init.headers,
          body: init.body,
          signal: controller == null ? void 0 : controller.signal
        });
        return response;
      } catch (error) {
        if (timedOut) {
          throw new DataroostNetworkError("timeout", `请求超时（${timeoutMs}ms）`, true);
        }
        if (error instanceof DataroostError) throw error;
        throw new DataroostNetworkError("network_error", "无法连接 dataroost 服务", true);
      } finally {
        if (timer !== void 0) clearTimeout(timer);
      }
    }
  }
  const MAX_SYNC_ROUNDS = 100;
  function normalizeCollectionMode(value) {
    if (value !== "kv" && value !== "doc") {
      throw new DataroostError("config_error", `集合模式必须是 kv 或 doc，收到: ${String(value)}`);
    }
    return value;
  }
  function wrapCollectionHttpError(error) {
    const err = toDataroostError(error);
    if (err instanceof DataroostHttpError) {
      if (err.status === 401) {
        return new DataroostError("auth_error", "访问令牌无效或已吊销（401）", { status: 401 });
      }
      if (err.status === 409 && err.code === "collection_mode_mismatch") {
        return new DataroostError("collection_mode_mismatch", err.message, err.details);
      }
      if (err.status === 409) {
        return new DataroostError(err.code, err.message, err.details);
      }
      return err;
    }
    return err;
  }
  function makeServerRecordState(remote) {
    return {
      collection: remote.collection,
      id: remote.id,
      payload: remote.deleted ? null : cloneJson(remote.payload),
      deleted: Boolean(remote.deleted),
      rev: remote.rev,
      seq: remote.seq,
      updated_at: remote.updated_at,
      updated_by: remote.updated_by
    };
  }
  function setServerRecord(state, remote) {
    state.records[recordKey(remote.collection, remote.id)] = makeServerRecordState(remote);
  }
  function removeOutboxForRecord(state, collection, id) {
    state.outbox = state.outbox.filter(
      (item) => !(item.collection === collection && item.id === id)
    );
  }
  function existingIdsForCollection(state, collection) {
    const ids = /* @__PURE__ */ new Set();
    for (const record of recordsForCollection(state, collection)) ids.add(record.id);
    for (const mutation of state.outbox) {
      if (mutation.collection === collection) ids.add(mutation.id);
    }
    return ids;
  }
  class CollectionHandle {
    constructor(client, name, mode) {
      this.client = client;
      this.name = name;
      this.mode = mode;
    }
    initialize(options) {
      return this.client.initializeCollection(this.name, options);
    }
    sync() {
      return this.client.syncCollection(this.name);
    }
    put(id, payload) {
      return this.client.localPut(this.name, id, payload);
    }
    delete(id) {
      return this.client.localDelete(this.name, id);
    }
    get(id) {
      return this.client.getLivePayload(this.name, id);
    }
    getRecord(id) {
      return this.client.getLocalRecord(this.name, id);
    }
    list() {
      return this.client.listLive(this.name);
    }
    listRecords() {
      return this.client.listAllRecords(this.name);
    }
    stats() {
      return this.client.collectionStats(this.name);
    }
    retryFailed() {
      return this.client.retryFailed(this.name);
    }
    subscribe(listener) {
      return this.client.subscribe((event) => {
        if (event.type === "error") {
          if (!event.collection || event.collection === this.name) listener(event);
          return;
        }
        if (event.collection === this.name) listener(event);
      });
    }
  }
  class DataroostClient {
    constructor(transport, storage, collectionModes) {
      this.stateCache = null;
      this.loadPromise = null;
      this.stateTail = Promise.resolve();
      this.syncTail = Promise.resolve();
      this.handles = /* @__PURE__ */ new Map();
      this.listeners = /* @__PURE__ */ new Set();
      this.inFlight = /* @__PURE__ */ new Set();
      this.lastSyncedAt = /* @__PURE__ */ new Map();
      this.transport = transport;
      this.storage = storage;
      this.collectionModes = collectionModes;
    }
    // -- public API ----------------------------------------------------------
    collection(name) {
      const mode = this.collectionModes[name];
      if (!mode) {
        throw new DataroostError(
          "unknown_collection",
          `集合 ${name} 未在 createClient({ collections }) 中配置`,
          { collection: name }
        );
      }
      let handle = this.handles.get(name);
      if (!handle) {
        handle = new CollectionHandle(this, name, mode);
        this.handles.set(name, handle);
      }
      return handle;
    }
    configuredCollections() {
      return Object.keys(this.collectionModes);
    }
    async meta() {
      return this.transport.fetchMeta();
    }
    subscribe(listener) {
      this.listeners.add(listener);
      return () => {
        this.listeners.delete(listener);
      };
    }
    async sync() {
      return this.enqueueSync(async () => {
        const state = await this.enqueueState(() => this.ensureState());
        const targets = Object.keys(this.collectionModes).filter(
          (name) => {
            var _a;
            return (_a = state.cursors[name]) == null ? void 0 : _a.initialized;
          }
        );
        const summary = { collections: {} };
        for (const name of targets) {
          try {
            summary.collections[name] = await this.syncCollectionLocked(name);
          } catch (error) {
            throw this.emitError(error, name);
          }
        }
        return summary;
      });
    }
    async syncCollection(name) {
      this.requireConfigured(name);
      return this.enqueueSync(async () => {
        const cursor = await this.getCursorSnapshot(name);
        if (!cursor.initialized) {
          const error = new DataroostError(
            "not_initialized",
            `集合 ${name} 尚未初始化，请先调用 initialize({ strategy })`,
            { collection: name }
          );
          throw this.emitError(error, name);
        }
        try {
          return await this.syncCollectionLocked(name);
        } catch (error) {
          throw this.emitError(error, name);
        }
      });
    }
    async initializeCollection(name, options) {
      this.requireConfigured(name);
      const mode = this.collectionModes[name];
      const requestedStrategy = options == null ? void 0 : options.strategy;
      if (requestedStrategy && requestedStrategy !== "merge" && requestedStrategy !== "server-wins") {
        throw new DataroostError("config_error", 'strategy 只能是 "merge" 或 "server-wins"');
      }
      return this.enqueueSync(async () => {
        const cursor = await this.getCursorSnapshot(name);
        if (cursor.initialized) {
          try {
            const summary = await this.syncCollectionLocked(name);
            return {
              collection: name,
              strategy: requestedStrategy != null ? requestedStrategy : "merge",
              alreadyInitialized: true,
              pulled: summary.pulled,
              pushed: summary.pushed,
              conflicts: summary.conflicts,
              localOnlyUploaded: 0,
              conflictCopies: 0
            };
          } catch (error) {
            throw this.emitError(error, name);
          }
        }
        try {
          await this.transport.putCollection(name, mode);
        } catch (error) {
          throw this.emitError(wrapCollectionHttpError(error), name);
        }
        let snapshot;
        try {
          snapshot = await this.fetchFullSnapshot(name);
        } catch (error) {
          throw this.emitError(wrapCollectionHttpError(error), name);
        }
        const events = [];
        let mergeResult;
        try {
          mergeResult = await this.updateState((draft) => {
            const localRecordsBefore = recordsForCollection(draft, name);
            const localHasData = localRecordsBefore.some((record) => !record.deleted);
            const serverHasData = snapshot.records.some((record) => !record.deleted);
            let strategy = requestedStrategy;
            if (!strategy) {
              if (localHasData && serverHasData) {
                throw new DataroostError(
                  "strategy_required",
                  '本地集合与服务器都已有数据，请显式选择初始化策略：strategy: "merge" 或 "server-wins"',
                  {
                    collection: name,
                    localRecords: localRecordsBefore.filter((record) => !record.deleted).length,
                    serverRecords: snapshot.records.filter((record) => !record.deleted).length
                  }
                );
              }
              strategy = "merge";
            }
            let localOnlyUploaded = 0;
            let conflictCopies = 0;
            let conflicts = 0;
            if (strategy === "server-wins") {
              for (const record of localRecordsBefore) {
                delete draft.records[recordKey(name, record.id)];
              }
              draft.outbox = draft.outbox.filter((item) => item.collection !== name);
              for (const remote of snapshot.records) setServerRecord(draft, remote);
            } else {
              const snapshotIds = new Set(snapshot.records.map((record) => record.id));
              for (const remote of snapshot.records) {
                const pending = draft.outbox.filter(
                  (item) => item.collection === name && item.id === remote.id
                );
                if (pending.length > 0) {
                  const outcome = this.mergePendingWithRemote(draft, remote, mode, pending, events);
                  conflicts += outcome.conflicts;
                  conflictCopies += outcome.conflictCopies;
                  continue;
                }
                setServerRecord(draft, remote);
              }
              for (const local of localRecordsBefore) {
                if (snapshotIds.has(local.id)) continue;
                const key = recordKey(name, local.id);
                const hasPending = hasPendingMutation(draft, name, local.id);
                if (!local.deleted) {
                  if (!hasPending) {
                    this.createPendingUpload(draft, name, local.id, cloneJson(local.payload));
                  }
                  localOnlyUploaded += 1;
                } else if (!hasPending) {
                  delete draft.records[key];
                }
              }
            }
            draft.cursors[name] = { since: snapshot.until, initialized: true };
            return { strategy, localOnlyUploaded, conflictCopies, conflicts };
          });
        } catch (error) {
          throw this.emitError(error, name);
        }
        for (const event of events) this.emit(event);
        let finalSummary = { pulled: 0, pushed: 0, conflicts: 0, resynced: false };
        try {
          finalSummary = await this.syncCollectionLocked(name);
        } catch (error) {
          throw this.emitError(error, name);
        }
        return {
          collection: name,
          strategy: mergeResult.strategy,
          alreadyInitialized: false,
          pulled: finalSummary.pulled,
          pushed: finalSummary.pushed,
          conflicts: finalSummary.conflicts + mergeResult.conflicts,
          localOnlyUploaded: mergeResult.localOnlyUploaded,
          conflictCopies: mergeResult.conflictCopies
        };
      });
    }
    // -- state plumbing ------------------------------------------------------
    requireConfigured(name) {
      if (!this.collectionModes[name]) {
        throw new DataroostError(
          "unknown_collection",
          `集合 ${name} 未在 createClient({ collections }) 中配置`,
          { collection: name }
        );
      }
    }
    enqueueState(task) {
      const run = this.stateTail.then(task, task);
      this.stateTail = run.then(
        () => void 0,
        () => void 0
      );
      return run;
    }
    enqueueSync(task) {
      const run = this.syncTail.then(task, task);
      this.syncTail = run.then(
        () => void 0,
        () => void 0
      );
      return run;
    }
    async ensureState() {
      if (this.stateCache) return this.stateCache;
      if (!this.loadPromise) {
        this.loadPromise = (async () => {
          try {
            const loaded = await this.storage.read();
            const normalized = normalizeState(loaded);
            this.stateCache = normalized;
            return normalized;
          } catch (error) {
            this.loadPromise = null;
            if (error instanceof DataroostError) throw error;
            throw new DataroostError("storage_error", `读取本地同步状态失败: ${String(error)}`);
          }
        })();
      }
      return this.loadPromise;
    }
    async updateState(mutator) {
      return this.enqueueState(async () => {
        const current = await this.ensureState();
        const draft = cloneState(current);
        const result = mutator(draft);
        try {
          await this.storage.write(draft);
        } catch (error) {
          if (error instanceof DataroostError) throw error;
          throw new DataroostError("storage_error", `写入本地同步状态失败: ${String(error)}`);
        }
        this.stateCache = draft;
        return result;
      });
    }
    async getCursorSnapshot(collection) {
      return this.enqueueState(async () => {
        const state = await this.ensureState();
        const cursor = state.cursors[collection];
        return cursor ? { ...cursor } : { since: 0, initialized: false };
      });
    }
    emit(event) {
      for (const listener of [...this.listeners]) {
        try {
          listener(event);
        } catch (e) {
        }
      }
    }
    emitError(error, collection) {
      const dataroostError = toDataroostError(error);
      this.emit({
        type: "error",
        ...collection ? { collection } : {},
        error: dataroostError,
        at: nowIso()
      });
      return dataroostError;
    }
    // -- local edits ---------------------------------------------------------
    async localPut(collection, id, payload) {
      assertValidRecordId(id);
      const normalized = normalizePayload(payload);
      return this.updateState((draft) => {
        var _a, _b, _c;
        const key = recordKey(collection, id);
        const existing = draft.records[key];
        const baseRev = existing ? existing.rev : 0;
        const now = nowIso();
        const mutation = {
          mutation_id: makeMutationId(),
          collection,
          id,
          op: "put",
          base_rev: baseRev,
          payload: cloneJson(normalized),
          created_at: now,
          local_edit_seq: draft.meta.editSeq + 1
        };
        draft.meta.editSeq += 1;
        this.replacePendingOutbox(draft, collection, id, mutation);
        draft.records[key] = {
          collection,
          id,
          payload: cloneJson(normalized),
          deleted: false,
          rev: baseRev,
          seq: (_a = existing == null ? void 0 : existing.seq) != null ? _a : 0,
          updated_at: (_b = existing == null ? void 0 : existing.updated_at) != null ? _b : "",
          updated_by: (_c = existing == null ? void 0 : existing.updated_by) != null ? _c : "",
          pending: true,
          updated_locally_at: now
        };
        return mutation.mutation_id;
      }).then((mutationId) => {
        this.emit({ type: "local-change", collection, id, at: nowIso() });
        return mutationId;
      });
    }
    async localDelete(collection, id) {
      assertValidRecordId(id);
      const result = await this.updateState((draft) => {
        const key = recordKey(collection, id);
        const existing = draft.records[key];
        if (!existing) return null;
        if (existing.deleted) return null;
        const now = nowIso();
        const baseRev = existing.rev;
        const mutation = {
          mutation_id: makeMutationId(),
          collection,
          id,
          op: "delete",
          base_rev: baseRev,
          created_at: now,
          local_edit_seq: draft.meta.editSeq + 1
        };
        draft.meta.editSeq += 1;
        this.replacePendingOutbox(draft, collection, id, mutation);
        draft.records[key] = {
          ...existing,
          payload: null,
          deleted: true,
          pending: true,
          updated_locally_at: now
        };
        return mutation.mutation_id;
      });
      if (result) {
        this.emit({ type: "local-change", collection, id, at: nowIso() });
      }
      return result;
    }
    /**
     * Put a new mutation into the outbox for this record, replacing any
     * not-yet-in-flight pending mutation for the same record (coalescing).
     * In-flight mutations are never touched.
     */
    replacePendingOutbox(draft, collection, id, mutation) {
      const next = [];
      let placed = false;
      for (const item of draft.outbox) {
        const sameRecord = item.collection === collection && item.id === id;
        if (sameRecord && !this.inFlight.has(item.mutation_id)) {
          if (!placed) {
            next.push(mutation);
            placed = true;
          }
          continue;
        }
        next.push(item);
      }
      if (!placed) next.push(mutation);
      draft.outbox = next;
    }
    async getLivePayload(collection, id) {
      return this.enqueueState(async () => {
        const state = await this.ensureState();
        const record = state.records[recordKey(collection, id)];
        if (!record || record.deleted) return void 0;
        return cloneJson(record.payload);
      });
    }
    async getLocalRecord(collection, id) {
      return this.enqueueState(async () => {
        const state = await this.ensureState();
        const record = state.records[recordKey(collection, id)];
        return record ? cloneJson(record) : void 0;
      });
    }
    async listLive(collection) {
      return this.enqueueState(async () => {
        const state = await this.ensureState();
        return recordsForCollection(state, collection).filter((record) => !record.deleted).sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0).map((record) => ({
          id: record.id,
          payload: cloneJson(record.payload),
          rev: record.rev,
          seq: record.seq,
          updated_at: record.updated_at,
          updated_by: record.updated_by
        }));
      });
    }
    async listAllRecords(collection) {
      return this.enqueueState(async () => {
        const state = await this.ensureState();
        return recordsForCollection(state, collection).sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0).map((record) => cloneJson(record));
      });
    }
    async collectionStats(collection) {
      return this.enqueueState(async () => {
        var _a, _b;
        const state = await this.ensureState();
        const records = recordsForCollection(state, collection);
        const outbox = outboxForCollection(state, collection);
        const cursor = state.cursors[collection];
        return {
          collection,
          mode: this.collectionModes[collection],
          initialized: Boolean(cursor == null ? void 0 : cursor.initialized),
          cursorSince: (_a = cursor == null ? void 0 : cursor.since) != null ? _a : 0,
          recordCount: records.filter((record) => !record.deleted).length,
          tombstoneCount: records.filter((record) => record.deleted).length,
          pendingCount: outbox.filter((item) => !item.failed).length,
          failedCount: outbox.filter((item) => item.failed).length,
          lastSyncedAt: (_b = this.lastSyncedAt.get(collection)) != null ? _b : null
        };
      });
    }
    async retryFailed(collection) {
      await this.updateState((draft) => {
        for (const item of draft.outbox) {
          if (item.collection === collection && item.failed) delete item.failed;
        }
        for (const record of recordsForCollection(draft, collection)) {
          if (record.failed) delete record.failed;
        }
      });
    }
    // -- pull / resync -------------------------------------------------------
    async fetchFullSnapshot(collection) {
      const { pullPageSize } = this.transport.limits();
      const records = [];
      let since = 0;
      let until;
      let snapshotUntil = null;
      let pages = 0;
      for (; ; ) {
        const page = await this.transport.getChanges(collection, {
          since,
          until,
          limit: pullPageSize
        });
        if (page.resync_required) {
          throw new DataroostError("internal_error", "全量快照请求不应返回 resync_required");
        }
        if (snapshotUntil === null) {
          snapshotUntil = page.until;
          until = page.until;
        }
        records.push(...page.records);
        if (!page.has_more) break;
        since = page.next_since;
        pages += 1;
        if (pages > 1e5) {
          throw new DataroostError("internal_error", "全量快照分页次数异常");
        }
      }
      return { records, until: snapshotUntil != null ? snapshotUntil : 0 };
    }
    async pullCollectionLocked(collection) {
      const cursor = await this.getCursorSnapshot(collection);
      if (!cursor.initialized) {
        throw new DataroostError(
          "not_initialized",
          `集合 ${collection} 尚未初始化，请先调用 initialize({ strategy })`,
          { collection }
        );
      }
      const { pullPageSize } = this.transport.limits();
      let since = cursor.since;
      let until;
      let pulled = 0;
      let pages = 0;
      for (; ; ) {
        const page = await this.transport.getChanges(collection, {
          since,
          until,
          limit: pullPageSize
        });
        if (page.resync_required) {
          const result = await this.resyncCollectionLocked(collection);
          return { pulled: result.pulled, conflicts: result.conflicts, resynced: true };
        }
        const applied = await this.applyChangesPage(collection, page);
        pulled += applied;
        if (!page.has_more) break;
        since = page.next_since;
        until = page.until;
        pages += 1;
        if (pages > 1e5) {
          throw new DataroostError("internal_error", "增量拉取分页次数异常");
        }
      }
      return { pulled, conflicts: 0, resynced: false };
    }
    async applyChangesPage(collection, page) {
      return this.updateState((draft) => {
        let applied = 0;
        for (const remote of page.records) {
          if (hasPendingMutation(draft, collection, remote.id)) continue;
          setServerRecord(draft, remote);
          applied += 1;
        }
        draft.cursors[collection] = { since: page.next_since, initialized: true };
        return { applied };
      }).then((result) => result.applied);
    }
    async resyncCollectionLocked(collection) {
      const mode = this.collectionModes[collection];
      const { pullPageSize } = this.transport.limits();
      const seen = /* @__PURE__ */ new Set();
      const events = [];
      let pulled = 0;
      let conflicts = 0;
      let since = 0;
      let until;
      let snapshotUntil = null;
      let pages = 0;
      for (; ; ) {
        const page = await this.transport.getChanges(collection, {
          since,
          until,
          limit: pullPageSize
        });
        if (page.resync_required) {
          throw new DataroostError("internal_error", "重同步全量快照不应返回 resync_required");
        }
        if (snapshotUntil === null) {
          snapshotUntil = page.until;
          until = page.until;
        }
        if (page.records.length > 0) {
          const applied = await this.updateState((draft) => {
            let appliedCount = 0;
            for (const remote of page.records) {
              seen.add(remote.id);
              const key = recordKey(collection, remote.id);
              const local = draft.records[key];
              if (local) {
                const pending = draft.outbox.filter(
                  (item) => item.collection === collection && item.id === remote.id
                );
                if (pending.length > 0) {
                  const outcome = this.mergePendingWithRemote(draft, remote, mode, pending, events);
                  conflicts += outcome.conflicts;
                  continue;
                }
              }
              setServerRecord(draft, remote);
              appliedCount += 1;
            }
            return appliedCount;
          });
          pulled += applied;
        }
        if (!page.has_more) break;
        since = page.next_since;
        pages += 1;
        if (pages > 1e5) {
          throw new DataroostError("internal_error", "重同步分页次数异常");
        }
      }
      const finalUntil = snapshotUntil != null ? snapshotUntil : 0;
      await this.updateState((draft) => {
        for (const local of recordsForCollection(draft, collection)) {
          if (seen.has(local.id)) continue;
          if (hasPendingMutation(draft, collection, local.id)) continue;
          delete draft.records[recordKey(collection, local.id)];
        }
        draft.cursors[collection] = { since: finalUntil, initialized: true };
      });
      for (const event of events) this.emit(event);
      return { pulled, conflicts, resynced: true };
    }
    /**
     * Merge a local pending mutation with a remote record during initialize /
     * resync:
     * - kv: local intent wins (LWW), rebased onto the remote rev.
     * - doc: if based on the exact remote rev it will apply cleanly; identical
     *   payload adopts remote and clears pending; otherwise the local payload
     *   becomes a conflict copy and the remote record is adopted.
     */
    mergePendingWithRemote(draft, remote, mode, pending, events) {
      var _a, _b;
      const collection = remote.collection;
      const id = remote.id;
      const key = recordKey(collection, id);
      const local = draft.records[key];
      const latest = pending[pending.length - 1];
      if (mode === "kv") {
        for (const item of pending) item.base_rev = remote.rev;
        if (local) {
          draft.records[key] = {
            ...local,
            rev: remote.rev,
            seq: remote.seq,
            updated_at: remote.updated_at,
            updated_by: remote.updated_by,
            pending: true
          };
        }
        return { conflicts: 0, conflictCopies: 0 };
      }
      if (latest.base_rev === remote.rev) {
        if (local) {
          draft.records[key] = {
            ...local,
            rev: remote.rev,
            seq: remote.seq,
            updated_at: remote.updated_at,
            updated_by: remote.updated_by,
            pending: true
          };
        }
        return { conflicts: 0, conflictCopies: 0 };
      }
      if (latest.op === "put" && !remote.deleted && jsonPayloadEqual(latest.payload, remote.payload)) {
        removeOutboxForRecord(draft, collection, id);
        setServerRecord(draft, remote);
        return { conflicts: 0, conflictCopies: 0 };
      }
      let conflictCopies = 0;
      if (latest.op === "put") {
        const localPayload = normalizePayload((_b = (_a = local == null ? void 0 : local.payload) != null ? _a : latest.payload) != null ? _b : null);
        const existingIds = existingIdsForCollection(draft, collection);
        existingIds.add(remote.id);
        const copyId = makeConflictCopyId(id, existingIds);
        const now = nowIso();
        const copyMutation = {
          mutation_id: makeMutationId(),
          collection,
          id: copyId,
          op: "put",
          base_rev: 0,
          payload: cloneJson(localPayload),
          created_at: now,
          local_edit_seq: draft.meta.editSeq + 1
        };
        draft.meta.editSeq += 1;
        draft.outbox.push(copyMutation);
        draft.records[recordKey(collection, copyId)] = {
          collection,
          id: copyId,
          payload: cloneJson(localPayload),
          deleted: false,
          rev: 0,
          seq: 0,
          updated_at: "",
          updated_by: "",
          pending: true,
          updated_locally_at: now
        };
        conflictCopies = 1;
        events.push({
          type: "conflict",
          collection,
          id,
          status: remote.deleted ? "deleted_conflict" : "conflict",
          serverRecord: cloneJson(remote),
          localPayload: cloneJson(localPayload),
          conflictId: copyId,
          at: now
        });
      } else {
        events.push({
          type: "conflict",
          collection,
          id,
          status: remote.deleted ? "deleted_conflict" : "conflict",
          serverRecord: cloneJson(remote),
          at: nowIso()
        });
      }
      removeOutboxForRecord(draft, collection, id);
      setServerRecord(draft, remote);
      return { conflicts: 1, conflictCopies };
    }
    createPendingUpload(draft, collection, id, payload) {
      const now = nowIso();
      const normalized = normalizePayload(payload);
      const mutation = {
        mutation_id: makeMutationId(),
        collection,
        id,
        op: "put",
        base_rev: 0,
        payload: cloneJson(normalized),
        created_at: now,
        local_edit_seq: draft.meta.editSeq + 1
      };
      draft.meta.editSeq += 1;
      draft.outbox.push(mutation);
      draft.records[recordKey(collection, id)] = {
        collection,
        id,
        payload: cloneJson(normalized),
        deleted: false,
        rev: 0,
        seq: 0,
        updated_at: "",
        updated_by: "",
        pending: true,
        updated_locally_at: now
      };
    }
    // -- push -----------------------------------------------------------------
    async pushCollectionLocked(collection) {
      const { maxBatchItems } = this.transport.limits();
      let pushed = 0;
      let conflicts = 0;
      let rounds = 0;
      for (; ; ) {
        rounds += 1;
        if (rounds > MAX_SYNC_ROUNDS) {
          throw new DataroostError("internal_error", "推送轮次超过上限，可能存在异常循环");
        }
        const batch = await this.enqueueState(async () => {
          const state = await this.ensureState();
          const eligible = state.outbox.filter(
            (item) => item.collection === collection && !item.failed && !this.inFlight.has(item.mutation_id)
          ).slice(0, maxBatchItems);
          for (const item of eligible) this.inFlight.add(item.mutation_id);
          return eligible.map((item) => cloneJson(item));
        });
        if (batch.length === 0) break;
        let results;
        try {
          results = await this.transport.batch(
            batch.map(
              (item) => item.op === "put" ? {
                mutation_id: item.mutation_id,
                collection: item.collection,
                id: item.id,
                op: "put",
                base_rev: item.base_rev,
                payload: item.payload
              } : {
                mutation_id: item.mutation_id,
                collection: item.collection,
                id: item.id,
                op: "delete",
                base_rev: item.base_rev
              }
            )
          );
        } catch (error) {
          this.clearInFlight(batch);
          throw error;
        }
        if (results.length !== batch.length) {
          this.clearInFlight(batch);
          throw new DataroostError(
            "internal_error",
            `批量响应数量不匹配（发送 ${batch.length} 条，收到 ${results.length} 条）`
          );
        }
        const events = [];
        let stopError = null;
        const counts = await this.updateState((draft) => {
          var _a;
          let appliedCount = 0;
          let conflictCount = 0;
          for (const result of results) {
            const outcome = this.applyPushResult(draft, batch, result, events);
            appliedCount += outcome.appliedCount;
            conflictCount += outcome.conflicts;
            if (outcome.stop && !stopError) {
              stopError = (_a = outcome.error) != null ? _a : new DataroostError("error", "服务端暂时无法处理该请求");
            }
          }
          return { appliedCount, conflictCount };
        });
        this.clearInFlight(batch);
        pushed += counts.appliedCount;
        conflicts += counts.conflictCount;
        for (const event of events) this.emit(event);
        if (stopError) throw stopError;
      }
      return { pushed, conflicts };
    }
    clearInFlight(batch) {
      for (const item of batch) this.inFlight.delete(item.mutation_id);
    }
    applyPushResult(draft, batch, result, events) {
      var _a, _b, _c, _d, _e, _f, _g, _h, _i;
      const original = batch.find((item) => item.mutation_id === result.mutation_id);
      if (!original) {
        return { appliedCount: 0, conflicts: 0, stop: false };
      }
      const status = result.status;
      if (status === "error") {
        const errorInfo = (_a = result.error) != null ? _a : { code: "error", message: "服务端返回未知错误" };
        const error = new DataroostError(errorInfo.code, errorInfo.message, (_b = errorInfo.details) != null ? _b : {});
        if (errorInfo.retryable === true) {
          return { appliedCount: 0, conflicts: 0, stop: true, error };
        }
        const entry = draft.outbox.find((item) => item.mutation_id === result.mutation_id);
        if (entry) entry.failed = true;
        const record = draft.records[recordKey(original.collection, original.id)];
        if (record) record.failed = true;
        events.push({
          type: "error",
          collection: original.collection,
          error,
          at: nowIso()
        });
        return { appliedCount: 0, conflicts: 0, stop: false };
      }
      const key = recordKey(original.collection, original.id);
      const remaining = draft.outbox.find(
        (item) => item.collection === original.collection && item.id === original.id && item.mutation_id !== result.mutation_id
      );
      if (status === "applied" || status === "superseded" || status === "noop") {
        draft.outbox = draft.outbox.filter((item) => item.mutation_id !== result.mutation_id);
        const serverRecord = (_c = result.record) != null ? _c : null;
        if (serverRecord) {
          if (remaining) {
            remaining.base_rev = serverRecord.rev;
            const previousLocal = draft.records[key];
            draft.records[key] = {
              ...makeServerRecordState(serverRecord),
              payload: remaining.op === "put" ? cloneJson((_d = remaining.payload) != null ? _d : null) : null,
              deleted: remaining.op === "delete",
              pending: true,
              updated_locally_at: (_e = previousLocal == null ? void 0 : previousLocal.updated_locally_at) != null ? _e : nowIso()
            };
          } else {
            setServerRecord(draft, serverRecord);
          }
        } else if (remaining) {
          remaining.base_rev = 0;
          const previousLocal = draft.records[key];
          draft.records[key] = {
            collection: original.collection,
            id: original.id,
            payload: remaining.op === "put" ? cloneJson((_f = remaining.payload) != null ? _f : null) : null,
            deleted: remaining.op === "delete",
            rev: 0,
            seq: 0,
            updated_at: "",
            updated_by: "",
            pending: true,
            updated_locally_at: (_g = previousLocal == null ? void 0 : previousLocal.updated_locally_at) != null ? _g : nowIso()
          };
        } else {
          delete draft.records[key];
        }
        return { appliedCount: 1, conflicts: 0, stop: false };
      }
      if (status === "conflict" || status === "deleted_conflict") {
        draft.outbox = draft.outbox.filter((item) => item.mutation_id !== result.mutation_id);
        const serverRecord = (_h = result.record) != null ? _h : null;
        let conflictId;
        let localPayload;
        if (original.op === "put") {
          localPayload = cloneJson((_i = original.payload) != null ? _i : null);
          const existingIds = existingIdsForCollection(draft, original.collection);
          if (serverRecord) existingIds.add(serverRecord.id);
          conflictId = makeConflictCopyId(original.id, existingIds);
          const now = nowIso();
          const copyMutation = {
            mutation_id: makeMutationId(),
            collection: original.collection,
            id: conflictId,
            op: "put",
            base_rev: 0,
            payload: normalizePayload(localPayload),
            created_at: now,
            local_edit_seq: draft.meta.editSeq + 1
          };
          draft.meta.editSeq += 1;
          draft.outbox.push(copyMutation);
          draft.records[recordKey(original.collection, conflictId)] = {
            collection: original.collection,
            id: conflictId,
            payload: cloneJson(copyMutation.payload),
            deleted: false,
            rev: 0,
            seq: 0,
            updated_at: "",
            updated_by: "",
            pending: true,
            updated_locally_at: now
          };
        }
        events.push({
          type: "conflict",
          collection: original.collection,
          id: original.id,
          status,
          serverRecord: serverRecord ? cloneJson(serverRecord) : null,
          ...localPayload !== void 0 ? { localPayload } : {},
          ...conflictId ? { conflictId } : {},
          at: nowIso()
        });
        if (!remaining) {
          if (serverRecord) {
            setServerRecord(draft, serverRecord);
          } else {
            delete draft.records[key];
          }
        }
        return { appliedCount: 0, conflicts: 1, stop: false };
      }
      throw new DataroostError(
        "protocol_error",
        `未知的 mutation 结果状态: ${String(result.status)}`
      );
    }
    // -- one full sync round for a collection --------------------------------
    async syncCollectionLocked(collection) {
      const mode = this.collectionModes[collection];
      if (!mode) {
        throw new DataroostError("unknown_collection", `未配置的集合: ${collection}`);
      }
      try {
        await this.transport.putCollection(collection, mode);
      } catch (error) {
        throw wrapCollectionHttpError(error);
      }
      const firstPull = await this.pullCollectionLocked(collection);
      const push = await this.pushCollectionLocked(collection);
      const secondPull = await this.pullCollectionLocked(collection);
      const pulled = firstPull.pulled + secondPull.pulled;
      const resynced = firstPull.resynced || secondPull.resynced;
      const conflicts = firstPull.conflicts + push.conflicts + secondPull.conflicts;
      const now = nowIso();
      this.lastSyncedAt.set(collection, now);
      this.emit({
        type: "synced",
        collection,
        pulled,
        pushed: push.pushed,
        conflicts,
        resynced,
        at: now
      });
      return { pulled, pushed: push.pushed, conflicts, resynced };
    }
  }
  async function createClient(options) {
    var _a, _b, _c, _d, _e;
    if (!options || typeof options !== "object") {
      throw new DataroostError("config_error", "createClient 需要配置对象");
    }
    const token = options.token;
    if (typeof token !== "string" || !token.startsWith("dr_")) {
      throw new DataroostError("config_error", "token 必须是 dr_ 开头的客户端访问令牌");
    }
    const storage = options.storage;
    if (!storage || typeof storage.read !== "function" || typeof storage.write !== "function") {
      throw new DataroostError("config_error", "storage 必须是有效的存储适配器");
    }
    if (!options.collections || typeof options.collections !== "object") {
      throw new DataroostError("config_error", 'collections 必须是 { 集合名: "kv" | "doc" } 对象');
    }
    const modes = {};
    for (const [name, mode] of Object.entries(options.collections)) {
      modes[name] = normalizeCollectionMode(mode);
    }
    const fetchImpl = (_a = options.fetch) != null ? _a : typeof fetch === "function" ? fetch.bind(globalThis) : void 0;
    if (!fetchImpl) {
      throw new DataroostError("config_error", "当前环境缺少 fetch 实现，请通过 options.fetch 注入");
    }
    const transport = new Transport({
      baseUrl: (_b = options.baseUrl) != null ? _b : "",
      token,
      fetchImpl,
      timeoutMs: (_c = options.requestTimeoutMs) != null ? _c : 15e3,
      maxRetries: (_d = options.maxRetries) != null ? _d : 2,
      retryBaseDelayMs: (_e = options.retryBaseDelayMs) != null ? _e : 300
    });
    const client = new DataroostClient(transport, storage, modes);
    try {
      await transport.ensureMeta();
    } catch (error) {
      if (error instanceof DataroostHttpError && error.status === 401) {
        throw new DataroostError("auth_error", "访问令牌无效或已吊销（401）", { status: 401 });
      }
      throw error;
    }
    return client;
  }
  const SDK_VERSION_STRING = "0.1.0";
  function createExtensionSync(options) {
    var _a, _b, _c, _d;
    const resolvedChrome = (_a = options.chrome) != null ? _a : typeof globalThis !== "undefined" ? globalThis.chrome : void 0;
    if (!resolvedChrome) {
      throw new Error("chrome API 不可用：请在浏览器扩展环境中调用 createExtensionSync");
    }
    const chromeApi = resolvedChrome;
    const alarmName = (_b = options.alarmName) != null ? _b : "dataroost-sync";
    const periodInMinutes = Math.max(0.5, (_c = options.periodInMinutes) != null ? _c : 5);
    const debounceMs = Math.max(0, (_d = options.debounceMs) != null ? _d : 1500);
    const watchKeys = options.watchKeys;
    let started = false;
    let debounceTimer = null;
    let running = null;
    let unsubscribe = null;
    const onInstalled = () => {
      void syncNow().catch(() => void 0);
    };
    const onStartup = () => {
      void syncNow().catch(() => void 0);
    };
    const onAlarm = (alarm) => {
      if (alarm && alarm.name === alarmName) {
        void syncNow().catch(() => void 0);
      }
    };
    const onChanged = (changes, areaName) => {
      if (areaName !== "local") return;
      const keys = Object.keys(changes);
      const relevant = keys.some((key) => {
        if (watchKeys) return watchKeys.includes(key);
        return !key.startsWith("dataroost:");
      });
      if (relevant) scheduleSync();
    };
    function syncNow() {
      if (running) return running;
      running = options.client.sync().catch((error) => {
        var _a2;
        const dataroostError = toDataroostError(error);
        (_a2 = options.onError) == null ? void 0 : _a2.call(options, dataroostError);
        throw dataroostError;
      }).finally(() => {
        running = null;
      });
      return running;
    }
    function scheduleSync() {
      if (debounceTimer !== null) clearTimeout(debounceTimer);
      if (debounceMs === 0) {
        void syncNow().catch(() => void 0);
        return;
      }
      debounceTimer = setTimeout(() => {
        debounceTimer = null;
        void syncNow().catch(() => void 0);
      }, debounceMs);
    }
    function start() {
      var _a2, _b2, _c2, _d2;
      if (started) return;
      started = true;
      if (options.onEvent) unsubscribe = options.client.subscribe(options.onEvent);
      const runtime = chromeApi.runtime;
      (_a2 = runtime == null ? void 0 : runtime.onInstalled) == null ? void 0 : _a2.addListener(onInstalled);
      (_b2 = runtime == null ? void 0 : runtime.onStartup) == null ? void 0 : _b2.addListener(onStartup);
      const onChangedEvent = (_c2 = chromeApi.storage) == null ? void 0 : _c2.onChanged;
      onChangedEvent == null ? void 0 : onChangedEvent.addListener(onChanged);
      const alarms = chromeApi.alarms;
      (_d2 = alarms == null ? void 0 : alarms.onAlarm) == null ? void 0 : _d2.addListener(onAlarm);
      if (alarms) {
        try {
          void alarms.create(alarmName, { periodInMinutes });
        } catch (e) {
        }
      }
      if (options.initialSync !== false) {
        void syncNow().catch(() => void 0);
      }
    }
    function stop() {
      var _a2, _b2, _c2, _d2, _e, _f, _g, _h, _i, _j;
      if (!started) return;
      started = false;
      if (debounceTimer !== null) {
        clearTimeout(debounceTimer);
        debounceTimer = null;
      }
      unsubscribe == null ? void 0 : unsubscribe();
      unsubscribe = null;
      const runtime = chromeApi.runtime;
      (_b2 = (_a2 = runtime == null ? void 0 : runtime.onInstalled) == null ? void 0 : _a2.removeListener) == null ? void 0 : _b2.call(_a2, onInstalled);
      (_d2 = (_c2 = runtime == null ? void 0 : runtime.onStartup) == null ? void 0 : _c2.removeListener) == null ? void 0 : _d2.call(_c2, onStartup);
      (_g = (_f = (_e = chromeApi.storage) == null ? void 0 : _e.onChanged) == null ? void 0 : _f.removeListener) == null ? void 0 : _g.call(_f, onChanged);
      (_j = (_i = (_h = chromeApi.alarms) == null ? void 0 : _h.onAlarm) == null ? void 0 : _i.removeListener) == null ? void 0 : _j.call(_i, onAlarm);
      if (chromeApi.alarms) {
        try {
          void chromeApi.alarms.clear(alarmName);
        } catch (e) {
        }
      }
    }
    return { start, stop, syncNow, scheduleSync };
  }
  const WRAP_KEY = "$dr_key";
  const WRAP_VALUE = "value";
  const COLLECTION_NAME_RE = /^[a-z0-9][a-z0-9._-]{0,63}$/;
  function isWrapObject(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value) && typeof value[WRAP_KEY] === "string" && WRAP_VALUE in value;
  }
  function encodeValue(key, value) {
    const encoded = encodeKvKey(key);
    if (encoded.wrapped) {
      return { id: encoded.id, payload: { [WRAP_KEY]: key, [WRAP_VALUE]: value } };
    }
    return { id: encoded.id, payload: value };
  }
  function decodeRecord(id, payload) {
    if (isEncodedKvId(id) && isWrapObject(payload)) {
      const raw = payload[WRAP_VALUE];
      if (typeof raw === "string") return { key: payload[WRAP_KEY], value: raw };
      return { key: payload[WRAP_KEY], value: JSON.stringify(raw) };
    }
    if (typeof payload !== "string") {
      if (payload === null || payload === void 0) return { key: id, value: "null" };
      return { key: id, value: JSON.stringify(payload) };
    }
    return { key: id, value: payload };
  }
  async function createSyncedStorage(options) {
    if (!options || typeof options.collection !== "string" || !options.collection) {
      throw new DataroostError("config_error", "createSyncedStorage 需要 collection 名称");
    }
    if (!COLLECTION_NAME_RE.test(options.collection)) {
      throw new DataroostError("config_error", `无效的集合名: ${options.collection}`);
    }
    const client = await createClient({
      baseUrl: options.baseUrl,
      token: options.token,
      storage: options.storage,
      collections: { [options.collection]: "kv" },
      fetch: options.fetch,
      requestTimeoutMs: options.requestTimeoutMs,
      maxRetries: options.maxRetries,
      retryBaseDelayMs: options.retryBaseDelayMs
    });
    const handle = client.collection(options.collection);
    const collection = options.collection;
    async function readLiveEntries() {
      const records = await handle.list();
      const entries2 = [];
      for (const record of records) {
        const decoded = decodeRecord(record.id, record.payload);
        if (decoded) entries2.push({ id: record.id, key: decoded.key, value: decoded.value });
      }
      return entries2;
    }
    async function getItem(key) {
      const encoded = encodeKvKey(key);
      const payload = await handle.get(encoded.id);
      if (payload === void 0) return null;
      const decoded = decodeRecord(encoded.id, payload);
      return decoded ? decoded.value : null;
    }
    async function setItem(key, value) {
      if (typeof key !== "string" || key.length === 0) {
        throw new DataroostError("invalid_key", "key 必须是非空字符串");
      }
      const stringValue = String(value);
      const encoded = encodeValue(key, stringValue);
      await handle.put(encoded.id, encoded.payload);
    }
    async function removeItem(key) {
      if (typeof key !== "string" || key.length === 0) return;
      const encoded = encodeKvKey(key);
      await handle.delete(encoded.id);
    }
    async function keys() {
      const entries2 = await readLiveEntries();
      return entries2.map((entry) => entry.key).sort();
    }
    async function entries() {
      const result = {};
      for (const entry of await readLiveEntries()) result[entry.key] = entry.value;
      return result;
    }
    async function clear() {
      const live = await readLiveEntries();
      for (const entry of live) {
        await handle.delete(entry.id);
      }
    }
    if (options.initial) {
      const stats = await handle.stats();
      const empty = stats.recordCount === 0 && stats.tombstoneCount === 0 && !stats.initialized;
      if (empty) {
        for (const [key, value] of Object.entries(options.initial)) {
          await setItem(key, value);
        }
      }
    }
    return {
      client,
      handle,
      collection,
      getItem,
      setItem,
      removeItem,
      keys,
      entries,
      clear,
      sync: () => handle.sync(),
      initialize: (initOptions) => handle.initialize(initOptions),
      subscribe: (listener) => handle.subscribe(listener),
      stats: () => handle.stats()
    };
  }
  const VERSION = SDK_VERSION_STRING;
  exports.CollectionHandle = CollectionHandle;
  exports.DataroostClient = DataroostClient;
  exports.DataroostError = DataroostError;
  exports.DataroostHttpError = DataroostHttpError;
  exports.DataroostNetworkError = DataroostNetworkError;
  exports.PROTOCOL_VERSION = PROTOCOL_VERSION;
  exports.VERSION = VERSION;
  exports.adapters = index;
  exports.createClient = createClient;
  exports.createExtensionSync = createExtensionSync;
  exports.createSyncedStorage = createSyncedStorage;
  Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
  return exports;
})({});
