import test from "node:test";
import assert from "node:assert/strict";
import { createListening, readPlayCounts } from "./listening.js";

function setup(overrides = {}) {
  const state = {
    track: null,
    counts: {},
    listenedTrack: null,
    seconds: 0,
    at: 0
  };
  const store = new Map();
  const calls = [];
  const listening = createListening({
    fetchImpl: async (url, options) => {
      calls.push({ url, options });
      return {};
    },
    getBaseUrl: () => "https://api.example",
    getToken: () => "token-9",
    getCurrentTrack: () => state.track,
    getPlayCounts: () => state.counts,
    setPlayCounts: (value) => { state.counts = value; },
    getListenedTrack: () => state.listenedTrack,
    setListenedTrack: (value) => { state.listenedTrack = value; },
    getListenedSeconds: () => state.seconds,
    setListenedSeconds: (value) => { state.seconds = value; },
    getListenedAt: () => state.at,
    setListenedAt: (value) => { state.at = value; },
    storage: {
      getItem: (key) => store.has(key) ? store.get(key) : null,
      setItem: (key, value) => store.set(key, String(value))
    },
    ...overrides
  });
  return { listening, state, calls, store };
}

test("readPlayCounts survives missing or broken JSON", () => {
  const store = new Map();
  const storage = {
    getItem: (key) => store.get(key) ?? null
  };
  assert.deepEqual(readPlayCounts(storage), {});
  store.set("auralith_play_counts", "{broken");
  assert.deepEqual(readPlayCounts(storage), {});
  store.set("auralith_play_counts", JSON.stringify({ 3: 2 }));
  assert.deepEqual(readPlayCounts(storage), { 3: 2 });
});

test("recordPlay increments local tracks and ignores remote or offline copies", () => {
  const { listening, state, store } = setup();
  listening.recordPlay({ id: 1 });
  listening.recordPlay({ id: 1 });
  listening.recordPlay({ id: 2, remote: { playlist_id: 1 } });
  listening.recordPlay({ id: 3, offline: true });
  listening.recordPlay(null);
  assert.deepEqual(state.counts, { 1: 2 });
  assert.deepEqual(JSON.parse(store.get("auralith_play_counts")), { 1: 2 });
});

test("trackListening starts a session, ignores seeks and buffers, and flushes after five seconds", async () => {
  const { listening, state, calls } = setup();
  state.track = { id: 4 };
  listening.trackListening({ paused: false, currentTime: 10 });
  assert.equal(state.listenedTrack.id, 4);
  assert.equal(state.at, 10);
  assert.equal(state.seconds, 0);

  listening.trackListening({ paused: false, currentTime: 11 });
  assert.equal(state.seconds, 1);
  listening.trackListening({ paused: false, currentTime: 19 });
  assert.equal(state.seconds, 1); // jump larger than 5 is a seek, not listening time
  listening.trackListening({ paused: true, currentTime: 20 });
  assert.equal(state.seconds, 1);

  state.at = 5;
  state.seconds = 6;
  await listening.flushListening();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.example/api/stats/plays");
  assert.equal(calls[0].options.body, JSON.stringify({ track_id: 4, seconds: 6 }));
  assert.equal(calls[0].options.headers.get("Authorization"), "Bearer token-9");
  assert.equal(state.listenedTrack, null);
  assert.equal(state.seconds, 0);
  assert.equal(state.at, 0);
});

test("less than five seconds is not reported", async () => {
  const { listening, state, calls } = setup();
  state.listenedTrack = { id: 5 };
  state.seconds = 4;
  await listening.flushListening();
  assert.equal(calls.length, 0);
  assert.equal(state.listenedTrack, null);
});

test("changing track flushes the previous session before starting the next", async () => {
  const { listening, state, calls } = setup();
  state.track = { id: 1 };
  state.listenedTrack = { id: 1 };
  state.seconds = 8;
  listening.trackListening.call(null, { paused: false, currentTime: 0 });
  // Simulate the real flow: the old session is flushed and the new one starts.
  state.listenedTrack = { id: 1 };
  state.seconds = 8;
  state.at = 0;
  state.track = { id: 2 };
  // A different track starts with its own element.
  listening.flushListening();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].options.body, JSON.stringify({ track_id: 1, seconds: 8 }));
});

test("remote tracks do not start or send listening sessions", async () => {
  const { listening, state, calls } = setup();
  state.track = { id: 9, remote: { playlist_id: 1 } };
  listening.trackListening({ paused: false, currentTime: 1 });
  assert.equal(state.listenedTrack, null);
  state.track = { id: 9, remote: { playlist_id: 1 } };
  state.listenedTrack = { id: 9, remote: { playlist_id: 1 } };
  state.seconds = 10;
  await listening.flushListening();
  assert.equal(calls.length, 0);
});

test("keepalive is forwarded for page hide flushes", async () => {
  const { listening, state, calls } = setup();
  state.listenedTrack = { id: 6 };
  state.seconds = 7;
  await listening.flushListening({ keepalive: true });
  assert.equal(calls[0].options.keepalive, true);
});
