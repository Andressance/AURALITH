// Local play counts and listening-time reporting, moved out of App.svelte.

export function readPlayCounts(storage) {
  try {
    return JSON.parse(storage.getItem("auralith_play_counts") || "{}") || {};
  } catch {
    return {};
  }
}

export function createListening({
  fetchImpl = (...args) => fetch(...args),
  getBaseUrl,
  getToken,
  getCurrentTrack,
  getPlayCounts,
  setPlayCounts,
  getListenedTrack,
  setListenedTrack,
  getListenedSeconds,
  setListenedSeconds,
  getListenedAt,
  setListenedAt,
  storage
}) {
  function recordPlay(track) {
    // Remote tracks belong to another instance: they must not enter the local
    // play counts, favorites or listening history.
    if (!track?.id || track.remote || track.offline) return;
    const counts = getPlayCounts();
    const next = { ...counts, [track.id]: (counts[track.id] || 0) + 1 };
    setPlayCounts(next);
    try {
      storage.setItem("auralith_play_counts", JSON.stringify(next));
    } catch {}
  }

  function flushListening({ keepalive = false } = {}) {
    const track = getListenedTrack();
    const seconds = Math.round(getListenedSeconds());
    setListenedTrack(null);
    setListenedSeconds(0);
    setListenedAt(0);
    // Very short previews are noise, and the API rejects them anyway.
    if (!track || track.remote || track.offline || seconds < 5) return Promise.resolve();
    const headers = new Headers({ "Content-Type": "application/json" });
    const token = getToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetchImpl(`${getBaseUrl()}/api/stats/plays`, {
      method: "POST",
      headers,
      credentials: "include",
      keepalive,
      body: JSON.stringify({ track_id: track.id, seconds })
    }).catch(() => {});
  }

  // Listening time is measured from the media element, so seeks and buffering do not
  // count as minutes. One report is sent per track session.
  function trackListening(element) {
    // Listening time is reported to this instance only; a remote track counts
    // on the instance that owns it, not here.
    const currentTrack = getCurrentTrack();
    if (!currentTrack || currentTrack.remote || element.paused) return;
    const listenedTrack = getListenedTrack();
    if (!listenedTrack || listenedTrack.id !== currentTrack.id) {
      flushListening();
      setListenedTrack(currentTrack);
      setListenedSeconds(0);
      setListenedAt(element.currentTime);
      return;
    }
    const delta = element.currentTime - getListenedAt();
    setListenedAt(element.currentTime);
    if (delta > 0 && delta <= 5) setListenedSeconds(getListenedSeconds() + delta);
  }

  return { recordPlay, trackListening, flushListening };
}
