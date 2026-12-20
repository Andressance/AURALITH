import test from "node:test";
import assert from "node:assert/strict";
import { createPlaylists } from "./playlists.js";

function setup(api) {
  const state = {
    csvName: "Mi lista",
    csvImporting: false,
    csvReport: null,
    error: "",
    selected: null,
    remotePlaylists: [],
    remoteDetail: null,
    remoteStatus: "",
    publicInstances: [],
    publicInstanceId: "",
    publicPlaylists: [],
    publicTotal: 0,
    publicStatus: "",
    publicBusy: false,
    playlistsLoaded: 0
  };
  const calls = [];
  const playlists = createPlaylists({
    api: async (path, options = {}) => {
      calls.push({ path, options });
      return api ? api(path, options, state) : {};
    },
    apiErrorMessage: (cause) => `ES: ${cause.message}`,
    loadPlaylists: async () => {
      calls.push({ path: "loadPlaylists" });
      state.playlistsLoaded += 1;
    },
    getCsvName: () => state.csvName,
    setCsvName: (value) => { state.csvName = value; },
    setCsvImporting: (value) => { state.csvImporting = value; },
    getCsvReport: () => state.csvReport,
    setCsvReport: (value) => { state.csvReport = value; },
    setError: (value) => { state.error = value; },
    getSelectedPlaylist: () => state.selected,
    setSelectedPlaylist: (value) => { state.selected = value; },
    setRemotePlaylists: (value) => { state.remotePlaylists = value; },
    setRemotePlaylistDetail: (value) => { state.remoteDetail = value; },
    setRemoteStatus: (value) => { state.remoteStatus = value; },
    setPublicInstances: (value) => { state.publicInstances = value; },
    getPublicInstanceId: () => state.publicInstanceId,
    setPublicInstanceId: (value) => { state.publicInstanceId = value; },
    getPublicPlaylists: () => state.publicPlaylists,
    setPublicPlaylists: (value) => { state.publicPlaylists = value; },
    setPublicTotal: (value) => { state.publicTotal = value; },
    setPublicStatus: (value) => { state.publicStatus = value; },
    setPublicBusy: (value) => { state.publicBusy = value; }
  });
  return { playlists, state, calls };
}

test("CSV import sends the file and name, resets the form and reloads", async () => {
  const { playlists, state, calls } = setup(async () => ({ playlist_id: 4, results: [] }));
  let reset = 0;
  const formElement = {
    querySelector: () => ({ files: [{ name: "lista.csv" }] }),
    reset: () => { reset += 1; }
  };
  await playlists.importCsv({ preventDefault() {}, currentTarget: formElement });
  assert.equal(state.csvImporting, false);
  assert.equal(state.csvName, "");
  assert.equal(reset, 1);
  assert.equal(state.playlistsLoaded, 1);
  assert.equal(calls[0].path, "/api/playlists/import/csv");
  assert.equal(calls[0].options.method, "POST");
});

test("CSV import without a file does nothing", async () => {
  const { playlists, state, calls } = setup();
  await playlists.importCsv({
    preventDefault() {},
    currentTarget: { querySelector: () => ({ files: [] }) }
  });
  assert.equal(calls.length, 0);
  assert.equal(state.csvImporting, false);
});

test("CSV import failure keeps the message in error", async () => {
  const { playlists, state } = setup(async () => { throw new Error("csv roto"); });
  await playlists.importCsv({
    preventDefault() {},
    currentTarget: { querySelector: () => ({ files: [{}] }), reset() {} }
  });
  assert.equal(state.error, "csv roto");
  assert.equal(state.csvImporting, false);
});

test("confirming a CSV candidate marks only that row", async () => {
  const { playlists, state } = setup(async () => ({}));
  state.csvReport = {
    playlist_id: 4,
    results: [
      { row: 1, candidate: { id: 8 }, confirmed: false },
      { row: 2, candidate: null, confirmed: false }
    ]
  };
  await playlists.confirmImportCandidate(state.csvReport.results[0]);
  assert.equal(state.csvReport.results[0].confirmed, true);
  assert.equal(state.csvReport.results[1].confirmed, false);
  await playlists.confirmImportCandidate(state.csvReport.results[0]);
});

