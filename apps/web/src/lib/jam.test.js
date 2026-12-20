import test from "node:test";
import assert from "node:assert/strict";
import { createJam } from "./jam.js";

function setup(api, overrides = {}) {
  const state = {
    jamCode: "",
    joinCode: "",
    jamState: null,
    remoteJamId: null,
    remoteJamPlaylistId: null,
    remoteJamPlaylistTracks: [],
    remoteJams: [],
    remotePlaylists: [],
    invitePlaylistId: "",
    inviteFriendKey: "",
    inviteStatus: "",
    jamError: "",
    currentTrack: null,
    remoteFriends: [],
    jamRemoteFriends: []
  };
  const calls = [];
  const store = new Map();
  const events = { applied: [], paused: 0, loadedRemoteJams: 0, closed: 0 };
  const sockets = [];
  let intervals = [];
  let cleared = [];
  const jam = createJam({
    api: async (path, options = {}) => {
      calls.push({ path, options });
      return api ? api(path, options, state) : {};
    },
    apiErrorMessage: (cause) => `ES: ${cause.message}`,
    getBaseUrl: () => "https://auralith.example",
    getToken: () => "token-1",
    storage: {
      getItem: (key) => store.has(key) ? store.get(key) : null,
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: (key) => store.delete(key)
    },
    getJamCode: () => state.jamCode,
    setJamCode: (value) => { state.jamCode = value; },
    getJoinCode: () => state.joinCode,
    setJoinCode: (value) => { state.joinCode = value; },
    getJamState: () => state.jamState,
    setJamState: (value) => { state.jamState = value; },
    getRemoteJamId: () => state.remoteJamId,
    setRemoteJamId: (value) => { state.remoteJamId = value; },
    getRemoteJamPlaylistId: () => state.remoteJamPlaylistId,
    setRemoteJamPlaylistId: (value) => { state.remoteJamPlaylistId = value; },
    setRemoteJamPlaylistTracks: (value) => { state.remoteJamPlaylistTracks = value; },
    getRemoteJams: () => state.remoteJams,
    getRemotePlaylists: () => state.remotePlaylists,
    getInvitePlaylistId: () => state.invitePlaylistId,
    getInviteFriendKey: () => state.inviteFriendKey,
    setInviteFriendKey: (value) => { state.inviteFriendKey = value; },
    setInviteStatus: (value) => { state.inviteStatus = value; },
    getJamRemoteFriends: () => state.remoteFriends,
    getCurrentTrack: () => state.currentTrack,
    setJamError: (value) => { state.jamError = value; },
    applyPlayback: async (value) => { events.applied.push(value); },
    pauseAudio: () => { events.paused += 1; },
    loadRemoteJams: async () => { events.loadedRemoteJams += 1; },
    webSocketFactory: (url) => {
      const socket = {
        url,
        sent: [],
        onopen: null,
        onmessage: null,
        onclose: null,
        send(data) { this.sent.push(data); },
        close() { events.closed += 1; }
      };
      sockets.push(socket);
      return socket;
    },
    setIntervalImpl: (fn, ms) => {
      const handle = { fn, ms };
      intervals.push(handle);
      return handle;
    },
    clearIntervalImpl: (handle) => { cleared.push(handle); },
    ...overrides
  });
  return { jam, state, calls, store, events, sockets, intervals, cleared };
}

test("create stores the code, connects the socket and sends the token", async () => {
  const { jam, state, calls, store, sockets } = setup(async () => ({
    code: "ABC123",
    state: { code: "ABC123", participants: [] }
  }));
  await jam.create();
  assert.equal(state.jamCode, "ABC123");
  assert.equal(store.get("auralith_jam"), "ABC123");
  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url, "wss://auralith.example/ws/jam/ABC123");
  sockets[0].onopen();
  assert.equal(sockets[0].sent[0], JSON.stringify({ token: "token-1" }));
  assert.equal(calls[0].path, "/api/jams");
});

