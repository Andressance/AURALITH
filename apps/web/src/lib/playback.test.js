import test from "node:test";
import assert from "node:assert/strict";
import {
  cycleLoopMode,
  enqueue,
  moveUpcomingTrack,
  nextTrackIndex,
  previousTrackIndex,
  remoteRetryGuard,
  remoteStreamEndpoint,
  shouldAdvanceAfterEnd
} from "./playback.js";

const queue = [{ id: 1 }, { id: 2 }, { id: 3 }];

test("nextTrackIndex wraps around and starts at the first track when unknown", () => {
  assert.equal(nextTrackIndex(queue, 1, false), 1);
  assert.equal(nextTrackIndex(queue, 3, false), 0);
  assert.equal(nextTrackIndex(queue, 99, false), 0);
  assert.equal(nextTrackIndex([], 1, false), -1);
});

test("nextTrackIndex in shuffle never repeats the current track", () => {
  assert.equal(nextTrackIndex(queue, 2, true, () => 0.99), 2);
  assert.equal(nextTrackIndex(queue, 2, true, () => 0), 0);
  assert.equal(nextTrackIndex([{ id: 1 }], 1, true), 0);
});

test("previousTrackIndex goes back and wraps to the last track", () => {
  assert.equal(previousTrackIndex(queue, 2), 0);
  assert.equal(previousTrackIndex(queue, 1), 2);
  assert.equal(previousTrackIndex([], 1), -1);
});

test("enqueue append ignores duplicates unless it is a front insert", () => {
  const appended = enqueue(queue, { id: 2 }, { currentId: 1 });
  assert.equal(appended.changed, false);
  assert.deepEqual(appended.queue, queue);

  const added = enqueue(queue, { id: 4 }, { currentId: 1 });
  assert.equal(added.changed, true);
  assert.deepEqual(added.queue.map((track) => track.id), [1, 2, 3, 4]);
});

test("front enqueue puts the track right after the current one and moves duplicates", () => {
  const first = enqueue(queue, { id: 4 }, { front: true, currentId: 2 });
  assert.deepEqual(first.queue.map((track) => track.id), [1, 2, 4, 3]);
  const moved = enqueue(queue, { id: 3 }, { front: true, currentId: 1 });
  assert.deepEqual(moved.queue.map((track) => track.id), [1, 3, 2]);
  const noCurrent = enqueue([], { id: 5 }, { front: true, currentId: null });
  assert.deepEqual(noCurrent.queue.map((track) => track.id), [5]);
});

test("moveUpcomingTrack only moves upcoming tracks and keeps the order otherwise", () => {
  const moved = moveUpcomingTrack(queue, 1, 3, -1);
  assert.deepEqual(moved.map((track) => track.id), [1, 3, 2]);
  assert.equal(moveUpcomingTrack(queue, 1, 1, 1), queue);
  assert.equal(moveUpcomingTrack(queue, 1, 2, -1), queue);
  assert.equal(moveUpcomingTrack(queue, 1, 3, 1), queue);
  assert.deepEqual(
    moveUpcomingTrack(queue, null, 2, 1).map((track) => track.id),
    [1, 3, 2]
  );
});

test("cycleLoopMode cycles off, all, one", () => {
  assert.equal(cycleLoopMode("off"), "all");
  assert.equal(cycleLoopMode("all"), "one");
  assert.equal(cycleLoopMode("one"), "off");
});

test("shouldAdvanceAfterEnd follows the loop mode and queue edge", () => {
  assert.equal(shouldAdvanceAfterEnd(queue, 2, "off"), "next");
  assert.equal(shouldAdvanceAfterEnd(queue, 3, "off"), "stop");
  assert.equal(shouldAdvanceAfterEnd(queue, 3, "all"), "next");
  assert.equal(shouldAdvanceAfterEnd(queue, 2, "one"), "replay");
});

test("remoteStreamEndpoint picks the most specific remote source", () => {
  assert.equal(
    remoteStreamEndpoint({ public_instance_id: "a b", public_playlist_id: 2, track_id: 3 }),
    "/api/remote-playlists/public/a%20b/2/tracks/3/stream-url"
  );
  assert.equal(
    remoteStreamEndpoint({ playlist_id: 4, track_id: 5 }),
    "/api/remote-playlists/4/tracks/5/stream-url"
  );
  assert.equal(
    remoteStreamEndpoint({ library_id: 6, track_id: 7 }),
    "/api/remote-library/6/tracks/7/stream-url"
  );
  assert.equal(
    remoteStreamEndpoint({ item_id: 8, track_id: 9 }),
    "/api/remote-items/8/tracks/9/stream-url"
  );
  assert.equal(remoteStreamEndpoint(null), null);
});

test("remoteRetryGuard allows three attempts per 30 seconds then stops", () => {
  const start = 1_000_000;
  const first = remoteRetryGuard(0, 0, start);
  assert.equal(first.allow, true);
  assert.equal(first.count, 1);
  assert.equal(first.windowStart, start);

  const second = remoteRetryGuard(1, start, start + 1000);
  const third = remoteRetryGuard(second.count, second.windowStart, start + 2000);
  assert.equal(second.allow, true);
  assert.equal(third.allow, true);
  assert.equal(third.count, 3);
  assert.equal(remoteRetryGuard(3, start, start + 3000).allow, false);
  assert.equal(remoteRetryGuard(3, start, start + 31_000).allow, true);
  assert.equal(remoteRetryGuard(3, start, start + 31_000).count, 1);
});
