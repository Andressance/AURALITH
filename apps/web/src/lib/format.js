export const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

export function text(value, fallback = "") {
  return typeof value === "string" ? value : fallback;
}

export function assetUrl(path) {
  if (!path) return "";
  if (path.startsWith("http")) return path;
  return `${API_BASE}${path}`;
}

export function titleInitial(title) {
  const value = text(title).trim();
  return value ? value.slice(0, 1).toUpperCase() : "♫";
}

export function hideBrokenImage(event) {
  event.currentTarget.style.display = "none";
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds)) return "0:00";
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${Math.floor(seconds % 60).toString().padStart(2, "0")}`;
}

// The API answers in English and its `detail` is part of that contract, so the
// failures the UI shows are translated here, next to the components that read
// them. Known reasons get a sentence of their own; anything else is passed
// through so a new failure is still visible instead of swallowed. Used by the
// remote sections and by the share panels, local and remote.
export const REMOTE_ERROR_TEXT = {
  "That playlist is no longer shared with you": "Esa playlist ya no se comparte contigo.",
  "That library is no longer shared with you": "Esa biblioteca ya no se comparte contigo.",
  "That instance is no longer paired": "Esa instancia ya no está emparejada.",
  "That instance is not paired with this one": "Esa instancia no está emparejada con la tuya.",
  "That instance cannot browse remote libraries yet":
    "Esa instancia todavía no permite ver bibliotecas remotas.",
  "That instance refused the library": "Esa instancia rechazó la biblioteca.",
  "That instance refused the refresh": "Esa instancia rechazó la actualización.",
  "That instance answered an unusable response": "Esa instancia respondió algo ilegible.",
  "User not found on that instance": "Ese usuario no existe en esa instancia.",
  "User not found": "Ese usuario no existe.",
  "Username is required": "Escribe un nombre de usuario.",
  "You already own this playlist": "Esta playlist ya es tuya.",
  "Friendship unavailable": "No puedes compartir con esa cuenta.",
  "Only friends can be added here": "Solo puedes añadir amigos.",
  "Share not found": "Ese acceso ya no existe.",
  "Playlist not found": "Esa playlist ya no existe.",
  "Use usuario@instancia": "Escribe el amigo como usuario@instancia.",
  "Only remote friends can receive a playlist":
    "Solo puedes compartir con amigos de otras instancias.",
  "That instance refused the playlist": "Esa instancia rechazó la playlist.",
  "Remote share not found": "Ese acceso ya no existe.",
  "Remote playlist not found": "Esa playlist remota ya no está en tu lista.",
  "Remote library not found": "Esa biblioteca remota ya no está en tu lista.",
  "VITE_API_URL is not configured in Vercel": "La dirección de la API no está configurada.",
  "Request failed": "La solicitud falló.",
};

export function apiErrorMessage(cause) {
  const message = String(cause?.message ?? "").trim();
  if (REMOTE_ERROR_TEXT[message]) return REMOTE_ERROR_TEXT[message];
  const unreachable = message.match(/^Could not reach that instance:\s*(.*)$/);
  if (unreachable) return `No se pudo contactar con esa instancia: ${unreachable[1]}`;
  const offline = message.match(/^Unable to reach API:\s*(.*)$/);
  if (offline) return `No se pudo contactar con el servidor: ${offline[1]}`;
  return message || "No se pudo completar la operación.";
}