test("public instances load and keep the selected instance", async () => {
  const { playlists, state, calls } = setup(async (path) => {
    if (path === "/api/remote-playlists/public/instances") {
      return [{ instance_id: "a" }, { instance_id: "b" }];
    }
    return { total: 2, playlists: [{ playlist_id: 1 }] };
  });
  await playlists.loadPublicInstances();
  assert.equal(state.publicInstanceId, "a");
  assert.equal(state.publicPlaylists.length, 1);
  assert.equal(state.publicTotal, 2);
  assert.equal(state.publicBusy, false);
  assert.match(calls[1].path, /instance_id=a/);
});

test("load more appends to the public list and reports busy", async () => {
  const { playlists, state } = setup(async () => ({
    total: 3,
    playlists: [{ playlist_id: 3 }]
  }));
  state.publicInstanceId = "a";
  state.publicPlaylists = [{ playlist_id: 1 }, { playlist_id: 2 }];
  await playlists.loadMorePublicPlaylists();
  assert.deepEqual(state.publicPlaylists.map((item) => item.playlist_id), [1, 2, 3]);
  assert.equal(state.publicBusy, false);
});

test("addPublicPlaylist subscribes and refreshes both lists", async () => {
  const { playlists, calls } = setup(async (path) => {
    if (path === "/api/remote-playlists") return [{ id: 1 }];
    return { total: 0, playlists: [] };
  });
  await playlists.addPublicPlaylist("a", { playlist_id: 9 });
  assert.equal(calls[0].path, "/api/remote-playlists/public");
  assert.equal(calls[0].options.body, JSON.stringify({ instance_id: "a", playlist_id: 9 }));
  assert.equal(calls.some((call) => call.path === "/api/remote-playlists"), true);
  assert.match(calls[2].path, /instance_id=a/);
});

test("visibility toggles the current playlist and updates the open one", async () => {
  const { playlists, state } = setup(async () => ({}));
  state.selected = { id: 5, visibility: "private" };
  await playlists.setVisibility(state.selected);
  assert.equal(state.selected.visibility, "public");
  assert.equal(state.playlistsLoaded, 1);

  state.selected = { id: 5, allow_downloads: false };
  await playlists.setDownloads(state.selected);
  assert.equal(state.selected.allow_downloads, true);
});

test("refreshing a revoked remote playlist keeps the error after reload", async () => {
  let remoteCalls = 0;
  const { playlists, state } = setup(async (path) => {
    if (path.endsWith("/refresh")) throw new Error("That playlist is no longer shared with you");
    if (path === "/api/remote-playlists") {
      remoteCalls += 1;
      return [];
    }
    return [];
  });
  await playlists.refreshRemotePlaylist({ id: 2 });
  assert.equal(remoteCalls, 1);
  assert.equal(state.remoteDetail, null);
  assert.equal(state.remoteStatus, "ES: That playlist is no longer shared with you");
});

test("forget remote playlist deletes and clears the detail", async () => {
  const { playlists, state, calls } = setup(async (path) => {
    if (path === "/api/remote-playlists") return [];
    return {};
  });
  state.remoteDetail = { id: 2 };
  await playlists.forgetRemotePlaylist({ id: 2 });
  assert.equal(state.remoteDetail, null);
  assert.equal(calls[0].path, "/api/remote-playlists/2");
  assert.equal(calls[0].options.method, "DELETE");
});

test("remote share calls use the expected methods and bodies", async () => {
  const { playlists, calls } = setup(async () => ({}));
  await playlists.shareWithRemote({ id: 1 }, "ana@b.example");
  assert.equal(calls[0].path, "/api/playlists/1/remote-shares");
  assert.equal(calls[0].options.body, JSON.stringify({ handle: "ana@b.example" }));
  await playlists.toggleRemoteDownloads({ id: 1 }, 4, true);
  assert.equal(calls[1].path, "/api/playlists/1/remote-shares/4");
  assert.equal(calls[1].options.method, "PATCH");
  await playlists.revokeRemoteShare({ id: 1 }, 4);
  assert.equal(calls[2].options.method, "DELETE");
});

test("toggleLibrary removes or adds and refreshes the selected playlist", async () => {
  const { playlists, state, calls } = setup(async (path) => {
    if (path === "/api/playlists/5") return { id: 5, tracks: [] };
    return {};
  });
  state.selected = { id: 5, saved: true };
  await playlists.toggleLibrary(state.selected);
  assert.equal(calls[0].options.method, "DELETE");
  assert.deepEqual(state.selected, { id: 5, tracks: [] });
});
