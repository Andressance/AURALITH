import assert from "node:assert/strict";
import test from "node:test";
import { addToQueue, nextQueueIndex, reorderQueue } from "./queue.js";

const track = (id) => ({ id, title: `Track ${id}`, stream_url: `/api/tracks/${id}/stream` });

test("two tracks added to an empty queue play in arrival order", () => {
  const first = track(1);
  const second = track(2);
  let queue = addToQueue([], first).queue;
  queue = addToQueue(queue, second).queue;

  assert.deepEqual(queue.map((item) => item.id), [1, 2]);
  const firstIndex = nextQueueIndex(queue, first.id);
  assert.equal(firstIndex, 1);
  assert.equal(queue[firstIndex].id, second.id);
});

test("two tracks added while another plays play in arrival order after it", () => {
  const playing = track(10);
  const first = track(1);
  const second = track(2);
  let queue = [playing];
  queue = addToQueue(queue, first, { currentTrackId: playing.id }).queue;
  queue = addToQueue(queue, second, { currentTrackId: playing.id }).queue;

  assert.deepEqual(queue.map((item) => item.id), [10, 1, 2]);
  const firstIndex = nextQueueIndex(queue, playing.id);
  assert.equal(queue[firstIndex].id, first.id);
  const secondIndex = nextQueueIndex(queue, queue[firstIndex].id);
  assert.equal(queue[secondIndex].id, second.id);
});

test("several tracks added at once keep their order", () => {
  const { queue, added } = addToQueue([], [track(1), track(2), track(3)]);
  assert.deepEqual(added.map((item) => item.id), [1, 2, 3]);
  assert.deepEqual(queue.map((item) => item.id), [1, 2, 3]);

  const playing = track(9);
  const withCurrent = addToQueue([playing], [track(4), track(5)], {
    currentTrackId: playing.id
  }).queue;
  assert.deepEqual(withCurrent.map((item) => item.id), [9, 4, 5]);
});

test("a batch queued as next keeps its arrival order after the current track", () => {
  const queue = [track(1), track(2)];
  const { queue: nextQueue } = addToQueue(queue, [track(3), track(4)], {
    currentTrackId: 1,
    front: true
  });
  assert.deepEqual(nextQueue.map((item) => item.id), [1, 3, 4, 2]);
});

test("regular queue additions skip tracks that are already queued", () => {
  const queue = [track(1), track(2)];
  const { queue: nextQueue, added } = addToQueue(queue, [track(2), track(3)]);
  assert.deepEqual(added.map((item) => item.id), [3]);
  assert.deepEqual(nextQueue.map((item) => item.id), [1, 2, 3]);
});

test("next skips shuffle candidates and wraps without shuffle", () => {
  const queue = [track(1), track(2), track(3)];
  assert.equal(nextQueueIndex(queue, 3), 0);
  assert.equal(nextQueueIndex(queue, 1), 1);
  const shuffled = nextQueueIndex(queue, 2, { shuffle: true, random: () => 0 });
  assert.equal(shuffled, 0);
});

test("drag reorder moves an upcoming track to another upcoming position", () => {
  const queue = [track(1), track(2), track(3), track(4)];
  const next = reorderQueue(queue, 4, 2, { currentTrackId: 1 });
  assert.deepEqual(next.map((item) => item.id), [1, 4, 2, 3]);
  assert.deepEqual(queue.map((item) => item.id), [1, 2, 3, 4]);
});

test("drag reorder never moves the playing track or anything before it", () => {
  const queue = [track(1), track(2), track(3)];
  assert.deepEqual(
    reorderQueue(queue, 3, 1, { currentTrackId: 2 }).map((item) => item.id),
    [1, 2, 3]
  );
  assert.deepEqual(
    reorderQueue(queue, 2, 3, { currentTrackId: 2 }).map((item) => item.id),
    [1, 2, 3]
  );
  assert.deepEqual(
    reorderQueue(queue, 99, 3, { currentTrackId: 2 }).map((item) => item.id),
    [1, 2, 3]
  );
});
