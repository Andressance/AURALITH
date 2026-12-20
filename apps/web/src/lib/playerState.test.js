import assert from "node:assert/strict";
import test from "node:test";
import {
  PLAYER_STATE_KEY,
  loadPlayerState,
  restoreQueue,
  sanitizePlayerState,
  savePlayerState
} from "./playerState.js";

function fakeStorage() {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key)
  };
}

const track = (id) => ({ id, title: `Track ${id}`, stream_url: `/api/tracks/${id}/stream?token=old` });

test("saves and loads the queue, position and modes", () => {
  const storage = fakeStorage();
  const saved = savePlayerState(storage, {
    queueIds: [1, 2, 3],
    currentTrackId: 2,
    position: 42.5,
    shuffle: true,
    loop: "one",
    updatedAt: 123
  });
  assert.equal(saved, true);
  assert.deepEqual(loadPlayerState(storage), {
    queueIds: [1, 2, 3],
    currentTrackId: 2,
    position: 42.5,
    shuffle: true,
    loop: "one",
    updatedAt: 123
  });
});

test("rejects a state whose current track is not in the queue", () => {
  assert.equal(
    sanitizePlayerState({ queueIds: [1, 2], currentTrackId: 9 }),
    null
  );
  assert.equal(sanitizePlayerState({ queueIds: [], currentTrackId: 1 }), null);
  assert.equal(sanitizePlayerState(null), null);
});

test("broken or hostile values fall back to safe defaults", () => {
  const clean = sanitizePlayerState({
    queueIds: [1, "x", 2, 1.5],
    currentTrackId: 1,
    position: -20,
    loop: "bogus",
    shuffle: "yes"
  });
  assert.deepEqual(clean.queueIds, [1, 2]);
  assert.equal(clean.position, 0);
  assert.equal(clean.loop, "off");
  assert.equal(clean.shuffle, true);
});

test("saving an empty state removes the stored key", () => {
  const storage = fakeStorage();
  savePlayerState(storage, { queueIds: [1], currentTrackId: 1, position: 3 });
  assert.ok(storage.getItem(PLAYER_STATE_KEY));
  savePlayerState(storage, null);
  assert.equal(storage.getItem(PLAYER_STATE_KEY), null);
  assert.equal(loadPlayerState(storage), null);
});

test("a storage that throws never breaks playback", () => {
  const broken = {
    getItem: () => { throw new Error("blocked"); },
    setItem: () => { throw new Error("quota"); },
    removeItem: () => { throw new Error("blocked"); }
  };
  assert.equal(loadPlayerState(broken), null);
  assert.equal(savePlayerState(broken, { queueIds: [1], currentTrackId: 1 }), false);
  assert.equal(savePlayerState(null, { queueIds: [1], currentTrackId: 1 }), false);
});

test("restores tracks from the library and drops ids that no longer exist", () => {
  const state = { queueIds: [1, 99, 2], currentTrackId: 2, position: 12, shuffle: false, loop: "all" };
  const restored = restoreQueue(state, [track(1), track(2), track(3)]);
  assert.deepEqual(restored.queue.map((item) => item.id), [1, 2]);
  assert.equal(restored.currentTrack.id, 2);
  assert.equal(restored.position, 12);
  assert.equal(restored.loop, "all");
});

test("restoring fails cleanly when the current track is gone", () => {
  const state = { queueIds: [99], currentTrackId: 99, position: 5 };
  assert.equal(restoreQueue(state, [track(1)]), null);
  assert.equal(restoreQueue(state, []), null);
  assert.equal(restoreQueue(null, [track(1)]), null);
});
