// Search inside one playlist. The filter only selects tracks; it never changes
// the playlist array, so playback and queue keep the real playlist order.

export function foldSearchText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

function trackArtistText(track) {
  if (!track) return "";
  const artists = Array.isArray(track.artists)
    ? track.artists.map((artist) =>
        typeof artist === "string" ? artist : artist?.name || ""
      )
    : [];
  return [track.artist, track.artist_name, ...artists].filter(Boolean).join(" ");
}

export function playlistTrackMatches(track, query) {
  const needle = foldSearchText(query);
  if (!needle) return true;
  return [track?.title, trackArtistText(track), track?.album].some((value) =>
    foldSearchText(value).includes(needle)
  );
}

export function filterPlaylistTracks(tracks, query) {
  const list = tracks || [];
  if (!foldSearchText(query)) return [...list];
  return list.filter((track) => playlistTrackMatches(track, query));
}