test("socket messages update state, merge participants and handle ended", async () => {
  const { jam, state, events, sockets, store } = setup(async () => ({ code: "ABC", state: {} }));
  store.set("auralith_jam", "ABC");
  await jam.create();
  const socket = sockets.at(-1);
  socket.onmessage({ data: JSON.stringify({ type: "state", state: { code: "ABC", position: 3 } }) });
  assert.equal(state.jamState.position, 3);
  assert.equal(events.applied.length, 1);
  socket.onmessage({ data: JSON.stringify({ type: "participants", participants: ["a"] }) });
  assert.deepEqual(state.jamState.participants, ["a"]);
  assert.equal(state.jamState.position, 3);
  socket.onmessage({ data: "not json" });
  socket.onmessage({ data: JSON.stringify({ type: "ended" }) });
  assert.equal(state.jamCode, "");
  assert.equal(state.jamState, null);
  assert.equal(state.jamError, "El anfitrión terminó el jam");
  assert.equal(store.has("auralith_jam"), false);
});

test("join uppercases the code, clears the input and applies playback", async () => {
  const { jam, state, calls, events } = setup(async () => ({
    code: "XYZ",
    state: { code: "XYZ", is_playing: true }
  }));
  state.joinCode = " xyz ";
  await jam.join();
  assert.equal(calls[0].path, "/api/jams/join");
  assert.equal(calls[0].options.body, JSON.stringify({ code: "XYZ" }));
  assert.equal(state.joinCode, "");
  assert.equal(state.jamCode, "XYZ");
  assert.equal(events.applied.length, 1);
});

test("join with an empty code does not call the API", async () => {
  const { jam, state, calls } = setup();
  state.joinCode = "   ";
  await jam.join();
  assert.equal(calls.length, 0);
});

test("resume restores a local jam from storage", async () => {
  const { jam, state, store, sockets } = setup(async () => ({
    code: "OLD",
    state: { code: "OLD" }
  }));
  store.set("auralith_jam", "OLD");
  await jam.resume();
  assert.equal(state.jamCode, "OLD");
  assert.equal(sockets.length, 1);
});

test("resume clears storage when the local jam is gone", async () => {
  const { jam, state, store } = setup(async () => { throw new Error("not found"); });
  store.set("auralith_jam", "OLD");
  await jam.resume();
  assert.equal(store.has("auralith_jam"), false);
  assert.equal(state.jamCode, "");
});

test("resume of a remote jam loads its playlist and starts the poller", async () => {
  const { jam, state, store, intervals, events } = setup(async (path) => {
    if (path === "/api/remote-jams/9/state") {
      return { state: { code: "R9", playlist_id: 4, current_track: null } };
    }
    if (path === "/api/remote-playlists/4") return { tracks: [{ id: 1 }] };
    return {};
  });
  store.set("auralith_remote_jam", "9");
  state.remoteJams = [{ id: 9, code: "R9", playlist_id: 4 }];
  await jam.resume();
  assert.equal(state.remoteJamId, 9);
  assert.equal(state.remoteJamPlaylistId, 4);
  assert.deepEqual(state.remoteJamPlaylistTracks, [{ id: 1 }]);
  assert.equal(state.jamCode, "R9");
  assert.equal(intervals.length, 1);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(events.applied.length, 1);
});

test("remote refresh builds a granted track once and reuses it while current", async () => {
  const { jam, state, calls, events } = setup(async (path) => {
    if (path.endsWith("/state")) {
      return {
        state: {
          code: "R1",
          playlist_name: "Sala",
          is_playing: true,
          current_track: { id: 55, title: "Tema" }
        }
      };
    }
    if (path.includes("/stream-url")) return { stream_url: "/api/stream/55?sig=1" };
    return {};
  });
  state.jamCode = "R1";
  state.remoteJamId = 3;
  state.remoteJamPlaylistId = 4;
  state.remotePlaylists = [{ id: 4, name: "Remota" }];
  jam.connectSocket();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const stateMessage = events.applied[0];
  assert.equal(stateMessage.current_track.id, "remote-jam:3:55");
  assert.equal(stateMessage.current_track.stream_url, "/api/stream/55?sig=1");
  assert.equal(stateMessage.current_track.remote.playlist_name, "Remota");
  assert.equal(calls.some((call) => call.path.includes("/stream-url")), true);

  state.currentTrack = stateMessage.current_track;
  jam.connectSocket();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const second = events.applied[1];
  assert.equal(second.current_track.id, "remote-jam:3:55");
  assert.equal(second.current_track.stream_url, "/api/stream/55?sig=1");
  const streamCalls = calls.filter((call) => call.path.includes("/stream-url"));
  assert.equal(streamCalls.length, 1);
});

