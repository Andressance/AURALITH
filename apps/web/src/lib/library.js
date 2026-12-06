// Auralith has no artist table: an artist is every track that shares a normalized
// name, so the artist page and grouped search are built from library metadata alone.

export const UNKNOWN_ARTIST = "Artista desconocido";
export const UNKNOWN_ALBUM = "Sin álbum";

function fold(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

function recordingKey(track, source = "unknown") {
  const isrc = String(track?.isrc ?? "").replace(/[^A-Z0-9]/gi, "").toUpperCase();
  if (/^[A-Z]{2}[A-Z0-9]{3}\d{7}$/.test(isrc)) return `isrc:${isrc}`;

  const title = fold(track?.title);
  const artist = fold(track?.artist);
  if (title && artist) return `name:${title}|${artist}`;

  const album = fold(track?.album);
  if (title && album) {
    return `unknown-artist:${title}|${album}|${Number(track?.duration) || 0}`;
  }
  return `${source}:${track?.id ?? `${title}|${artist}|${album}`}`;
}

export function groupFederatedTracks(localTracks, remoteMatches) {
  const groups = new Map();
  const getGroup = (track, source) => {
    const key = recordingKey(track, source);
    let group = groups.get(key);
    if (!group) {
      group = { key, track, localTrack: null, sources: [], sourceIds: new Set() };
      groups.set(key, group);
    }
    return group;
  };

  for (const track of localTracks || []) {
    const group = getGroup(track, `local:${track?.id}`);
    const sourceId = `local:${track?.id}`;
    if (!group.sourceIds.has(sourceId)) {
      group.localTrack ||= track;
      group.sources.push({
        type: "local",
        track,
        instance_name: "Esta instancia",
        latency_ms: 0,
        source_id: sourceId
      });
      group.sourceIds.add(sourceId);
    }
  }

  for (const match of remoteMatches || []) {
    const track = match?.track;
    if (!track?.id || !match?.instance_id) continue;
    const group = getGroup(track, `remote:${match.instance_id}:${track.id}`);
    const sourceId = `remote:${match.instance_id}:${track.id}`;
    if (group.sourceIds.has(sourceId)) continue;
    if (!group.localTrack && !group.sources.length) group.track = track;
    group.sources.push({
      type: "remote",
      track,
      instance_id: match.instance_id,
      instance_name: match.instance_name || match.instance_id,
      playlist_id: match.playlist_id,
      playlist_name: match.playlist_name,
      latency_ms: Number(match.latency_ms) || 0,
      can_stream: match.can_stream !== false,
      source_id: sourceId
    });
    group.sourceIds.add(sourceId);
  }

  return [...groups.values()]
    .map(({ sourceIds, ...group }) => ({
      ...group,
      sources: group.sources.sort((a, b) =>
        (a.type === "local" ? -1 : 0) - (b.type === "local" ? -1 : 0) ||
        a.latency_ms - b.latency_ms ||
        a.instance_name.localeCompare(b.instance_name, "es")
      )
    }))
    .sort((a, b) =>
      String(a.track?.title || "").localeCompare(String(b.track?.title || ""), "es")
    );
}

export function artistName(track) {
  const value = typeof track?.artist === "string" ? track.artist.trim() : "";
  return value || UNKNOWN_ARTIST;
}

export function albumName(track) {
  const value = typeof track?.album === "string" ? track.album.trim() : "";
  return value || UNKNOWN_ALBUM;
}

// "The Beatles" and "Beatles" should land on the same page.
export function artistKeyForName(name) {
  return fold(name).replace(/^the\s+/, "");
}

export function artistKey(track) {
  return artistKeyForName(artistName(track));
}

function compareAlbums(a, b) {
  return (a.year ?? 9999) - (b.year ?? 9999) || a.name.localeCompare(b.name, "es");
}

export function buildArtistIndex(tracks) {
  const artists = new Map();
  for (const track of tracks || []) {
    const key = artistKey(track);
    let artist = artists.get(key);
    if (!artist) {
      artist = { key, name: artistName(track), cover_url: null, tracks: [], albums: new Map() };
      artists.set(key, artist);
    }
    artist.tracks.push(track);
    if (!artist.cover_url && track.cover_url) artist.cover_url = track.cover_url;

    const foldedAlbum = fold(albumName(track));
    let album = artist.albums.get(foldedAlbum);
    if (!album) {
      album = {
        key: `${key}::${foldedAlbum}`,
        name: albumName(track),
        year: null,
        cover_url: null,
        tracks: []
      };
      artist.albums.set(foldedAlbum, album);
    }
    album.tracks.push(track);
    if (!album.year && track.year) album.year = track.year;
    if (!album.cover_url && track.cover_url) album.cover_url = track.cover_url;
  }
  return [...artists.values()]
    .map((artist) => ({
      ...artist,
      albums: [...artist.albums.values()].sort(compareAlbums),
      duration: artist.tracks.reduce((total, track) => total + (Number(track.duration) || 0), 0)
    }))
    .sort((a, b) => a.name.localeCompare(b.name, "es"));
}

// Accepting a prebuilt index keeps typing cheap: the caller already groups the
// library once per track change, instead of once per keystroke.
export function searchLibrary(tracks, query, prebuiltIndex = null) {
  const needle = fold(query);
  if (!needle) return { artists: [], albums: [], tracks: [] };

  const index = prebuiltIndex || buildArtistIndex(tracks);
  const matchedTracks = (tracks || []).filter((track) =>
    [track.title, track.artist, track.album, track.genre].some((value) =>
      fold(value).includes(needle)
    )
  );
  const matchedIds = new Set(matchedTracks.map((track) => track.id));
  const artists = index.filter((artist) => fold(artist.name).includes(needle));

  const albums = [];
  for (const artist of index) {
    for (const album of artist.albums) {
      if (
        fold(album.name).includes(needle) ||
        album.tracks.some((track) => matchedIds.has(track.id))
      ) {
        albums.push({ ...album, artist: artist.name, artist_key: artist.key });
      }
    }
  }
  albums.sort(
    (a, b) => a.name.localeCompare(b.name, "es") || a.artist.localeCompare(b.artist, "es")
  );
  matchedTracks.sort((a, b) =>
    String(a.title || "").localeCompare(String(b.title || ""), "es")
  );

  // Keep the results page bounded: a single letter can match the whole library.
  return {
    artists: artists.slice(0, 12),
    albums: albums.slice(0, 24),
    tracks: matchedTracks.slice(0, 100)
  };
}

export function shuffleTracks(tracks) {
  const copy = [...(tracks || [])];
  for (let index = copy.length - 1; index > 0; index -= 1) {
    const swap = Math.floor(Math.random() * (index + 1));
    [copy[index], copy[swap]] = [copy[swap], copy[index]];
  }
  return copy;
}
