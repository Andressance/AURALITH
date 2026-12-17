// The playback queue is FIFO: tracks play in the order they were added.
// "Play next" (front) only moves a track ahead of the rest, but a batch added
// together still keeps its arrival order. The queue never changes the caller's
// array.

function toTrackList(tracks) {
  const list = Array.isArray(tracks) ? tracks : [tracks];
  return list.filter((track) => track && track.id != null);
}

export function addToQueue(queue, tracks, { currentTrackId = null, front = false } = {}) {
  const incoming = toTrackList(tracks);
  if (!incoming.length) return { queue: [...queue], added: [] };

  const nextQueue = [...queue];
  const added = [];
  for (const track of incoming) {
    if (added.some((item) => item.id === track.id)) continue;
    const index = nextQueue.findIndex((item) => item.id === track.id);
    if (!front && index >= 0) continue;
    if (index >= 0) nextQueue.splice(index, 1);
    added.push(track);
  }
  if (!added.length) return { queue: nextQueue, added };

  if (front) {
    const currentIndex = nextQueue.findIndex((item) => item.id === currentTrackId);
    if (currentIndex >= 0) {
      nextQueue.splice(currentIndex + 1, 0, ...added);
      return { queue: nextQueue, added };
    }
  }
  nextQueue.push(...added);
  return { queue: nextQueue, added };
}

export function nextQueueIndex(queue, currentTrackId, { shuffle = false, random = Math.random } = {}) {
  if (!queue.length) return -1;
  const currentIndex = queue.findIndex((track) => track.id === currentTrackId);
  if (shuffle) {
    if (queue.length === 1) return 0;
    const candidates = queue
      .map((_, index) => index)
      .filter((index) => index !== currentIndex);
    return candidates[Math.floor(random() * candidates.length)];
  }
  return currentIndex >= 0 ? (currentIndex + 1) % queue.length : 0;
}