test("remote refresh leaves the jam when the server says it is no longer shared", async () => {
  const { jam, state, events } = setup(async () => {
    throw new Error("That playlist is no longer shared");
  });
  state.jamCode = "R1";
  state.remoteJamId = 3;
  state.remoteJamPlaylistId = 4;
  state.jamState = { code: "R1" };
  jam.connectSocket();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(state.remoteJamId, null);
  assert.equal(state.jamCode, "");
  assert.equal(events.paused, 1);
  assert.equal(events.loadedRemoteJams, 1);
  assert.match(state.jamError, /ES: That playlist/);
});

test("leave remote jams calls the API, reloads the list and pauses audio", async () => {
  const { jam, state, calls, events, store } = setup(async () => ({}));
  state.jamCode = "R1";
  state.remoteJamId = 3;
  state.jamState = { code: "R1" };
  store.set("auralith_remote_jam", "3");
  await jam.leave();
  assert.equal(calls[0].path, "/api/remote-jams/3/leave");
  assert.equal(events.loadedRemoteJams, 1);
  assert.equal(events.paused, 1);
  assert.equal(state.remoteJamId, null);
  assert.equal(state.jamState, null);
  assert.equal(store.has("auralith_remote_jam"), false);
});

test("control rewrites expected_track_id for remote jams", async () => {
  const { jam, state, calls } = setup(async () => ({}));
  state.jamCode = "R1";
  state.remoteJamId = 3;
  state.currentTrack = { remote: { remote_jam_id: 3, source_track_id: 55 } };
  await jam.control("next", { expected_track_id: "remote-jam:3:55" });
  assert.equal(calls[0].path, "/api/remote-jams/3/control");
  assert.equal(
    JSON.parse(calls[0].options.body).expected_track_id,
    55
  );
});

test("queue controls use local or remote endpoints and return success", async () => {
  const { jam, state, calls } = setup(async () => ({}));
  state.jamCode = "ABC";
  assert.equal(await jam.queueTrack({ id: 7 }, true), true);
  assert.equal(calls[0].path, "/api/jams/ABC/queue");
  assert.equal(calls[0].options.body, JSON.stringify({ track_id: 7, front: true }));
  await jam.moveQueueItem({ id: 8 }, -1);
  assert.equal(calls[1].path, "/api/jams/ABC/queue/8/move");
  await jam.removeQueueItem({ id: 8 });
  assert.equal(calls[2].path, "/api/jams/ABC/queue/8");
  assert.equal(calls[2].options.method, "DELETE");

  state.remoteJamId = 2;
  await jam.queueTrack({ id: 7 }, false);
  assert.equal(calls[3].path, "/api/remote-jams/2/control");
  assert.equal(calls[3].options.body, JSON.stringify({ action: "queue", track_id: 7, front: false }));
  await jam.moveQueueItem({ id: 8 }, 1);
  assert.equal(calls[4].options.body, JSON.stringify({ action: "move", item_id: 8, direction: 1 }));
  await jam.removeQueueItem({ id: 8 });
  assert.equal(calls[5].options.body, JSON.stringify({ action: "remove", item_id: 8 }));
});

test("queueTrack returns false and records the error when the API fails", async () => {
  const { jam, state } = setup(async () => { throw new Error("sala cerrada"); });
  state.jamCode = "ABC";
  assert.equal(await jam.queueTrack({ id: 7 }), false);
  assert.equal(state.jamError, "sala cerrada");
});

test("inviteRemote sends the federated invite and clears the friend key", async () => {
  const { jam, state, calls } = setup(async () => ({}));
  state.jamCode = "ABC";
  state.invitePlaylistId = "4";
  state.inviteFriendKey = "inst|key";
  state.remoteFriends = [{ instance_id: "inst", key: "key", display_name: "Ana" }];
  await jam.inviteRemote();
  assert.equal(calls[0].path, "/api/jams/ABC/federate");
  assert.equal(
    calls[0].options.body,
    JSON.stringify({ instance_id: "inst", remote_key: "key", playlist_id: 4 })
  );
  assert.match(state.inviteStatus, /Invitación enviada a Ana/);
  assert.equal(state.inviteFriendKey, "");
});

test("end on a local jam posts the end and leaves", async () => {
  const { jam, state, calls } = setup(async (path) => path === "/api/remote-jams" ? [] : {});
  state.jamCode = "ABC";
  state.jamState = { code: "ABC" };
  await jam.end();
  assert.equal(calls[0].path, "/api/jams/ABC/end");
  assert.equal(state.jamCode, "");
});
