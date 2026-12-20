import test from "node:test";
import assert from "node:assert/strict";
import { createUploads } from "./uploads.js";

function setup(overrides = {}) {
  const state = {
    uploading: false,
    progress: "",
    queue: [],
    showPicker: false,
    pendingFiles: [],
    playlistIds: [],
    newPlaylistName: "",
    error: "",
    selectedPlaylistId: null,
    genreLookup: false
  };
  const calls = [];
  const uploads = createUploads({
    api: async (path, options = {}) => {
      calls.push({ path, options });
      if (overrides.api) return overrides.api(path, options, state);
      if (path === "/api/tracks") return { id: 7, title: "Nueva", genre: "Pop" };
      return {};
    },
    apiErrorMessage: (cause) => cause.message,
    getSelectedPlaylistId: () => state.selectedPlaylistId,
    isGenreLookupEnabled: () => state.genreLookup,
    setError: (value) => { state.error = value; },
    getUploading: () => state.uploading,
    setUploading: (value) => { state.uploading = value; },
    getProgress: () => state.progress,
    setProgress: (value) => { state.progress = value; },
    getQueue: () => state.queue,
    setQueue: (value) => { state.queue = value; },
    getShowPicker: () => state.showPicker,
    setShowPicker: (value) => { state.showPicker = value; },
    getPendingFiles: () => state.pendingFiles,
    setPendingFiles: (value) => { state.pendingFiles = value; },
    getPlaylistIds: () => state.playlistIds,
    setPlaylistIds: (value) => { state.playlistIds = value; },
    getNewPlaylistName: () => state.newPlaylistName,
    setNewPlaylistName: (value) => { state.newPlaylistName = value; },
    loadTracks: async () => { calls.push({ path: "loadTracks" }); },
    refreshSelectedPlaylist: async () => { calls.push({ path: "refreshSelectedPlaylist" }); }
  });
  return { uploads, state, calls };
}

test("a single file uploads directly and finishes the queue", async () => {
  const { uploads, state, calls } = setup();
  await uploads.upload({ target: { files: [{ name: "tema.mp3" }], value: "x" } });
  assert.equal(state.uploading, false);
  assert.deepEqual(state.queue, [{ name: "tema.mp3", status: "done", detail: "Subida completada" }]);
  assert.equal(state.progress, "1 de 1 completadas");
  assert.equal(calls[0].path, "/api/tracks");
  assert.equal(calls.some((call) => call.path === "loadTracks"), true);
});

test("several files open the playlist picker and remember the files", async () => {
  const target = { files: [{ name: "a.mp3" }, { name: "b.mp3" }], value: "chosen" };
  const { uploads, state, calls } = setup();
  await uploads.upload({ target });
  assert.equal(state.showPicker, true);
  assert.equal(state.pendingFiles.length, 2);
  assert.equal(state.playlistIds.length, 0);
  assert.equal(target.value, "");
  assert.equal(calls.length, 0);
});

test("confirming the picker creates a playlist and adds the tracks to the chosen ones", async () => {
  const { uploads, state, calls } = setup();
  state.pendingFiles = [{ name: "a.mp3" }, { name: "b.mp3" }];
  state.newPlaylistName = "  Viaje  ";
  await uploads.togglePlaylist(3);
  await uploads.togglePlaylist(4);
  await uploads.togglePlaylist(3);
  assert.deepEqual(state.playlistIds, [4]);
  await uploads.confirmPlaylist();
  assert.equal(state.showPicker, false);
  assert.equal(state.newPlaylistName, "");
  assert.equal(state.pendingFiles.length, 0);
  assert.deepEqual(state.playlistIds, []);
  const created = calls.find((call) => call.path === "/api/playlists");
  assert.equal(created.options.body, JSON.stringify({ name: "Viaje", track_ids: [7, 7] }));
  const added = calls.find((call) => call.path === "/api/playlists/4/tracks");
  assert.equal(added.options.body, JSON.stringify({ track_ids: [7, 7] }));
});

test("genre lookup fills the detail or reports a lookup failure", async () => {
  const found = setup({
    api: async (path) => {
      if (path === "/api/tracks") return { id: 7, duplicate: true };
      if (path.includes("enrich-genre")) return { found: true, track: { genre: "Jazz" } };
      return {};
    }
  });
  found.state.genreLookup = true;
  await found.uploads.run([{ name: "a.mp3" }]);
  assert.match(found.state.queue[0].detail, /Ya estaba en la biblioteca · Género: Jazz/);

  const failed = setup({
    api: async (path) => {
      if (path === "/api/tracks") return { id: 7 };
      if (path.includes("enrich-genre")) throw new Error("MusicBrainz caído");
      return {};
    }
  });
  failed.state.genreLookup = true;
  await failed.uploads.run([{ name: "a.mp3" }]);
  assert.match(failed.state.queue[0].detail, /No se pudo consultar el género/);
  assert.match(failed.state.error, /MusicBrainz caído/);
});

test("a failed upload marks the item and keeps going with the next file", async () => {
  let attempts = 0;
  const { uploads, state } = setup({
    api: async (path) => {
      if (path !== "/api/tracks") return {};
      attempts += 1;
      if (attempts === 1) throw new Error("formato rechazado");
      return { id: 9 };
    }
  });
  await uploads.run([{ name: "bad.mp3" }, { name: "good.mp3" }]);
  assert.equal(state.uploading, false);
  assert.equal(state.queue[0].status, "error");
  assert.equal(state.queue[0].detail, "formato rechazado");
  assert.equal(state.queue[1].status, "done");
  assert.match(state.error, /no se pudieron subir/);
});

test("uploads into the open playlist and refreshes it afterwards", async () => {
  const { uploads, state, calls } = setup();
  state.selectedPlaylistId = 5;
  await uploads.run([{ name: "a.mp3" }]);
  assert.equal(calls.some((call) => call.path === "/api/playlists/5/tracks/7"), true);
  assert.equal(calls.some((call) => call.path === "refreshSelectedPlaylist"), true);
});

test("closing the picker drops the pending files", async () => {
  const { uploads, state, calls } = setup();
  state.showPicker = true;
  state.pendingFiles = [{ name: "a.mp3" }];
  uploads.closePicker();
  assert.equal(state.showPicker, false);
  assert.deepEqual(state.pendingFiles, []);
  assert.equal(calls.length, 0);
});
