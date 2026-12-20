// Local copies of offline downloads, stored in IndexedDB so they can play
// without a connection. The server copy stays the source of truth when online.

export const OFFLINE_DB_NAME = "auralith-offline";
export const OFFLINE_DB_VERSION = 1;
export const OFFLINE_STORE = "downloads";
export const MAX_LOCAL_OFFLINE_BYTES = 512 * 1024 * 1024;

const META_FIELDS = [
  "download_id",
  "id",
  "title",
  "artist",
  "album",
  "year",
  "genre",
  "duration",
  "isrc",
  "instance_id",
  "owner_key",
  "created_at"
];

export function fitsOfflineBudget(usedBytes, incomingBytes, limit = MAX_LOCAL_OFFLINE_BYTES) {
  const used = Math.max(0, Number(usedBytes) || 0);
  const incoming = Math.max(0, Number(incomingBytes) || 0);
  return used + incoming <= limit;
}

export function localBytesOf(records) {
  return (records || []).reduce((total, record) => total + (Number(record?.size_bytes) || 0), 0);
}

export function downloadFromLocalRecord(record) {
  const meta = record?.meta && typeof record.meta === "object" ? record.meta : {};
  return {
    ...meta,
    id: meta.id || `offline:${record.download_id}`,
    download_id: record.download_id,
    offline: true,
    local_copy: true,
    size_bytes: Number(record.size_bytes) || Number(record.blob?.size) || 0,
    local_size_bytes: Number(record.size_bytes) || Number(record.blob?.size) || 0,
    saved_at: record.saved_at || null
  };
}

export function mergeOfflineDownloads(serverDownloads, records) {
  const byId = new Map((records || []).map((record) => [record.download_id, record]));
  const seen = new Set();
  const merged = (serverDownloads || []).map((download) => {
    const record = byId.get(download.download_id);
    seen.add(download.download_id);
    return record
      ? {
          ...download,
          local_copy: true,
          local_size_bytes: Number(record.size_bytes) || 0,
          saved_at: record.saved_at || null
        }
      : { ...download, local_copy: false };
  });
  for (const record of records || []) {
    if (!seen.has(record.download_id)) merged.push(downloadFromLocalRecord(record));
  }
  return merged;
}

export function isOfflineError(cause) {
  return String(cause?.message || "").startsWith("Unable to reach API");
}

export function saveOfflineProfile(storage, profile) {
  if (!profile) return;
  try {
    storage.setItem("auralith_offline_session", JSON.stringify({
      profile: {
        username: profile.username || "",
        display_name: profile.display_name || profile.username || "",
        role: profile.role || "guest"
      },
      saved_at: Date.now()
    }));
  } catch {}
}

export function readOfflineProfile(storage) {
  try {
    const parsed = JSON.parse(storage.getItem("auralith_offline_session") || "null");
    if (!parsed?.profile?.username) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function clearOfflineProfile(storage) {
  try {
    storage.removeItem("auralith_offline_session");
  } catch {}
}

function openDb() {
  return new Promise((resolve, reject) => {
    if (!globalThis.indexedDB) {
      reject(new Error("Este navegador no permite guardar copias offline."));
      return;
    }
    const request = globalThis.indexedDB.open(OFFLINE_DB_NAME, OFFLINE_DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(OFFLINE_STORE)) {
        db.createObjectStore(OFFLINE_STORE, { keyPath: "download_id" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error("No se pudo abrir el almacenamiento offline."));
    request.onblocked = () => reject(new Error("El almacenamiento offline está ocupado por otra pestaña."));
  });
}

async function withStore(mode, action) {
  const db = await openDb();
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction(OFFLINE_STORE, mode);
      const store = transaction.objectStore(OFFLINE_STORE);
      let result;
      const request = action(store);
      if (request) request.onsuccess = () => { result = request.result; };
      transaction.oncomplete = () => resolve(result);
      transaction.onerror = () => reject(transaction.error || new Error("No se pudo guardar la copia offline."));
      transaction.onabort = () => reject(transaction.error || new Error("No se pudo guardar la copia offline."));
    });
  } finally {
    db.close();
  }
}

export async function listOfflineCopies(owner = "") {
  const records = await withStore("readonly", (store) => store.getAll());
  const all = Array.isArray(records) ? records : [];
  if (!owner) return all;
  return all.filter((record) => !record.owner || record.owner === owner);
}

export function getOfflineCopy(downloadId) {
  return withStore("readonly", (store) => store.get(downloadId));
}

export async function saveOfflineCopy(download, blob, { owner = "", limit = MAX_LOCAL_OFFLINE_BYTES } = {}) {
  if (!download?.download_id) throw new Error("La descarga no tiene identificador.");
  if (!blob || !blob.size) throw new Error("La descarga llegó vacía.");
  const all = await listOfflineCopies();
  const used = localBytesOf(all.filter((record) => record.download_id !== download.download_id));
  if (!fitsOfflineBudget(used, blob.size, limit)) {
    throw new Error("No queda espacio local para guardar esta copia. Libera espacio o borra otra descarga.");
  }
  const meta = {};
  for (const field of META_FIELDS) {
    if (download[field] !== undefined) meta[field] = download[field];
  }
  const record = {
    download_id: download.download_id,
    owner,
    meta,
    blob,
    size_bytes: blob.size,
    saved_at: Date.now()
  };
  await withStore("readwrite", (store) => store.put(record));
  return record;
}

export async function deleteOfflineCopy(downloadId) {
  await withStore("readwrite", (store) => store.delete(downloadId));
}

export async function clearOfflineCopies(owner = "") {
  if (!owner) {
    await withStore("readwrite", (store) => store.clear());
    return;
  }
  const records = await listOfflineCopies(owner);
  for (const record of records) {
    await withStore("readwrite", (store) => store.delete(record.download_id));
  }
}

export async function fetchAndSaveOffline(download, {
  apiBase,
  token = "",
  owner = "",
  limit = MAX_LOCAL_OFFLINE_BYTES,
  fetchImpl = (...args) => fetch(...args)
} = {}) {
  if (!download?.stream_url) throw new Error("La descarga no tiene enlace de audio.");
  const url = /^https?:\/\//i.test(download.stream_url)
    ? download.stream_url
    : `${apiBase}${download.stream_url}`;
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetchImpl(url, { headers, credentials: "include" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "No se pudo descargar la copia offline.");
  }
  const blob = await response.blob();
  return saveOfflineCopy(download, blob, { owner, limit });
}
