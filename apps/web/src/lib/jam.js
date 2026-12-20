// Jam sessions: socket or remote polling, join/leave/resume and queue controls.
// App.svelte keeps the reactive values shown by JamPage and passes callbacks
// for playback and for reloading the remote jam list.

export function createJam({
  api,
  apiErrorMessage,
  getBaseUrl,
  getToken,
  storage = globalThis.localStorage,
  getJamCode,
  setJamCode,
  getJoinCode,
  setJoinCode,
  getJamState,
  setJamState,
  getRemoteJamId,
  setRemoteJamId,
  getRemoteJamPlaylistId,
  setRemoteJamPlaylistId,
  setRemoteJamPlaylistTracks,
  getRemoteJams,
  getRemotePlaylists,
  getInvitePlaylistId,
  getInviteFriendKey,
  setInviteFriendKey,
  setInviteStatus,
  getJamRemoteFriends,
  getCurrentTrack,
  setJamError,
  applyPlayback,
  pauseAudio,
  loadRemoteJams,
  webSocketFactory = (url) => new WebSocket(url),
  setIntervalImpl = (fn, ms) => setInterval(fn, ms),
  clearIntervalImpl = (handle) => clearInterval(handle)
}) {
  let socket = null;
  let poller = null;
  let polling = false;

  function closeSocket() {
    if (socket) {
      socket.onclose = null;
      socket.close();
      socket = null;
    }
    if (poller) {
      clearIntervalImpl(poller);
      poller = null;
    }
  }

  function leaveLocal() {
    closeSocket();
    storage.removeItem("auralith_jam");
    storage.removeItem("auralith_remote_jam");
    setJamCode("");
    setJamState(null);
    setRemoteJamId(null);
    setRemoteJamPlaylistId(null);
    setRemoteJamPlaylistTracks([]);
  }

  async function refreshRemote() {
    const remoteJamId = getRemoteJamId();
    if (!remoteJamId || polling) return;
    polling = true;
    try {
      const result = await api(`/api/remote-jams/${remoteJamId}/state`);
      const state = result.state;
      const remoteJamPlaylistId = getRemoteJamPlaylistId();
      const currentTrack = getCurrentTrack();
      const remotePlaylist = getRemotePlaylists().find(
        (playlist) => playlist.id === remoteJamPlaylistId
      );
      if (state.current_track) {
        const sourceTrackId = state.current_track.id;
        const existing = currentTrack?.remote?.remote_jam_id === remoteJamId
          && currentTrack.remote.source_track_id === sourceTrackId
          ? currentTrack
          : null;
        if (existing) {
          state.current_track = {
            ...state.current_track,
            id: existing.id,
            stream_url: existing.stream_url,
            cover_url: existing.cover_url,
            remote: existing.remote
          };
        } else {
          const grant = await api(
            `/api/remote-playlists/${remoteJamPlaylistId}/tracks/${sourceTrackId}/stream-url`,
            { method: "POST" }
          );
          state.current_track = {
            ...state.current_track,
            id: `remote-jam:${remoteJamId}:${sourceTrackId}`,
            stream_url: grant.stream_url,
            cover_url: null,
            remote: {
              remote_jam_id: remoteJamId,
              playlist_id: remoteJamPlaylistId,
              source_track_id: sourceTrackId,
              playlist_name: remotePlaylist?.name || state.playlist_name
            }
          };
        }
      }
      setJamCode(state.code);
      setJamState(state);
      setJamError("");
      await applyPlayback(state);
    } catch (cause) {
      setJamError(apiErrorMessage(cause));
      const message = String(cause.message || "").toLowerCase();
      if (["ended", "revoked", "not found", "no longer", "not paired"].some((part) => message.includes(part))) {
        leaveLocal();
        pauseAudio();
        await loadRemoteJams();
      }
    } finally {
      polling = false;
    }
  }

  function connectSocket() {
    closeSocket();
    const jamCode = getJamCode();
    if (!jamCode) return;
    if (getRemoteJamId()) {
      refreshRemote();
      poller = setIntervalImpl(refreshRemote, 1800);
      return;
    }
    const base = getBaseUrl();
    const next = webSocketFactory(`${base.replace(/^http/, "ws")}/ws/jam/${jamCode}`);
    socket = next;
    next.onopen = () => next.send(JSON.stringify({ token: getToken() }));
    next.onmessage = (event) => {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message.type === "state") {
        // The server sends the whole jam after every change, so the queue never drifts.
        setJamState(message.state);
        applyPlayback(message.state);
      } else if (message.type === "participants") {
        setJamState({ ...getJamState(), participants: message.participants });
      } else if (message.type === "ended") {
        leaveLocal();
        setJamError("El anfitrión terminó el jam");
      }
    };
    next.onclose = () => {
      if (socket === next) socket = null;
    };
  }

  async function resume() {
    const storedRemoteId = Number(storage.getItem("auralith_remote_jam"));
    if (Number.isInteger(storedRemoteId) && storedRemoteId > 0) {
      try {
        const result = await api(`/api/remote-jams/${storedRemoteId}/state`);
        const invite = getRemoteJams().find((item) => item.id === storedRemoteId);
        setRemoteJamId(storedRemoteId);
        const playlistId = invite?.playlist_id || result.state?.playlist_id;
        setRemoteJamPlaylistId(playlistId);
        if (playlistId) {
          const playlist = await api(`/api/remote-playlists/${playlistId}`);
          setRemoteJamPlaylistTracks(playlist.tracks || []);
        }
        setJamCode(result.state?.code || invite?.code || "");
        setJamState(result.state);
        connectSocket();
      } catch {
        leaveLocal();
      }
      return;
    }
    const stored = storage.getItem("auralith_jam");
    if (!stored) return;
    try {
      const result = await api("/api/jams/join", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: stored })
      });
      setJamCode(result.code);
      setJamState(result.state);
      connectSocket();
    } catch {
      storage.removeItem("auralith_jam");
    }
  }

  async function leave() {
    const remoteJamId = getRemoteJamId();
    if (remoteJamId) {
      try {
        await api(`/api/remote-jams/${remoteJamId}/leave`, { method: "POST" });
      } catch (cause) {
        setJamError(apiErrorMessage(cause));
      }
      await loadRemoteJams();
    }
    leaveLocal();
    pauseAudio();
  }

  async function joinRemote(invite) {
    setJamError("");
    try {
      const result = await api(`/api/remote-jams/${invite.id}/join`, { method: "POST" });
      setRemoteJamId(invite.id);
      setRemoteJamPlaylistId(result.playlist_id);
      const playlist = await api(`/api/remote-playlists/${result.playlist_id}`);
      setRemoteJamPlaylistTracks(playlist.tracks || []);
      setJamCode(result.state.code);
      setJamState(result.state);
      storage.removeItem("auralith_jam");
      storage.setItem("auralith_remote_jam", String(invite.id));
      connectSocket();
      await refreshRemote();
      await loadRemoteJams();
    } catch (cause) {
      setJamError(apiErrorMessage(cause));
      await loadRemoteJams();
      leaveLocal();
    }
  }

  async function inviteRemote() {
    const jamCode = getJamCode();
    const playlistId = getInvitePlaylistId();
    const friendKey = getInviteFriendKey();
    if (!jamCode || !playlistId || !friendKey) return;
    setInviteStatus("");
    try {
      const [instanceId, remoteKey] = friendKey.split("|");
      const friend = getJamRemoteFriends().find(
        (item) => item.instance_id === instanceId && item.key === remoteKey
      );
      if (!friend) throw new Error("Elige un amigo remoto válido.");
      await api(`/api/jams/${jamCode}/federate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instance_id: instanceId,
          remote_key: remoteKey,
          playlist_id: Number(playlistId)
        })
      });
      setInviteStatus(`Invitación enviada a ${friend.display_name || friend.username}.`);
      setInviteFriendKey("");
    } catch (cause) {
      setInviteStatus(apiErrorMessage(cause));
    }
  }

  async function create() {
    setJamError("");
    try {
      const result = await api("/api/jams", { method: "POST" });
      setJamCode(result.code);
      storage.setItem("auralith_jam", result.code);
      setJamState(result.state);
      connectSocket();
    } catch (cause) {
      setJamError(cause.message);
    }
  }

  async function join() {
    const code = getJoinCode().trim().toUpperCase();
    if (!code) return;
    setJamError("");
    try {
      const result = await api("/api/jams/join", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code })
      });
      setJamCode(result.code);
      storage.setItem("auralith_jam", result.code);
      setJoinCode("");
      setJamState(result.state);
      connectSocket();
      applyPlayback(result.state);
    } catch (cause) {
      setJamError(cause.message);
    }
  }

  async function control(action, extra = {}) {
    const jamCode = getJamCode();
    if (!jamCode) return;
    try {
      const payload = { action, ...extra };
      const remoteJamId = getRemoteJamId();
      const currentTrack = getCurrentTrack();
      if (remoteJamId && payload.expected_track_id && currentTrack?.remote?.remote_jam_id) {
        payload.expected_track_id = currentTrack.remote.source_track_id;
      }
      const path = remoteJamId
        ? `/api/remote-jams/${remoteJamId}/control`
        : `/api/jams/${jamCode}/control`;
      await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
    } catch (cause) {
      setJamError(cause.message);
    }
  }

  async function queueTrack(track, front = false) {
    const jamCode = getJamCode();
    if (!jamCode) return false;
    try {
      const remoteJamId = getRemoteJamId();
      const path = remoteJamId
        ? `/api/remote-jams/${remoteJamId}/control`
        : `/api/jams/${jamCode}/queue`;
      await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(remoteJamId
          ? { action: "queue", track_id: track.id, front }
          : { track_id: track.id, front })
      });
      return true;
    } catch (cause) {
      setJamError(cause.message);
      return false;
    }
  }

  async function moveQueueItem(item, direction) {
    const jamCode = getJamCode();
    if (!jamCode) return;
    try {
      const remoteJamId = getRemoteJamId();
      if (remoteJamId) {
        await api(`/api/remote-jams/${remoteJamId}/control`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "move", item_id: item.id, direction })
        });
      } else {
        await api(`/api/jams/${jamCode}/queue/${item.id}/move`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ direction })
        });
      }
    } catch (cause) {
      setJamError(cause.message);
    }
  }

  async function removeQueueItem(item) {
    const jamCode = getJamCode();
    if (!jamCode) return;
    try {
      const remoteJamId = getRemoteJamId();
      if (remoteJamId) {
        await api(`/api/remote-jams/${remoteJamId}/control`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "remove", item_id: item.id })
        });
      } else {
        await api(`/api/jams/${jamCode}/queue/${item.id}`, { method: "DELETE" });
      }
    } catch (cause) {
      setJamError(cause.message);
    }
  }

  async function end() {
    const jamCode = getJamCode();
    if (!jamCode) return;
    if (getRemoteJamId()) {
      await leave();
      return;
    }
    try {
      await api(`/api/jams/${jamCode}/end`, { method: "POST" });
    } catch (cause) {
      setJamError(cause.message);
    }
    await leave();
  }

  return {
    closeSocket,
    leaveLocal,
    connectSocket,
    resume,
    leave,
    joinRemote,
    inviteRemote,
    create,
    join,
    control,
    queueTrack,
    moveQueueItem,
    removeQueueItem,
    end
  };
}
