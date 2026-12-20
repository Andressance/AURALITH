import test from "node:test";
import assert from "node:assert/strict";
import {
  clearOfflineProfile,
  downloadFromLocalRecord,
  fitsOfflineBudget,
  isOfflineError,
  localBytesOf,
  MAX_LOCAL_OFFLINE_BYTES,
  mergeOfflineDownloads,
  readOfflineProfile,
  saveOfflineProfile
} from "./offlineStore.js";

test("offline budget accepts copies that fit and rejects copies over the limit", () => {
  assert.equal(fitsOfflineBudget(0, 100, 100), true);
  assert.equal(fitsOfflineBudget(60, 40, 100), true);
  assert.equal(fitsOfflineBudget(60, 41, 100), false);
  assert.equal(fitsOfflineBudget(NaN, 1, 100), true);
  assert.equal(MAX_LOCAL_OFFLINE_BYTES, 512 * 1024 * 1024);
});

test("localBytesOf sums stored sizes", () => {
  assert.equal(localBytesOf([]), 0);
  assert.equal(localBytesOf([{ size_bytes: 10 }, { size_bytes: 5 }, {}]), 15);
});

test("downloadFromLocalRecord keeps metadata and marks the local copy", () => {
  const download = downloadFromLocalRecord({
    download_id: 4,
    size_bytes: 120,
    saved_at: 99,
    meta: { title: "Tema", artist: "Ana", instance_id: "other" }
  });
  assert.equal(download.download_id, 4);
  assert.equal(download.title, "Tema");
  assert.equal(download.offline, true);
  assert.equal(download.local_copy, true);
  assert.equal(download.size_bytes, 120);
  assert.equal(download.local_size_bytes, 120);
  assert.equal(download.saved_at, 99);
});

test("mergeOfflineDownloads flags server copies that exist locally and appends local-only copies", () => {
  const server = [
    { download_id: 1, title: "Uno" },
    { download_id: 2, title: "Dos" }
  ];
  const records = [
    { download_id: 2, size_bytes: 200, saved_at: 5, meta: { title: "Dos" } },
    { download_id: 3, size_bytes: 300, saved_at: 6, meta: { title: "Tres", artist: "B" } }
  ];
  const merged = mergeOfflineDownloads(server, records);
  assert.deepEqual(merged.map((item) => item.download_id), [1, 2, 3]);
  assert.equal(merged[0].local_copy, false);
  assert.equal(merged[1].local_copy, true);
  assert.equal(merged[1].local_size_bytes, 200);
  assert.equal(merged[2].local_copy, true);
  assert.equal(merged[2].offline, true);
  assert.equal(merged[2].title, "Tres");
});

test("offline profile snapshot round-trips and clears", () => {
  const data = new Map();
  const storage = {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
    removeItem: (key) => data.delete(key)
  };
  assert.equal(readOfflineProfile(storage), null);
  saveOfflineProfile(storage, { username: "ana", display_name: "Ana", role: "guest", token: "secret" });
  const saved = readOfflineProfile(storage);
  assert.deepEqual(saved.profile, { username: "ana", display_name: "Ana", role: "guest" });
  assert.equal(JSON.stringify(saved).includes("secret"), false);
  clearOfflineProfile(storage);
  assert.equal(readOfflineProfile(storage), null);
  data.set("auralith_offline_session", "{bad");
  assert.equal(readOfflineProfile(storage), null);
});

test("isOfflineError only matches the API unreachable message", () => {
  assert.equal(isOfflineError(new Error("Unable to reach API: https://x")), true);
  assert.equal(isOfflineError(new Error("Request failed")), false);
  assert.equal(isOfflineError(null), false);
});
