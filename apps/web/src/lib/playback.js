// Pure playback and queue decisions, moved out of App.svelte so they can be
// tested without an <audio> element.

export function nextTrackIndex(queue, currentId, shuffle, random = Math.random) {
  if (!queue?.length) return -1;
  if (shuffle) {
    if (queue.length === 1) return 0;
    const currentIndex = queue.findIndex((track) => track.id === currentId);
    const candidates = queue
      .map((_, index) => index)
      .filter((index) => index !== currentIndex);
    return candidates[Math.floor(random() * candidates.length)];
  }
  const currentIndex = queue.findIndex((track) => track.id === currentId);
  return currentIndex >= 0 ? (currentIndex + 1) % queue.length : 0;
}

export function previousTrackIndex(queue, currentId) {
  if (!queue?.length) return -1;
  const currentIndex = queue.findIndex((track) => track.id === currentId);
  return currentIndex > 0 ? currentIndex - 1 : queue.length - 1;
}

export function enqueue(queue, track, { front = false, currentId = null } = {}) {
  const list = queue || [];
  if (!front && list.some((item) => item.id === track.id)) {
    return { queue: list, changed: false };
  }
  const others = list.filter((item) => item.id !== track.id);
  const currentIndex = others.findIndex((item) => item.id === currentId);
  if (front && currentIndex >= 0) others.splice(currentIndex + 1, 0, track);
  else others.push(track);
  return { queue: others, changed: true };
}

export function moveUpcomingTrack(queue, currentId, trackId, direction) {
  const list = queue || [];
  const index = list.findIndex((track) => track.id === trackId);
  const currentIndex = list.findIndex((track) => track.id === currentId);
  const firstUpcomingIndex = currentIndex >= 0 ? currentIndex + 1 : 0;
  const destination = index + direction;
  if (
    index < firstUpcomingIndex ||
    destination < firstUpcomingIndex ||
    destination >= list.length
  ) {
    return list;
  }
  const nextQueue = [...list];
  const [track] = nextQueue.splice(index, 1);
  nextQueue.splice(destination, 0, track);
  return nextQueue;
}

export function cycleLoopMode(mode) {
  return mode === "off" ? "all" : mode === "all" ? "one" : "off";
}

export function shouldAdvanceAfterEnd(queue, currentId, loopMode) {
  if (loopMode === "one") return "replay";
  if (loopMode === "all") return "next";
  const list = queue || [];
  const currentIndex = list.findIndex((track) => track.id === currentId);
  return currentIndex < list.length - 1 ? "next" : "stop";
}

export function remoteStreamEndpoint(remote) {
  if (!remote) return null;
  if (remote.public_instance_id) {
    return `/api/remote-playlists/public/${encodeURIComponent(remote.public_instance_id)}/${remote.public_playlist_id}/tracks/${remote.track_id}/stream-url`;
  }
  if (remote.playlist_id) {
    return `/api/remote-playlists/${remote.playlist_id}/tracks/${remote.track_id}/stream-url`;
  }
  if (remote.library_id) {
    return `/api/remote-library/${remote.library_id}/tracks/${remote.track_id}/stream-url`;
  }
  return `/api/remote-items/${remote.item_id}/tracks/${remote.track_id}/stream-url`;
}

// A grant expiring mid-track is normal: ask for a fresh one every time. Only a
// burst of failures (a track the source stopped sharing) stops after three, and
// a successful play resets the guard, so a long track never runs out of retries.
export function remoteRetryGuard(count, windowStart, now) {
  const windowStarts = now - windowStart > 30000;
  const attempts = windowStarts ? 0 : count;
  const start = windowStarts ? now : windowStart;
  if (attempts >= 3) return { allow: false, count: attempts, windowStart: start };
  return { allow: true, count: attempts + 1, windowStart: start };
}
