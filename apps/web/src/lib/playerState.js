// The player state that survives a reload: which tracks were queued, which one
// was playing, where it was and how shuffle/loop were set. Only track ids are
// stored, never signed stream URLs, so an old link can never be reused.

export const PLAYER_STATE_KEY = "auralith_player_state";
const MAX_QUEUE = 500;
const LOOP_MODES = ["off", "all", "one"];

export function sanitizePlayerState(raw) {
  if (!raw || typeof raw !== "object") return null;
  const queueIds = Array.isArray(raw.queueIds)
    ? raw.queueIds.filter((id) => Number.isInteger(id)).slice(0, MAX_QUEUE)
    : [];
  const currentTrackId = Number.isInteger(raw.currentTrackId) ? raw.currentTrackId : null;
  if (!queueIds.length || currentTrackId === null || !queueIds.includes(currentTrackId)) {
    return null;
  }
  return {
    queueIds,
    currentTrackId,
    position:
      Number.isFinite(raw.position) && raw.position >= 0 ? Number(raw.position) : 0,
    shuffle: Boolean(raw.shuffle),
    loop: LOOP_MODES.includes(raw.loop) ? raw.loop : "off",
    updatedAt: Number.isFinite(raw.updatedAt) ? Number(raw.updatedAt) : 0
  };
}

export function savePlayerState(storage, state) {
  if (!storage) return false;
  const clean = sanitizePlayerState(state);
  try {
    if (!clean) {
      storage.removeItem(PLAYER_STATE_KEY);
      return false;
    }
    storage.setItem(PLAYER_STATE_KEY, JSON.stringify(clean));
    return true;
  } catch {
    return false;
  }
}

export function loadPlayerState(storage) {
  if (!storage) return null;
  try {
    const parsed = JSON.parse(storage.getItem(PLAYER_STATE_KEY) || "null");
    return sanitizePlayerState(parsed);
  } catch {
    return null;
  }
}

// Turn the stored ids back into tracks from the library that is already loaded.
// Ids the user can no longer see are dropped instead of breaking the queue.
export function restoreQueue(state, tracks) {
  const clean = sanitizePlayerState(state);
  if (!clean) return null;
  const byId = new Map((tracks || []).map((track) => [track.id, track]));
  const queue = clean.queueIds.map((id) => byId.get(id)).filter(Boolean);
  const currentTrack = byId.get(clean.currentTrackId) || null;
  if (!currentTrack) return null;
  if (!queue.some((track) => track.id === currentTrack.id)) queue.unshift(currentTrack);
  return {
    queue,
    currentTrack,
    position: clean.position,
    shuffle: clean.shuffle,
    loop: clean.loop
  };
}
