<script>
  import { tick } from "svelte";
  import { API_BASE, apiErrorMessage, assetUrl, text } from "./lib/format.js";
  import { artistKeyForName, artistName, buildArtistIndex, groupFederatedTracks, searchLibrary } from "./lib/library.js";
  import { addToQueue, nextQueueIndex, reorderQueue } from "./lib/queue.js";
  import ArtistPage from "./components/ArtistPage.svelte";
  import ConfirmDialog from "./components/ConfirmDialog.svelte";
  import ContinueListening from "./components/ContinueListening.svelte";
  import DiscoveryShelves from "./components/DiscoveryShelves.svelte";
  import { loadPlayerState, restoreQueue, savePlayerState } from "./lib/playerState.js";
  import DashboardPage from "./components/DashboardPage.svelte";
  import DevicesPanel from "./components/DevicesPanel.svelte";
  import ItemSharePanel from "./components/ItemSharePanel.svelte";
  import JamPage from "./components/JamPage.svelte";
  import LoginView from "./components/LoginView.svelte";
  import NowPlayingView from "./components/NowPlayingView.svelte";
  import OfflineDownloadsPage from "./components/OfflineDownloadsPage.svelte";
  import PlayerBar from "./components/PlayerBar.svelte";
  import PlaylistPicker from "./components/PlaylistPicker.svelte";
  import PlaylistsPage from "./components/PlaylistsPage.svelte";
  import PlaylistView from "./components/PlaylistView.svelte";
  import ProfilePage from "./components/ProfilePage.svelte";
  import QueuePanel from "./components/QueuePanel.svelte";
  import RemoteProfilePanel from "./components/RemoteProfilePanel.svelte";
  import SearchResults from "./components/SearchResults.svelte";
  import SelectionBar from "./components/SelectionBar.svelte";
  import SharePanel from "./components/SharePanel.svelte";
  import Sidebar from "./components/Sidebar.svelte";
  import TrackGrid from "./components/TrackGrid.svelte";
  import UploadPanel from "./components/UploadPanel.svelte";
  import UploadPlaylistPicker from "./components/UploadPlaylistPicker.svelte";
  import WrappedPage from "./components/WrappedPage.svelte";

  let authenticated = false;
  let username = "owner";
  let password = "";
  let tracks = [];
  let playlists = [];
  let sharePanelPlaylistId = null;
  let shareUsername = "";
  let shareRole = "viewer";
  let jamCode = "";
  let jamJoinCode = "";
  let jamState = null;
  let jamSocket = null;
  let remoteJamId = null;
  let remoteJamPlaylistId = null;
  let remoteJamPlaylistTracks = [];
  let remoteJams = [];
  let remoteJamPoller = null;
  let remoteJamPolling = false;
  let jamInvitePlaylistId = "";
  let jamInviteFriendKey = "";
  let jamInviteStatus = "";
  let jamError = "";
  let jamSearch = "";
  let devices = [];
  let devicesSocket = null;
  let devicesRetry = null;
  let remoteTargetId = null;
  let showDevicesPanel = false;
  let pendingLoad = null;
  let pendingRemoteSeek = null;
  // A grant expiring mid-track is normal: ask for a fresh one every time. Only a
  // burst of failures (a track the source stopped sharing) stops after three, and
  // a successful play resets the guard, so a long track never runs out of retries.
  let remoteRetryCount = 0;
  let remoteRetryWindowStart = 0;
  const deviceId = (() => {
    try {
      const stored = sessionStorage.getItem("auralith_device_id");
      if (stored) return stored;
      const created = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
      sessionStorage.setItem("auralith_device_id", created);
      return created;
    } catch {
      return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
    }

  })();
  let playlistShares = [];
  let shareError = "";
  let favorites = [];
  let playlistName = "";
  let error = "";
  let audio;
  let currentTrack;
  let uploadProgress = "";
  let uploading = false;
  let uploadQueue = [];
  let isPlaying = false;
  let progress = 0;
  let duration = 0;
  let savedVolume = Number(localStorage.getItem("auralith_volume") ?? 0.8);
  let volume = !Number.isNaN(savedVolume) && savedVolume >= 0 && savedVolume <= 1 ? savedVolume : 0.8;
  let searchQuery = "";
  let remoteSearchMatches = [];
  let remoteSearchInstances = [];
  let remoteSearchSkipped = 0;
  let remoteSearchBusy = false;
  let remoteSearchStatus = "";
  let remoteSearchTimer;
  let remoteSearchRequestId = 0;
  let visibleTracks = [];
  let selectedPlaylistId = null;
  let selectedPlaylist = null;
  let sessionToken = localStorage.getItem("auralith_session_token") || "";
  let profile = null;
  let profileName = "";
  let profileUsername = "";
  let genreLookupEnabled = localStorage.getItem("auralith_musicbrainz_lookup") === "true";
  let genreLookupBusyTrackId = null;
  let genreLookupStatus = "";
  let selectedTrackIds = [];
  let showPlaylistPicker = false;
  let dragOverPlaylistId = null;
  let newPlaylistName = "";
  let playerVisible = false;
  let pullDistance = 0;
  let pullStart = 0;
  let pulling = false;
  let refreshing = false;
  let playbackQueue = [];
  $: currentQueueIndex = playbackQueue.findIndex(
    (track) => track.id === currentTrack?.id
  );
  $: queueLength = currentQueueIndex >= 0
    ? playbackQueue.length - currentQueueIndex - 1
    : playbackQueue.length;
  let shuffleMode = false;
  let loopMode = "off";
  let showQueuePanel = false;
  let resumeState = null;
  let persistTimer = null;
  let lyricsText = null;
  let lyricsState = "idle";
  let lyricsTrackId = null;
  let discoveryRecent = [];
  let discoveryForYou = [];
  // Save once per five seconds of playback instead of on every timeupdate.
  $: playbackProgressBucket = Math.floor(progress / 5);
  $: if (authenticated && currentTrack) {
    playbackQueue;
    currentTrack;
    shuffleMode;
    loopMode;
    playbackProgressBucket;
    schedulePersistPlayerState();
  }
  let csvPlaylistName = "";
  let csvImporting = false;
  let csvImportReport = null;
  let showUploadPlaylistPicker = false;
  let pendingUploadFiles = [];
  let uploadPlaylistIds = [];
  let uploadNewPlaylistName = "";
  let ownerUsers = [];
  let ownerInvitations = [];
  let invitationName = "";
  let invitationCode = "";
  let inviteCode = window.location.pathname.startsWith("/invite/")
    ? window.location.pathname.split("/invite/")[1]
    : "";
  let inviteUsername = "";
  let invitePassword = "";
  let inviteDisplayName = "";

  $: artistIndex = buildArtistIndex(tracks);
  $: selectedArtist = artistIndex.find((artist) => artist.key === selectedArtistKey) || null;
  $: searchResults = searchQuery.trim()
    ? searchLibrary(tracks, searchQuery, artistIndex)
    : { artists: [], albums: [], tracks: [] };
  $: federatedTrackGroups = groupFederatedTracks(searchResults.tracks, remoteSearchMatches);

  // Replacements for window.confirm: the dialog is our own, big enough to tap
  // on phones, and keeps keyboard focus inside until the user answers.
  let confirmRequest = null;
  function askConfirm(message, confirmLabel = "Aceptar", danger = true) {
    return new Promise((resolve) => {
      confirmRequest = { message, confirmLabel, danger, resolve };
    });
  }
  function resolveConfirm(result) {
    const request = confirmRequest;
    confirmRequest = null;
    request?.resolve(result);
  }

  async function loadDiscovery() {
    try {
      const result = await api("/api/stats/discovery");
      discoveryRecent = result?.recent || [];
      discoveryForYou = result?.for_you || [];
    } catch {
      discoveryRecent = [];
      discoveryForYou = [];
    }
  }

  async function loadLyricsFor(track) {
    if (!track || track.id == null || track.remote || track.offline) {
      lyricsTrackId = track?.id ?? null;
      lyricsText = null;
      lyricsState = "unavailable";
      return;
    }
    if (lyricsTrackId === track.id && lyricsState !== "idle") return;
    lyricsTrackId = track.id;
    lyricsState = "loading";
    lyricsText = null;
    try {
      const result = await api(`/api/tracks/${track.id}/lyrics`);
      if (lyricsTrackId !== track.id) return;
      lyricsText = result?.lyrics || null;
      lyricsState = lyricsText ? "ready" : "empty";
    } catch {
      if (lyricsTrackId !== track.id) return;
      lyricsText = null;
      lyricsState = "error";
    }
  }

  $: if (nowPlayingOpen && currentTrack) loadLyricsFor(currentTrack);

  function playerStorage() {
    try {
      return window.localStorage;
    } catch {
      return null;
    }
  }

  function persistPlayerState() {
    clearTimeout(persistTimer);
    persistTimer = null;
    if (!currentTrack || !playbackQueue.length) {
      savePlayerState(playerStorage(), null);
      return;
    }
    savePlayerState(playerStorage(), {
      queueIds: playbackQueue.map((track) => track.id),
      currentTrackId: currentTrack.id,
      position: progress,
      shuffle: shuffleMode,
      loop: loopMode,
      updatedAt: Date.now()
    });
  }

  function schedulePersistPlayerState() {
    if (persistTimer) return;
    persistTimer = setTimeout(() => {
      persistTimer = null;
      persistPlayerState();
    }, 1500);
  }

  function restoreSavedPlayerState() {
    const saved = loadPlayerState(playerStorage());
    if (!saved) return;
    const restored = restoreQueue(saved, tracks);
    if (!restored) {
      savePlayerState(playerStorage(), null);
      return;
    }
    resumeState = restored;
  }

  function resumeListening() {
    const restored = resumeState;
    if (!restored) return;
    resumeState = null;
    playbackQueue = restored.queue;
    shuffleMode = restored.shuffle;
    loopMode = restored.loop;
    progress = restored.position;
    pendingLoad = { position: restored.position, playing: true };
    play(restored.currentTrack);
  }

  function dismissResume() {
    resumeState = null;
    savePlayerState(playerStorage(), null);
  }

  function clearRemoteSearch() {
    clearTimeout(remoteSearchTimer);
    remoteSearchRequestId += 1;
    remoteSearchMatches = [];
    remoteSearchInstances = [];
    remoteSearchSkipped = 0;
    remoteSearchBusy = false;
    remoteSearchStatus = "";
  }

  function scheduleRemoteSearch(event) {
    if (event?.currentTarget) searchQuery = event.currentTarget.value;
    clearTimeout(remoteSearchTimer);
    const query = searchQuery.trim();
    const requestId = ++remoteSearchRequestId;
    if (query.length < 2) {
      remoteSearchMatches = [];
      remoteSearchInstances = [];
      remoteSearchSkipped = 0;
      remoteSearchBusy = false;
      remoteSearchStatus = "";
      return;
    }
    remoteSearchBusy = true;
    remoteSearchStatus = "";
    remoteSearchTimer = setTimeout(async () => {
      try {
        const result = await api(`/api/remote-search?query=${encodeURIComponent(query)}`);
        if (requestId !== remoteSearchRequestId || query !== searchQuery.trim()) return;
        remoteSearchMatches = result.matches || [];
        remoteSearchInstances = result.instances || [];
        remoteSearchSkipped = result.skipped_instances || 0;
      } catch (cause) {
        if (requestId === remoteSearchRequestId) {
          remoteSearchMatches = [];
          remoteSearchInstances = [];
          remoteSearchStatus = apiErrorMessage(cause);
        }
      } finally {
        if (requestId === remoteSearchRequestId) remoteSearchBusy = false;
      }
    }, 450);
  }

  function viewFromPath() {
    const path = window.location.pathname;
    if (path.startsWith("/profile")) return "profile";
    if (path.startsWith("/playlists")) return "playlists";
    if (path.startsWith("/artist/")) return "artist";
    if (path.startsWith("/wrapped")) return "wrapped";
    if (path.startsWith("/stats")) return "stats";
    if (path.startsWith("/jam")) return "jam";
    if (path.startsWith("/offline")) return "offline";
    return "library";
  }

  function artistKeyFromPath() {
    if (!window.location.pathname.startsWith("/artist/")) return null;
    const raw = window.location.pathname.slice("/artist/".length);
    try {
      return artistKeyForName(decodeURIComponent(raw));
    } catch {
      return artistKeyForName(raw);
    }
  }

  let activeView = viewFromPath();
  let selectedArtistKey = artistKeyFromPath();
  let selectedArtistAlbum = null;
  let selectedArtist = null;
  let artistIndex = [];
  let searchResults = { artists: [], albums: [], tracks: [] };
  let searchInput;
  let mainPanel;
  let nowPlayingOpen = false;
  let playCounts = loadPlayCounts();
  let wrapped = null;
  let wrappedYears = [];
  let wrappedYear = new Date().getFullYear();
  let wrappedLoading = false;
  let wrappedError = "";
  let statsOverview = null;
  let statsPeriod = "year";
  let statsLoading = false;
  let statsError = "";
  let dashboardWidgets = [];
  let dashboardSaving = false;
  let wrappedRequestId = 0;
  let statsRequestId = 0;
  let dashboardSaveId = 0;
  let dashboardSaveChain = Promise.resolve();
  let listenedTrack = null;
  let listenedSeconds = 0;
  let listenedAt = 0;
  let historyBusy = false;
  let historyStatus = "";
  let storageSettings = null;
  let storageBusy = false;
  let storageStatus = "";
  let federationSettings = null;
  let federationBusy = false;
  let federationStatus = "";
  let federationSecret = "";
  let federationUrl = "";
  let friends = null;
  let friendsBusy = false;
  let friendsStatus = "";
  let friendUsername = "";
  let libraryShares = [];
  $: jamRemoteFriends = friends?.remote?.friends?.map((entry) => entry.user) || [];

  function navigateView(view) {
    const path = view === "library" ? "/" : `/${view}`;
    if (window.location.pathname !== path) {
      history.pushState({ view }, "", path);
    }
    activeView = view;
    if (view !== "library") {
      selectedPlaylistId = null;
      selectedPlaylist = null;
    }
    if (view === "wrapped") loadWrapped(wrappedYear);
    if (view === "stats") loadStats(statsPeriod);
    if (view === "jam") loadRemoteJams();
  }

  window.addEventListener("popstate", () => {
    activeView = viewFromPath();
    selectedArtistKey = artistKeyFromPath();
    nowPlayingOpen = false;
  });

  function focusedControlUsesSpace() {
    const element = document.activeElement;
    if (!element || element === document.body) return false;
    if (element.isContentEditable) return true;
    if (["TEXTAREA", "SELECT"].includes(element.tagName)) return true;
    if (element.tagName === "INPUT") {
      // Sliders do nothing with Space; text, checkbox and file inputs do.
      return (element.getAttribute("type") || "text").toLowerCase() !== "range";
    }
    return Boolean(
      element.closest("button, a[href], [role='button'], [role='switch'], [role='checkbox'], [role='tab']")
    );
  }

  window.addEventListener("keydown", (event) => {
    if (event.code !== "Space" || event.repeat || event.defaultPrevented || !currentTrack) return;
    // The focused play button activates itself on Space, so handling the key here as
    // well toggled playback twice. Let any control that consumes Space keep it.
    if (focusedControlUsesSpace()) return;
    event.preventDefault();
    togglePlayback();
  });

  function streamUrl(track) {
    // Media URLs are signed by the API and the session token is no longer accepted
    // in the query string, so there is no unauthenticated URL to build here.
    if (!track?.stream_url) return undefined;
    // A storage URL already points at the backend; only API paths need the base.
    if (/^https?:\/\//i.test(track.stream_url)) return track.stream_url;
    return `${API_BASE}${track.stream_url}`;
  }

  async function api(path, options = {}) {
    if (!API_BASE) {
      throw new Error("VITE_API_URL is not configured in Vercel");
    }
    let response;
    try {
      const headers = new Headers(options.headers || {});
      if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
      response = await fetch(`${API_BASE}${path}`, {
        ...options,
        headers,
        credentials: "include"
      });
      if (response.status === 401) {
        sessionToken = "";
        localStorage.removeItem("auralith_session_token");
        authenticated = false;
      }
    } catch {
      throw new Error(`Unable to reach API: ${API_BASE}`);
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || "Request failed");
    }
    return response.status === 204 ? null : response.json();
  }

  async function activateInvite(event) {
    event.preventDefault();
    error = "";
    try {
      await api(`/api/invitations/${encodeURIComponent(inviteCode)}/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: inviteUsername,
          password: invitePassword,
          display_name: inviteDisplayName
        })
      });
      history.replaceState({}, "", "/");
      inviteCode = "";
      username = inviteUsername;
      password = invitePassword;
      await login();
    } catch (cause) {
      error = cause.message;
    }
  }

  async function login(event) {
    event?.preventDefault();
    error = "";
    try {
      const result = await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password })
      });
      if (result.token) {
        sessionToken = result.token;
        localStorage.setItem("auralith_session_token", result.token);
      }
      await load();
    } catch (cause) {
      error = cause.message;
    }
  }

  async function load() {
    profile = await api("/api/me");
    profileName = profile.display_name || profile.username;
    profileUsername = profile.username;
    authenticated = true;
    await loadFriends();
    await Promise.all([
      loadTracks(),
      loadPlaylists(),
      loadFavorites(),
      loadRemotePlaylists(),
      loadPublicPlaylistInstances(),
      loadRemoteLibraries(),
      loadRemoteItems(),
      loadOfflineDownloads(),
      loadRemoteJams(),
      loadDiscovery(),
    ]);
    restoreSavedPlayerState();
    if (profile.role === "owner") {
      await loadOwnerUsers();
      await loadStorageSettings();
      await loadFederationSettings();
    }
    if (activeView === "wrapped") await loadWrapped(wrappedYear);
    if (activeView === "stats") await loadStats(statsPeriod);
    resumeJam();
    connectDevicesSocket();
  }

  async function loadOwnerUsers() {
    ownerUsers = await api("/api/owner/users");
    ownerInvitations = await api("/api/owner/invitations");
  }

  async function loadStorageSettings() {
    try {
      storageSettings = await api("/api/maintenance/storage/settings");
    } catch {
      // A deployment without the setting hides the section instead of failing the load.
      storageSettings = null;
    }
  }

  async function changeStorageMode(mode) {
    if (storageBusy || !storageSettings || storageSettings.mode === mode) return;
    storageBusy = true;
    storageStatus = "";
    try {
      storageSettings = await api("/api/maintenance/storage/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode })
      });
      storageStatus =
        mode === "mirror"
          ? "Guardado: se guardará una copia en cada proveedor."
          : "Guardado: las canciones nuevas se repartirán entre los proveedores.";
    } catch (cause) {
      storageStatus = cause.message;
    } finally {
      storageBusy = false;
    }
  }

  async function loadFederationSettings() {
    try {
      federationSettings = await api("/api/federation");
    } catch {
      // An instance without the federation tables hides the section.
      federationSettings = null;
    }
  }

  async function loadFederationOutbox(offset = 0) {
    const page = await api(`/api/federation/outbox?offset=${offset}&limit=10`);
    if (federationSettings) {
      federationSettings = {
        ...federationSettings,
        outbox: { ...federationSettings.outbox, ...page }
      };
    }
  }

  async function changeFederationOutboxPage(offset) {
    if (federationBusy) return;
    federationBusy = true;
    try {
      await loadFederationOutbox(offset);
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function retryFederationDelivery(deliveryId) {
    if (federationBusy || !deliveryId) return;
    federationBusy = true;
    federationStatus = "";
    try {
      const result = await api(
        `/api/federation/outbox/${encodeURIComponent(deliveryId)}/retry`,
        { method: "POST" }
      );
      federationStatus = `Reintento iniciado: ${result.scheduled} entrega(s) de esa instancia.`;
      await loadFederationOutbox(federationSettings?.outbox?.offset || 0);
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function changeFederationMode(mode) {
    if (federationBusy || !federationSettings || federationSettings.mode === mode) return;
    federationBusy = true;
    federationStatus = "";
    federationSecret = "";
    try {
      federationSettings = await api("/api/federation/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode })
      });
      federationStatus =
        mode === "federated"
          ? "Guardado: la instancia ya se anuncia y acepta peticiones firmadas."
          : "Guardado: la instancia es privada y no responde a nadie. Las instancias emparejadas quedan guardadas.";
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function addFederationInstance() {
    const url = federationUrl.trim();
    if (federationBusy || !url) return;
    federationBusy = true;
    federationStatus = "";
    federationSecret = "";
    try {
      const instance = await api("/api/federation/instances", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url })
      });
      federationUrl = "";
      federationSecret = instance.secret || "";
      federationSettings = await api("/api/federation");
      if (federationSecret) {
        federationStatus = "Emparejamiento creado. Copia el secreto ahora: no se vuelve a mostrar.";
      } else if (instance.pairing?.paired) {
        federationStatus = "Emparejadas: las dos instancias ya se reconocen.";
      } else if (instance.pairing?.pending) {
        federationStatus = "Solicitud enviada. La otra instancia tiene que aceptarla desde su perfil.";
      } else {
        federationStatus = "Instancia actualizada. El emparejamiento automático no se completó.";
      }
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function answerFederationRequest(instanceId, accept) {
    if (federationBusy || !instanceId) return;
    federationBusy = true;
    federationStatus = "";
    try {
      if (accept) {
        const instance = await api(
          `/api/federation/requests/${encodeURIComponent(instanceId)}/accept`,
          { method: "POST" }
        );
        federationStatus = instance.verified
          ? "Emparejamiento aceptado: las dos instancias ya pueden hablar."
          : "Emparejamiento guardado, pero la otra instancia no respondió todavía.";
      } else {
        await api(`/api/federation/requests/${encodeURIComponent(instanceId)}`, {
          method: "DELETE"
        });
        federationStatus = "Solicitud de emparejamiento rechazada.";
      }
      federationSettings = await api("/api/federation");
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  const acceptFederationRequest = (id) => answerFederationRequest(id, true);
  const rejectFederationRequest = (id) => answerFederationRequest(id, false);

  async function blockFederationInstance(instanceId) {
    if (
      federationBusy ||
      !instanceId ||
      !(await askConfirm("¿Bloquear esta instancia? Se desemparejará y se eliminarán amistades, recursos compartidos y permisos.", "Bloquear"))
    ) return;
    federationBusy = true;
    federationStatus = "";
    federationSecret = "";
    try {
      await api(`/api/federation/instances/${encodeURIComponent(instanceId)}/block`, {
        method: "POST"
      });
      federationSettings = await api("/api/federation");
      federationStatus = "Instancia bloqueada y sus datos federados eliminados.";
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function unblockFederationInstance(instanceId) {
    if (federationBusy || !instanceId) return;
    federationBusy = true;
    federationStatus = "";
    try {
      await api(`/api/federation/blocked/${encodeURIComponent(instanceId)}`, {
        method: "DELETE"
      });
      federationSettings = await api("/api/federation");
      federationStatus = "Instancia desbloqueada; podrá volver a solicitar emparejamiento.";
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function removeFederationInstance(instanceId) {
    if (federationBusy || !instanceId) return;
    federationBusy = true;
    federationStatus = "";
    federationSecret = "";
    try {
      await api(`/api/federation/instances/${encodeURIComponent(instanceId)}`, { method: "DELETE" });
      federationSettings = await api("/api/federation");
      federationStatus = "Instancia eliminada.";
    } catch (cause) {
      federationStatus = cause.message;
    } finally {
      federationBusy = false;
    }
  }

  async function loadFriends() {
    try {
      friends = await api("/api/friends");
    } catch {
      // An instance without the friendships table hides the section.
      friends = null;
    }
    await loadLibraryShares();
  }

  async function loadLibraryShares() {
    try {
      const payload = await api("/api/remote-library/shares");
      libraryShares = payload.shares || [];
    } catch {
      // Older instances without the endpoint simply show no shared libraries.
      libraryShares = [];
    }
  }

  async function friendAction(path, options = {}, message = "") {
    if (friendsBusy) return;
    friendsBusy = true;
    friendsStatus = "";
    try {
      friends = await api(path, options);
      await loadLibraryShares();
      friendsStatus = message;
    } catch (cause) {
      friendsStatus = cause.message;
    } finally {
      friendsBusy = false;
    }
  }

  async function shareLibraryWithRemote(friend) {
    const host = friend.user.instance_url;
    if (friendsBusy || !host) return;
    friendsBusy = true;
    friendsStatus = "";
    try {
      const payload = await api("/api/remote-library/shares", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ handle: `${friend.user.username}@${host}` })
      });
      libraryShares = payload.shares || [];
      friendsStatus = `Biblioteca compartida con ${friend.user.display_name} en solo lectura.`;
    } catch (cause) {
      friendsStatus = cause.message;
    } finally {
      friendsBusy = false;
    }
  }

  async function toggleLibraryAudio(friend) {
    const share = libraryShares.find(
      (row) =>
        row.user.key === friend.user.key &&
        row.user.instance_id === friend.user.instance_id
    );
    if (!share || friendsBusy) return;
    friendsBusy = true;
    friendsStatus = "";
    try {
      const payload = await api(`/api/remote-library/shares/${share.share_id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_audio: !share.allow_audio })
      });
      libraryShares = payload.shares || [];
      friendsStatus = share.allow_audio
        ? `${friend.user.display_name} ya no puede reproducir tu biblioteca.`
        : `${friend.user.display_name} puede reproducir tu biblioteca desde su instancia.`;
    } catch (cause) {
      friendsStatus = cause.message;
    } finally {
      friendsBusy = false;
    }
  }

  async function revokeLibraryShare(friend) {
    const share = libraryShares.find(
      (row) =>
        row.user.key === friend.user.key &&
        row.user.instance_id === friend.user.instance_id
    );
    if (!share || friendsBusy) return;
    if (!(await askConfirm(`¿Dejar de compartir tu biblioteca con ${friend.user.display_name}?`, "Dejar de compartir"))) return;
    friendsBusy = true;
    friendsStatus = "";
    try {
      const payload = await api(`/api/remote-library/shares/${share.share_id}`, {
        method: "DELETE"
      });
      libraryShares = payload.shares || [];
      friendsStatus = `${friend.user.display_name} ya no puede ver tu biblioteca.`;
    } catch (cause) {
      friendsStatus = cause.message;
    } finally {
      friendsBusy = false;
    }
  }

  async function sendFriendRequest() {
    const handle = friendUsername.trim();
    if (friendsBusy || !handle) return;
    const bare = handle.startsWith("@") ? handle.slice(1) : handle;
    // "usuario" is local; "usuario@instancia" goes through the paired instance.
    const remote = bare.includes("@");
    friendsBusy = true;
    friendsStatus = "";
    try {
      const result = await api(
        remote ? "/api/friends/remote" : "/api/friends/requests",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(remote ? { handle } : { username: bare })
        }
      );
      friendUsername = "";
      if (result.result === "accepted") {
        friendsStatus = "Solicitud aceptada: ya sois amigos.";
      } else if (result.result === "remote_requested") {
        friendsStatus = "Solicitud enviada a la otra instancia. Esperando respuesta.";
      } else {
        friendsStatus = "Solicitud enviada. Esperando respuesta.";
      }
      friends = result;
    } catch (cause) {
      friendsStatus = cause.message;
    } finally {
      friendsBusy = false;
    }
  }

  const acceptFriend = (id) => friendAction(`/api/friends/requests/${id}/accept`, { method: "POST" }, "Solicitud aceptada.");
  const declineFriend = (id) => friendAction(`/api/friends/requests/${id}/decline`, { method: "POST" }, "Solicitud rechazada.");
  const cancelFriend = (id) => friendAction(`/api/friends/requests/${id}`, { method: "DELETE" }, "Solicitud retirada.");
  const unblockFriend = (account) => friendAction(`/api/friends/${account.id}/block`, { method: "DELETE" }, `${account.display_name} ya no está bloqueado.`);
  const acceptRemoteFriend = (id) => friendAction(`/api/friends/remote/${id}/accept`, { method: "POST" }, "Solicitud remota aceptada.");
  const declineRemoteFriend = (id) => friendAction(`/api/friends/remote/${id}/decline`, { method: "POST" }, "Solicitud remota rechazada.");
  const cancelRemoteFriend = (id) => friendAction(`/api/friends/remote/${id}`, { method: "DELETE" }, "Solicitud remota retirada.");
  const unblockRemoteFriend = (row) => friendAction(`/api/friends/remote/${row.request_id}/block`, { method: "DELETE" }, `${row.user.display_name} ya no está bloqueado.`);

  async function removeRemoteFriend(row) {
    if (!(await askConfirm(`¿Quitar a ${row.user.display_name} de tus amigos?`, "Quitar"))) return;
    await friendAction(`/api/friends/remote/${row.request_id}`, { method: "DELETE" }, `${row.user.display_name} ya no es tu amigo.`);
  }

  async function blockRemoteFriend(row) {
    if (!(await askConfirm(`¿Bloquear a ${row.user.display_name}? No podréis enviaros solicitudes.`, "Bloquear"))) return;
    await friendAction(`/api/friends/remote/${row.request_id}/block`, { method: "POST" }, `${row.user.display_name} está bloqueado.`);
  }

  let remoteProfileTarget = null;
  let remoteProfileData = null;
  let remoteProfileError = "";
  let remoteProfileBusy = false;
  let remoteProfileStatus = "";

  async function openRemoteProfile(friend) {
    remoteProfileTarget = friend;
    remoteProfileData = null;
    remoteProfileError = "";
    try {
      const result = await api(`/api/friends/remote/${friend.request_id}/profile`);
      if (remoteProfileTarget === friend) remoteProfileData = result;
    } catch (cause) {
      if (remoteProfileTarget === friend) remoteProfileError = apiErrorMessage(cause);
    }
  }

  function closeRemoteProfile() {
    remoteProfileTarget = null;
    remoteProfileData = null;
    remoteProfileError = "";
  }

  async function saveRemoteProfile(visibility, showStats) {
    if (remoteProfileBusy) return;
    remoteProfileBusy = true;
    remoteProfileStatus = "";
    try {
      profile = await api("/api/profile/remote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ visibility, show_stats: showStats })
      });
      remoteProfileStatus = "Preferencias de perfil remoto guardadas.";
    } catch (cause) {
      remoteProfileStatus = apiErrorMessage(cause);
    } finally {
      remoteProfileBusy = false;
    }
  }

  async function removeFriend(account) {
    if (!(await askConfirm(`¿Quitar a ${account.display_name} de tus amigos? Las playlists que ya compartiste se mantienen.`, "Quitar"))) return;
    await friendAction(`/api/friends/${account.id}`, { method: "DELETE" }, `${account.display_name} ya no es tu amigo.`);
  }

  async function blockFriend(account) {
    if (!(await askConfirm(`¿Bloquear a ${account.display_name}? No podréis enviaros solicitudes ni ver las playlists compartidas de la otra persona.`, "Bloquear"))) return;
    await friendAction(`/api/friends/${account.id}/block`, { method: "POST" }, `${account.display_name} está bloqueado.`);
  }

  async function loadTracks() {
    tracks = await api("/api/tracks");
    visibleTracks = tracks;
  }

  function setGenreLookupEnabled(enabled) {
    genreLookupEnabled = Boolean(enabled);
    localStorage.setItem("auralith_musicbrainz_lookup", String(genreLookupEnabled));
  }

  function applyTrackUpdate(updatedTrack) {
    if (!updatedTrack) return;
    const replaceTrack = (items) =>
      items.map((item) => item.id === updatedTrack.id ? updatedTrack : item);
    tracks = replaceTrack(tracks);
    visibleTracks = replaceTrack(visibleTracks);
    favorites = replaceTrack(favorites);
    if (currentTrack?.id === updatedTrack.id) currentTrack = updatedTrack;
    if (selectedPlaylist?.tracks) {
      selectedPlaylist = { ...selectedPlaylist, tracks: replaceTrack(selectedPlaylist.tracks) };
    }
  }

  async function enrichTrackGenre(track) {
    if (!track?.id || genreLookupBusyTrackId !== null) return false;
    genreLookupBusyTrackId = track.id;
    genreLookupStatus = "";
    try {
      const result = await api(`/api/tracks/${track.id}/enrich-genre`, { method: "POST" });
      applyTrackUpdate(result.track);
      genreLookupStatus = result.found
        ? `Género completado para ${text(result.track.title, "la canción")}: ${result.track.genre}.`
        : `MusicBrainz no encontró un género para ${text(track.title, "la canción")}.`;
      return Boolean(result.found);
    } catch (cause) {
      genreLookupStatus = `No se pudo completar el género: ${apiErrorMessage(cause)}`;
      return false;
    } finally {
      genreLookupBusyTrackId = null;
    }
  }

  let remotePlaylists = [];
  let remotePlaylistDetail = null;
  let remotePlaylistsStatus = "";
  let publicPlaylistInstances = [];
  let publicPlaylistInstanceId = "";
  let publicPlaylists = [];
  let publicPlaylistsTotal = 0;
  let publicPlaylistsStatus = "";
  let publicPlaylistsBusy = false;
  let offlineDownloads = [];
  let offlineUsedBytes = 0;
  let offlineQuotaBytes = 0;
  let offlineMaxFileBytes = 0;
  let offlineStatus = "";

  async function loadPlaylists() {
    playlists = await api("/api/playlists");
  }

  async function loadRemotePlaylists({ keepStatus = false } = {}) {
    try {
      remotePlaylists = await api("/api/remote-playlists");
      if (!keepStatus) remotePlaylistsStatus = "";
    } catch (cause) {
      remotePlaylists = [];
      remotePlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function loadOfflineDownloads({ keepStatus = false } = {}) {
    try {
      const result = await api("/api/offline-downloads");
      offlineDownloads = result.downloads || [];
      offlineUsedBytes = result.used_bytes || 0;
      offlineQuotaBytes = result.quota_bytes || 0;
      offlineMaxFileBytes = result.max_file_bytes || 0;
      if (!keepStatus) offlineStatus = "";
      return true;
    } catch (cause) {
      offlineDownloads = [];
      offlineStatus = apiErrorMessage(cause);
      return false;
    }
  }

  async function loadRemoteJams() {
    try {
      remoteJams = await api("/api/remote-jams");
    } catch (cause) {
      remoteJams = [];
      if (activeView === "jam") jamError = apiErrorMessage(cause);
    }
  }

  async function downloadRemoteTrack(playlist, track) {
    if (!playlist?.can_download) {
      offlineStatus = "El dueño no permite descargar esta playlist.";
      return;
    }
    offlineStatus = "";
    try {
      await api(
        `/api/remote-playlists/${playlist.id}/tracks/${track.id}/download`,
        { method: "POST" }
      );
      const refreshed = await loadOfflineDownloads({ keepStatus: true });
      if (!refreshed) return;
      offlineStatus = `“${track.title}” ya está disponible en Descargas offline.`;
    } catch (cause) {
      offlineStatus = apiErrorMessage(cause);
    }
  }

  async function playOfflineDownload(download) {
    const track = { ...download, offline: true };
    playbackQueue = [track];
    await play(track);
  }

  async function deleteOfflineDownload(download) {
    offlineStatus = "";
    try {
      await api(`/api/offline-downloads/${download.download_id}`, {
        method: "DELETE",
      });
      const refreshed = await loadOfflineDownloads({ keepStatus: true });
      if (!refreshed) return;
      offlineStatus = `Se borró “${download.title}”.`;
    } catch (cause) {
      offlineStatus = apiErrorMessage(cause);
    }
  }

  async function loadPublicPlaylistInstances() {
    try {
      publicPlaylistInstances = await api("/api/remote-playlists/public/instances");
      if (!publicPlaylistInstances.some(
        (instance) => instance.instance_id === publicPlaylistInstanceId
      )) {
        publicPlaylistInstanceId = publicPlaylistInstances[0]?.instance_id || "";
      }
      if (publicPlaylistInstanceId) {
        await loadPublicPlaylists(publicPlaylistInstanceId);
      } else {
        publicPlaylists = [];
        publicPlaylistsTotal = 0;
        publicPlaylistsStatus = "";
      }
    } catch (cause) {
      publicPlaylistInstances = [];
      publicPlaylists = [];
      publicPlaylistsTotal = 0;
      publicPlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function loadPublicPlaylists(
    instanceId = publicPlaylistInstanceId,
    offset = 0,
    append = false
  ) {
    if (!instanceId) {
      publicPlaylists = [];
      publicPlaylistsTotal = 0;
      return;
    }
    publicPlaylistsBusy = true;
    publicPlaylistsStatus = "";
    try {
      const query = new URLSearchParams({ instance_id: instanceId, offset: String(offset) });
      const result = await api(`/api/remote-playlists/public?${query}`);
      publicPlaylistsTotal = result.total || 0;
      publicPlaylists = append
        ? [...publicPlaylists, ...(result.playlists || [])]
        : result.playlists || [];
    } catch (cause) {
      publicPlaylists = [];
      publicPlaylistsTotal = 0;
      publicPlaylistsStatus = apiErrorMessage(cause);
    } finally {
      publicPlaylistsBusy = false;
    }
  }

  async function loadMorePublicPlaylists() {
    await loadPublicPlaylists(
      publicPlaylistInstanceId,
      publicPlaylists.length,
      true
    );
  }

  async function addPublicPlaylist(instanceId, playlist) {
    publicPlaylistsStatus = "";
    try {
      await api("/api/remote-playlists/public", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instance_id: instanceId,
          playlist_id: playlist.playlist_id,
        }),
      });
      await Promise.all([
        loadRemotePlaylists(),
        loadPublicPlaylists(instanceId),
      ]);
    } catch (cause) {
      publicPlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function setPlaylistVisibility(playlist) {
    const visibility = playlist.visibility === "public" ? "private" : "public";
    try {
      await api(`/api/playlists/${playlist.id}/visibility`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ visibility }),
      });
      await loadPlaylists();
      if (selectedPlaylist?.id === playlist.id) {
        selectedPlaylist = { ...selectedPlaylist, visibility };
      }
    } catch (cause) {
      remotePlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function setPlaylistDownloads(playlist) {
    const allowDownloads = !playlist.allow_downloads;
    try {
      await api(`/api/playlists/${playlist.id}/visibility`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_downloads: allowDownloads }),
      });
      await loadPlaylists();
      if (selectedPlaylist?.id === playlist.id) {
        selectedPlaylist = {
          ...selectedPlaylist,
          allow_downloads: allowDownloads,
        };
      }
    } catch (cause) {
      remotePlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function openRemotePlaylist(playlist) {
    remotePlaylistsStatus = "";
    try {
      remotePlaylistDetail = await api(`/api/remote-playlists/${playlist.id}`);
    } catch (cause) {
      remotePlaylistsStatus = apiErrorMessage(cause);
    }
  }

  async function refreshRemotePlaylist(playlist) {
    remotePlaylistsStatus = "";
    try {
      remotePlaylistDetail = await api(`/api/remote-playlists/${playlist.id}/refresh`, {
        method: "POST",
      });
      await loadRemotePlaylists();
    } catch (cause) {
      remotePlaylistsStatus = apiErrorMessage(cause);
      remotePlaylistDetail = null;
      // The card may be gone now (a revoked playlist is purged), but the reason
      // must stay on screen instead of being cleared by the reload.
      await loadRemotePlaylists({ keepStatus: true });
    }
  }

  async function loadRemoteShares(playlist) {
    return api(`/api/playlists/${playlist.id}/remote-shares`);
  }

  async function sharePlaylistWithRemote(playlist, handle) {
    return api(`/api/playlists/${playlist.id}/remote-shares`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handle }),
    });
  }

  async function toggleRemotePlaylistDownloads(playlist, shareId, allowDownloads) {
    return api(
      `/api/playlists/${playlist.id}/remote-shares/${shareId}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_downloads: allowDownloads }),
      }
    );
  }

  async function revokeRemotePlaylistShare(playlist, shareId) {
    return api(`/api/playlists/${playlist.id}/remote-shares/${shareId}`, {
      method: "DELETE",
    });
  }

  async function forgetRemotePlaylist(playlist) {
    try {
      await api(`/api/remote-playlists/${playlist.id}`, { method: "DELETE" });
      remotePlaylistDetail = null;
      await loadRemotePlaylists();
    } catch (cause) {
      remotePlaylistsStatus = apiErrorMessage(cause);
    }
  }

  let remoteLibraries = [];
  let remoteLibraryDetail = null;
  let remoteLibrariesStatus = "";

  async function loadRemoteLibraries({ keepStatus = false } = {}) {
    try {
      remoteLibraries = await api("/api/remote-library");
      if (!keepStatus) remoteLibrariesStatus = "";
    } catch (cause) {
      remoteLibraries = [];
      remoteLibrariesStatus = apiErrorMessage(cause);
    }
  }

  async function openRemoteLibrary(library) {
    remoteLibrariesStatus = "";
    try {
      remoteLibraryDetail = await api(`/api/remote-library/${library.id}`);
      await loadRemoteLibraries();
    } catch (cause) {
      remoteLibrariesStatus = apiErrorMessage(cause);
      remoteLibraryDetail = null;
      // The card may be gone now (a revoked or unpaired library is purged), but
      // the reason must stay on screen instead of being cleared by the reload.
      await loadRemoteLibraries({ keepStatus: true });
    }
  }

  async function forgetRemoteLibrary(library) {
    try {
      await api(`/api/remote-library/${library.id}`, { method: "DELETE" });
      remoteLibraryDetail = null;
      await loadRemoteLibraries();
    } catch (cause) {
      remoteLibrariesStatus = apiErrorMessage(cause);
    }
  }

  let remoteItems = [];
  let remoteItemDetail = null;
  let remoteItemsStatus = "";

  async function loadRemoteItems({ keepStatus = false } = {}) {
    try {
      remoteItems = await api("/api/remote-items");
      if (!keepStatus) remoteItemsStatus = "";
    } catch (cause) {
      remoteItems = [];
      remoteItemsStatus = apiErrorMessage(cause);
    }
  }

  async function openRemoteItem(item) {
    remoteItemsStatus = "";
    try {
      remoteItemDetail = await api(`/api/remote-items/${item.id}`);
      await loadRemoteItems();
    } catch (cause) {
      remoteItemsStatus = apiErrorMessage(cause);
      remoteItemDetail = null;
      // The card may be gone now (a revoked item is purged), but the reason
      // must stay on screen instead of being cleared by the reload.
      await loadRemoteItems({ keepStatus: true });
    }
  }

  async function forgetRemoteItem(item) {
    try {
      await api(`/api/remote-items/${item.id}`, { method: "DELETE" });
      remoteItemDetail = null;
      await loadRemoteItems();
    } catch (cause) {
      remoteItemsStatus = apiErrorMessage(cause);
    }
  }

  let itemShareTarget = null;
  let itemShareFriends = [];
  let itemShares = [];
  let itemShareBusy = false;
  let itemShareError = "";
  let itemShareNotice = "";

  async function openItemShare(target) {
    itemShareTarget = target;
    itemShareFriends = [];
    itemShares = [];
    itemShareBusy = false;
    itemShareError = "";
    itemShareNotice = "";
    try {
      const payload = await api("/api/remote-item-shares");
      itemShareFriends = payload.remote_friends || [];
      itemShares = payload.shares || [];
    } catch (cause) {
      itemShareError = apiErrorMessage(cause);
    }
  }

  async function shareRemoteItem(friend) {
    if (!itemShareTarget || itemShareBusy) return;
    if (!friend.instance_url) {
      itemShareError = "Esa instancia no anuncia una URL pública.";
      return;
    }
    itemShareBusy = true;
    itemShareError = "";
    itemShareNotice = "";
    try {
      const body = {
        handle: `${friend.username}@${friend.instance_url}`,
        kind: itemShareTarget.kind
      };
      if (itemShareTarget.kind === "track") {
        body.track_id = itemShareTarget.track_id;
      } else {
        body.album = itemShareTarget.album;
        body.artist = itemShareTarget.artist;
      }
      await api("/api/remote-item-shares", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      itemShareNotice = `Compartido con ${friend.display_name}.`;
      const payload = await api("/api/remote-item-shares");
      itemShares = payload.shares || [];
    } catch (cause) {
      itemShareError = apiErrorMessage(cause);
    } finally {
      itemShareBusy = false;
    }
  }

  async function revokeItemShare(share) {
    if (itemShareBusy) return;
    itemShareBusy = true;
    itemShareError = "";
    itemShareNotice = "";
    try {
      const payload = await api(`/api/remote-item-shares/${share.share_id}`, {
        method: "DELETE"
      });
      itemShares = payload.shares || [];
      itemShareNotice = `Dejaste de compartir ${share.name}.`;
    } catch (cause) {
      itemShareError = apiErrorMessage(cause);
    } finally {
      itemShareBusy = false;
    }
  }

  function closeItemShare() {
    itemShareTarget = null;
    itemShareFriends = [];
    itemShares = [];
    itemShareError = "";
    itemShareNotice = "";
  }

  async function loadFavorites() {
    favorites = await api("/api/favorites");
    if (selectedPlaylist?.automatic) {
      selectedPlaylist = { ...selectedPlaylist, tracks: favorites };
    }
  }

  async function upload(event) {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;
    if (files.length > 1) {
      pendingUploadFiles = files;
      uploadPlaylistIds = [];
      uploadNewPlaylistName = "";
      showUploadPlaylistPicker = true;
      event.target.value = "";
      return;
    }
    await runUpload(files);
  }

  async function runUpload(files) {
    if (!files?.length) return;
    error = "";
    uploading = true;
    uploadQueue = files.map((file) => ({
      name: file.name,
      status: "pending",
      detail: "En cola"
    }));
    uploadProgress = `0 de ${files.length} completadas`;

    const uploadedTrackIds = [];
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      uploadQueue = uploadQueue.map((item, itemIndex) =>
        itemIndex === index
          ? { ...item, status: "uploading", detail: "Subiendo..." }
          : item
      );
      uploadProgress = `${index} de ${files.length} completadas`;
      const form = new FormData();
      form.append("file", file);
      try {
        const uploadedTrack = await api("/api/tracks", { method: "POST", body: form });
        if (uploadedTrack.id) uploadedTrackIds.push(uploadedTrack.id);
        if (selectedPlaylistId && uploadedTrack.id) {
          await api(`/api/playlists/${selectedPlaylistId}/tracks/${uploadedTrack.id}`, { method: "POST" });
        }
        let genreDetail = "";
        if (genreLookupEnabled && uploadedTrack.id && !uploadedTrack.genre) {
          uploadQueue = uploadQueue.map((item, itemIndex) =>
            itemIndex === index
              ? { ...item, detail: "Subida completada; buscando género..." }
              : item
          );
          try {
            const result = await api(`/api/tracks/${uploadedTrack.id}/enrich-genre`, { method: "POST" });
            genreDetail = result.found
              ? ` · Género: ${result.track.genre}`
              : " · Sin género en MusicBrainz";
          } catch (cause) {
            genreDetail = " · No se pudo consultar el género";
            error = `La canción se subió, pero no se pudo consultar MusicBrainz: ${apiErrorMessage(cause)}`;
          }
        }
        uploadQueue = uploadQueue.map((item, itemIndex) =>
          itemIndex === index
            ? {
                ...item,
                status: "done",
                detail: `${uploadedTrack.duplicate ? "Ya estaba en la biblioteca" : "Subida completada"}${genreDetail}`
              }
            : item
        );
      } catch (cause) {
        uploadQueue = uploadQueue.map((item, itemIndex) =>
          itemIndex === index
            ? { ...item, status: "error", detail: cause.message }
            : item
        );
        error = "Algunas canciones no se pudieron subir.";
      }
    }
    uploadProgress = `${files.length} de ${files.length} completadas`;
    uploading = false;
    if (uploadNewPlaylistName.trim() && uploadedTrackIds.length) {
      await api("/api/playlists", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: uploadNewPlaylistName.trim(), track_ids: uploadedTrackIds })
      });
    }
    for (const playlistId of uploadPlaylistIds) {
      if (uploadedTrackIds.length) {
        await api(`/api/playlists/${playlistId}/tracks`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ track_ids: uploadedTrackIds })
        });
      }
    }
    uploadPlaylistIds = [];
    uploadNewPlaylistName = "";
    pendingUploadFiles = [];
    await Promise.all([
      loadTracks(),
      selectedPlaylistId ? selectPlaylist(playlists.find((playlist) => playlist.id === selectedPlaylistId) || { id: selectedPlaylistId }) : Promise.resolve()
    ]);
  }

  async function createPlaylist() {
    if (!playlistName.trim()) return;
    await api("/api/playlists", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: playlistName })
    });
    playlistName = "";
    await loadPlaylists();
  }

  async function importPlaylistCsv(event) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const file = formElement.querySelector('input[type="file"]')?.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("name", csvPlaylistName);
    csvImporting = true;
    error = "";
    try {
      csvImportReport = await api("/api/playlists/import/csv", {
        method: "POST",
        body: form
      });
      csvPlaylistName = "";
      formElement.reset();
      await loadPlaylists();
    } catch (cause) {
      error = cause.message;
    } finally {
      csvImporting = false;
    }
  }

  async function confirmImportCandidate(result) {
    if (!csvImportReport || !result.candidate || result.confirmed) return;
    try {
      await api(`/api/playlists/${csvImportReport.playlist_id}/tracks/${result.candidate.id}`, {
        method: "POST"
      });
      csvImportReport = {
        ...csvImportReport,
        results: csvImportReport.results.map((item) =>
          item.row === result.row ? { ...item, confirmed: true } : item
        )
      };
    } catch (cause) {
      error = cause.message;
    }
  }

  async function favorite(track) {
    await api(`/api/favorites/${track.id}`, { method: "POST" });
    await loadFavorites();
    return true;
  }

  async function unfavorite(track) {
    await api(`/api/favorites/${track.id}`, { method: "DELETE" });
    await loadFavorites();
    return true;
  }

  async function toggleFavorite(track) {
    if (!track || track.remote || track.offline) return false;
    try {
      const isFavorite = favorites.some((item) => item.id === track.id);
      return await (isFavorite ? unfavorite(track) : favorite(track));
    } catch (cause) {
      error = cause.message;
      return false;
    }
  }

  function openFavorites() {
    navigateView("library");
    searchQuery = "";
    clearRemoteSearch();
    selectedPlaylistId = null;
    selectedPlaylist = {
      id: "automatic-favorites",
      name: "Canciones que me gustan",
      role: "owner",
      visibility: "private",
      automatic: true,
      tracks: favorites
    };
  }

  async function playFavorites() {
    openFavorites();
    if (favorites.length) {
      playbackQueue = favorites;
      play(favorites[0]);
    }
  }

  async function selectPlaylist(playlist) {
    navigateView("library");
    // Opening a playlist leaves the search behind, so the results cannot hide it.
    searchQuery = "";
    clearRemoteSearch();
    selectedPlaylistId = playlist.id;
    if (!selectedPlaylist || selectedPlaylist.id !== playlist.id) {
      selectedPlaylist = {
        id: playlist.id,
        name: playlist.name,
        cover_url: playlist.cover_url || null,
        tracks: []
      };
    }
    const detail = await api(`/api/playlists/${playlist.id}`);
    if (selectedPlaylistId === playlist.id) {
      selectedPlaylist = detail;
    }
  }

  async function playPlaylist(playlist) {
    const detail = await api(`/api/playlists/${playlist.id}`);
    selectedPlaylistId = playlist.id;
    selectedPlaylist = detail;
    playbackQueue = detail.tracks || [];
    if (detail.tracks?.length) {
      play(detail.tracks[0]);
    }
  }

  // Remote tracks are played from a short-lived grant the source mints for this
  // browser. Nothing is downloaded or added to the local library.
  async function playRemoteTrack(playlist, track) {
    if (jamCode) {
      error = "No puedes reproducir audio remoto dentro de una jam.";
      return;
    }
    if (playlist.can_stream === false) {
      error = "La otra instancia no anuncia reproducción de audio.";
      return;
    }
    error = "";
    try {
      const grant = await api(
        `/api/remote-playlists/${playlist.id}/tracks/${track.id}/stream-url`,
        { method: "POST" }
      );
      const remoteTrack = {
        id: `remote:${playlist.id}:${track.id}`,
        title: track.title,
        artist: track.artist,
        album: track.album,
        duration: track.duration,
        cover_url: null,
        stream_url: grant.stream_url,
        remote: {
          playlist_id: playlist.id,
          track_id: track.id,
          playlist_name: playlist.name,
          instance_id: playlist.instance?.id
        }
      };
      playbackQueue = [remoteTrack];
      await play(remoteTrack);
    } catch (cause) {
      error = cause.message;
    }
  }

  async function playRemoteSearchMatch(source) {
    if (jamCode) {
      error = "No puedes reproducir audio remoto dentro de una jam.";
      return;
    }
    if (!source?.can_stream) {
      error = "Esa instancia no admite reproducción de audio remoto.";
      return;
    }
    error = "";
    try {
      const grant = await api(
        `/api/remote-playlists/public/${encodeURIComponent(source.instance_id)}/${source.playlist_id}/tracks/${source.track.id}/stream-url`,
        { method: "POST" }
      );
      const remoteTrack = {
        id: `remote-public:${source.instance_id}:${source.playlist_id}:${source.track.id}`,
        title: source.track.title,
        artist: source.track.artist,
        album: source.track.album,
        duration: source.track.duration,
        cover_url: null,
        stream_url: grant.stream_url,
        remote: {
          public_instance_id: source.instance_id,
          public_playlist_id: source.playlist_id,
          track_id: source.track.id,
          playlist_name: source.playlist_name,
          instance_name: source.instance_name
        }
      };
      playbackQueue = [remoteTrack];
      await play(remoteTrack);
    } catch (cause) {
      error = apiErrorMessage(cause);
    }
  }

  async function playRemoteLibraryTrack(library, track) {
    if (jamCode) {
      error = "No puedes reproducir audio remoto dentro de una jam.";
      return;
    }
    if (library.can_stream === false) {
      error = "El dueño no comparte el audio de esa biblioteca.";
      return;
    }
    error = "";
    try {
      const grant = await api(
        `/api/remote-library/${library.id}/tracks/${track.id}/stream-url`,
        { method: "POST" }
      );
      const remoteTrack = {
        id: `remote-library:${library.id}:${track.id}`,
        title: track.title,
        artist: track.artist,
        album: track.album,
        duration: track.duration,
        cover_url: null,
        stream_url: grant.stream_url,
        remote: {
          library_id: library.id,
          track_id: track.id,
          library_name: `Biblioteca de ${library.owner.display_name}`
        }
      };
      playbackQueue = [remoteTrack];
      await play(remoteTrack);
    } catch (cause) {
      error = cause.message;
    }
  }

  async function playRemoteItemTrack(item, track) {
    if (jamCode) {
      error = "No puedes reproducir audio remoto dentro de una jam.";
      return;
    }
    if (item.can_stream === false) {
      error = "La otra instancia no anuncia reproducción de audio.";
      return;
    }
    error = "";
    try {
      const grant = await api(
        `/api/remote-items/${item.id}/tracks/${track.id}/stream-url`,
        { method: "POST" }
      );
      const remoteTrack = {
        id: `remote-item:${item.id}:${track.id}`,
        title: track.title,
        artist: track.artist,
        album: track.album,
        duration: track.duration,
        cover_url: null,
        stream_url: grant.stream_url,
        remote: {
          item_id: item.id,
          track_id: track.id,
          item_name: item.name
        }
      };
      playbackQueue = [remoteTrack];
      await play(remoteTrack);
    } catch (cause) {
      error = cause.message;
    }
  }

  async function refreshRemoteStream(track) {
    if (!track?.remote) return false;
    const resumeAt = Number(audio?.currentTime) || 0;
    const endpoint = track.remote.public_instance_id
      ? `/api/remote-playlists/public/${encodeURIComponent(track.remote.public_instance_id)}/${track.remote.public_playlist_id}/tracks/${track.remote.track_id}/stream-url`
      : track.remote.playlist_id
      ? `/api/remote-playlists/${track.remote.playlist_id}/tracks/${track.remote.track_id}/stream-url`
      : track.remote.library_id
        ? `/api/remote-library/${track.remote.library_id}/tracks/${track.remote.track_id}/stream-url`
        : `/api/remote-items/${track.remote.item_id}/tracks/${track.remote.track_id}/stream-url`;
    try {
      const grant = await api(endpoint, { method: "POST" });
      const updated = { ...track, stream_url: grant.stream_url };
      playbackQueue = playbackQueue.map((item) =>
        item.id === track.id ? updated : item
      );
      pendingRemoteSeek = { id: track.id, position: resumeAt };
      currentTrack = updated;
      await tick();
      if (!audio) return true;
      audio.volume = volume;
      audio.load();
      try {
        await audio.play();
      } catch {
        isPlaying = false;
      }
      return true;
    } catch (cause) {
      error = cause.message;
      return false;
    }
  }

  async function handleAudioError() {
    isPlaying = false;
    const track = currentTrack;
    if (!track?.remote) {
      error = "No se pudo reproducir la canción";
      return;
    }
    // A grant expires while paused, seeking or buffering: ask for a fresh one and
    // resume. A track the source stopped sharing must fail once, not in a loop.
    const now = Date.now();
    if (now - remoteRetryWindowStart > 30000) {
      remoteRetryWindowStart = now;
      remoteRetryCount = 0;
    }
    if (remoteRetryCount >= 3) {
      error = "La pista remota ya no está disponible.";
      return;
    }
    remoteRetryCount += 1;
    await refreshRemoteStream(track);
  }

  async function addToSelectedPlaylist(track) {
    if (!selectedPlaylistId) return;
    await api(`/api/playlists/${selectedPlaylistId}/tracks/${track.id}`, { method: "POST" });
    selectedPlaylist = await api(`/api/playlists/${selectedPlaylistId}`);
  }

  function toggleTrackSelection(trackId) {
    selectedTrackIds = selectedTrackIds.includes(trackId)
      ? selectedTrackIds.filter((id) => id !== trackId)
      : [...selectedTrackIds, trackId];
  }

  function openTrackPlaylistPicker(trackId) {
    selectedTrackIds = [trackId];
    showPlaylistPicker = true;
  }

  function startTrackDrag(event, trackId) {
    if (!selectedTrackIds.includes(trackId)) {
      selectedTrackIds = [trackId];
    }
    event.dataTransfer.effectAllowed = "copy";
    event.dataTransfer.setData("text/auralith-track", String(trackId));
  }

  function endTrackDrag() {
    dragOverPlaylistId = null;
  }

  function dragTrackOver(event, playlistId) {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    dragOverPlaylistId = playlistId;
  }

  function leavePlaylistDrop(event) {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      dragOverPlaylistId = null;
    }
  }

  async function dropTracksOnPlaylist(event, playlistId) {
    event.preventDefault();
    dragOverPlaylistId = null;
    await addSelectedToPlaylist(playlistId);
  }

  async function addSelectedToPlaylist(playlistId) {
    const toAdd = [...selectedTrackIds];
    if (!toAdd.length) return;
    selectedTrackIds = [];
    showPlaylistPicker = false;
    try {
      await api(`/api/playlists/${playlistId}/tracks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ track_ids: toAdd })
      });
      await loadPlaylists();
      if (selectedPlaylistId === playlistId) {
        selectedPlaylist = await api(`/api/playlists/${playlistId}`);
      }
    } catch (cause) {
      error = cause.message;
    }
  }

  async function createPlaylistWithSelection(event) {
    event.preventDefault();
    const name = newPlaylistName.trim();
    if (!name) return;
    const toAdd = [...selectedTrackIds];
    newPlaylistName = "";
    selectedTrackIds = [];
    showPlaylistPicker = false;
    try {
      await api("/api/playlists", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          track_ids: toAdd
        })
      });
      await loadPlaylists();
    } catch (cause) {
      error = cause.message;
    }
  }

  async function removeFromPlaylist(track) {
    if (selectedPlaylist?.automatic) return unfavorite(track);
    await api(`/api/playlists/${selectedPlaylistId}/tracks/${track.id}`, { method: "DELETE" });
    selectedPlaylist = await api(`/api/playlists/${selectedPlaylistId}`);
  }

  async function deleteTrack(track) {
    await api(`/api/tracks/${track.id}`, { method: "DELETE" });
    if (selectedPlaylistId) selectedPlaylist = await api(`/api/playlists/${selectedPlaylistId}`);
    await Promise.all([loadTracks(), loadFavorites()]);
  }

  async function logout() {
    // Send the last listening session before the session token stops working,
    // but never keep the user waiting on a dead connection.
    await Promise.race([
      flushListening(),
      new Promise((resolve) => setTimeout(resolve, 2000))
    ]);
    await api("/api/auth/logout", { method: "POST" });
    leaveJamLocal();
    clearTimeout(devicesRetry);
    if (devicesSocket) {
      devicesSocket.onclose = null;
      devicesSocket.close();
      devicesSocket = null;
    }
    devices = [];
    remoteTargetId = null;
    sessionToken = "";
    localStorage.removeItem("auralith_session_token");
    authenticated = false;
  }

  async function saveProfile(event) {
    event.preventDefault();
    try {
      profile = await api("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: profileUsername, display_name: profileName })
      });
      profileName = profile.display_name;
      navigateView("library");
    } catch (cause) {
      error = cause.message;
    }
  }

  async function uploadProfileAvatar(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      await api("/api/profile/avatar", { method: "POST", body: form });
      profile = await api("/api/me");
    } catch (cause) {
      error = cause.message;
    }
  }

  async function createInvitation(event) {
    event.preventDefault();
    try {
      const invitation = await api("/api/owner/invitations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ display_name: invitationName })
      });
      invitationCode = invitation.code;
      invitationName = "";
      await loadOwnerUsers();
    } catch (cause) {
      error = cause.message;
    }
  }

  async function copyInvitation() {
    if (!invitationCode) return;
    await navigator.clipboard?.writeText(`${window.location.origin}/invite/${invitationCode}`);
  }

  async function revokeInvitation(invitationId) {
    await api(`/api/owner/invitations/${invitationId}`, { method: "DELETE" });
    await loadOwnerUsers();
  }

  async function deleteGuest(account) {
    if (!(await askConfirm(`¿Eliminar la cuenta de ${account.display_name}? Se borrarán también sus canciones y playlists.`, "Eliminar cuenta"))) return;
    await api(`/api/owner/users/${account.id}`, { method: "DELETE" });
    await loadOwnerUsers();
  }

  async function uploadPlaylistCover(event) {
    const file = event.target.files?.[0];
    if (!file || !selectedPlaylistId) return;
    const form = new FormData();
    form.append("file", file);
    try {
      await api(`/api/playlists/${selectedPlaylistId}/cover`, { method: "POST", body: form });
      selectedPlaylist = await api(`/api/playlists/${selectedPlaylistId}`);
      await loadPlaylists();
    } catch (cause) {
      error = cause.message;
    }
  }

  async function openSharePanel() {
    if (!selectedPlaylist?.id) return;
    sharePanelPlaylistId = selectedPlaylist.id;
    shareUsername = "";
    shareRole = "viewer";
    shareError = "";
    try {
      playlistShares = await api(`/api/playlists/${sharePanelPlaylistId}/shares`);
    } catch (cause) {
      shareError = apiErrorMessage(cause);
      playlistShares = [];
    }
  }

  function closeSharePanel() {
    sharePanelPlaylistId = null;
    shareUsername = "";
    shareRole = "viewer";
    shareError = "";
    playlistShares = [];
  }

  async function sharePlaylist(event) {
    event.preventDefault();
    if (!sharePanelPlaylistId) return;
    shareError = "";
    try {
      await api(`/api/playlists/${sharePanelPlaylistId}/shares`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: shareUsername.trim(), role: shareRole })
      });
      shareUsername = "";
      playlistShares = await api(`/api/playlists/${sharePanelPlaylistId}/shares`);
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function unsharePlaylist(accountId) {
    if (!sharePanelPlaylistId) return;
    try {
      await api(`/api/playlists/${sharePanelPlaylistId}/shares/${accountId}`, { method: "DELETE" });
      playlistShares = await api(`/api/playlists/${sharePanelPlaylistId}/shares`);
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function updateShareRole(share) {
    if (!sharePanelPlaylistId) return;
    try {
      await api(`/api/playlists/${sharePanelPlaylistId}/shares/${share.user_id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: share.role === "editor" ? "viewer" : "editor" })
      });
      playlistShares = await api(`/api/playlists/${sharePanelPlaylistId}/shares`);
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function sharePlaylistWithFriend(friend) {
    if (!sharePanelPlaylistId) return;
    shareError = "";
    try {
      await api(`/api/playlists/${sharePanelPlaylistId}/shares/friends/${friend.user.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: shareRole })
      });
      playlistShares = await api(`/api/playlists/${sharePanelPlaylistId}/shares`);
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function togglePlaylistLibrary(playlist) {
    try {
      await api(`/api/playlists/${playlist.id}/library`, {
        method: playlist.saved ? "DELETE" : "POST"
      });
      await loadPlaylists();
      if (selectedPlaylist?.id === playlist.id) {
        selectedPlaylist = await api(`/api/playlists/${playlist.id}`);
      }
    } catch (cause) {
      error = cause.message;
    }
  }

  function connectJamSocket() {
    closeJamSocket();
    if (!jamCode) return;
    if (remoteJamId) {
      refreshRemoteJam();
      remoteJamPoller = setInterval(refreshRemoteJam, 1800);
      return;
    }
    const base = API_BASE || window.location.origin;
    const socket = new WebSocket(`${base.replace(/^http/, "ws")}/ws/jam/${jamCode}`);
    jamSocket = socket;
    socket.onopen = () => socket.send(JSON.stringify({ token: sessionToken }));
    socket.onmessage = (event) => {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message.type === "state") {
        // The server sends the whole jam after every change, so the queue never drifts.
        jamState = message.state;
        applyJamPlayback(message.state);
      } else if (message.type === "participants") {
        jamState = { ...jamState, participants: message.participants };
      } else if (message.type === "ended") {
        leaveJamLocal();
        jamError = "El anfitrión terminó el jam";
      }
    };
    socket.onclose = () => {
      if (jamSocket === socket) jamSocket = null;
    };
  }

  function closeJamSocket() {
    if (jamSocket) {
      jamSocket.onclose = null;
      jamSocket.close();
      jamSocket = null;
    }
    if (remoteJamPoller) {
      clearInterval(remoteJamPoller);
      remoteJamPoller = null;
    }
  }

  function leaveJamLocal() {
    closeJamSocket();
    localStorage.removeItem("auralith_jam");
    localStorage.removeItem("auralith_remote_jam");
    jamCode = "";
    jamState = null;
    remoteJamId = null;
    remoteJamPlaylistId = null;
    remoteJamPlaylistTracks = [];
  }

  async function resumeJam() {
    const storedRemoteId = Number(localStorage.getItem("auralith_remote_jam"));
    if (Number.isInteger(storedRemoteId) && storedRemoteId > 0) {
      try {
        const result = await api(`/api/remote-jams/${storedRemoteId}/state`);
        const invite = remoteJams.find((item) => item.id === storedRemoteId);
        remoteJamId = storedRemoteId;
        remoteJamPlaylistId = invite?.playlist_id || result.state?.playlist_id;
        if (remoteJamPlaylistId) {
          const playlist = await api(`/api/remote-playlists/${remoteJamPlaylistId}`);
          remoteJamPlaylistTracks = playlist.tracks || [];
        }
        jamCode = result.state?.code || invite?.code || "";
        jamState = result.state;
        connectJamSocket();
      } catch {
        leaveJamLocal();
      }
      return;
    }
    const stored = localStorage.getItem("auralith_jam");
    if (!stored) return;
    try {
      const result = await api("/api/jams/join", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: stored })
      });
      jamCode = result.code;
      jamState = result.state;
      connectJamSocket();
    } catch {
      localStorage.removeItem("auralith_jam");
    }
  }

  async function leaveJam() {
    if (remoteJamId) {
      try {
        await api(`/api/remote-jams/${remoteJamId}/leave`, { method: "POST" });
      } catch (cause) {
        jamError = apiErrorMessage(cause);
      }
      await loadRemoteJams();
    }
    leaveJamLocal();
    if (audio) audio.pause();
  }

  async function refreshRemoteJam() {
    if (!remoteJamId || remoteJamPolling) return;
    remoteJamPolling = true;
    try {
      const result = await api(`/api/remote-jams/${remoteJamId}/state`);
      const state = result.state;
      const remotePlaylist = remotePlaylists.find(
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
      jamCode = state.code;
      jamState = state;
      jamError = "";
      await applyJamPlayback(state);
    } catch (cause) {
      jamError = apiErrorMessage(cause);
      const message = String(cause.message || "").toLowerCase();
      if (["ended", "revoked", "not found", "no longer", "not paired"].some((part) => message.includes(part))) {
        leaveJamLocal();
        if (audio) audio.pause();
        await loadRemoteJams();
      }
    } finally {
      remoteJamPolling = false;
    }
  }

  async function joinRemoteJam(invite) {
    jamError = "";
    try {
      const result = await api(`/api/remote-jams/${invite.id}/join`, { method: "POST" });
      remoteJamId = invite.id;
      remoteJamPlaylistId = result.playlist_id;
      const playlist = await api(`/api/remote-playlists/${result.playlist_id}`);
      remoteJamPlaylistTracks = playlist.tracks || [];
      jamCode = result.state.code;
      jamState = result.state;
      localStorage.removeItem("auralith_jam");
      localStorage.setItem("auralith_remote_jam", String(invite.id));
      connectJamSocket();
      await refreshRemoteJam();
      await loadRemoteJams();
    } catch (cause) {
      jamError = apiErrorMessage(cause);
      await loadRemoteJams();
      leaveJamLocal();
    }
  }

  async function inviteRemoteJam() {
    if (!jamCode || !jamInvitePlaylistId || !jamInviteFriendKey) return;
    jamInviteStatus = "";
    try {
      const [instanceId, remoteKey] = jamInviteFriendKey.split("|");
      const friend = jamRemoteFriends.find(
        (item) => item.instance_id === instanceId && item.key === remoteKey
      );
      if (!friend) throw new Error("Elige un amigo remoto válido.");
      await api(`/api/jams/${jamCode}/federate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instance_id: instanceId,
          remote_key: remoteKey,
          playlist_id: Number(jamInvitePlaylistId)
        })
      });
      jamInviteStatus = `Invitación enviada a ${friend.display_name || friend.username}.`;
      jamInviteFriendKey = "";
    } catch (cause) {
      jamInviteStatus = apiErrorMessage(cause);
    }
  }

  async function applyJamPlayback(state) {
    const track = state?.current_track;
    if (!track) {
      if (audio && !audio.paused) audio.pause();
      return;
    }
    if (currentTrack?.id !== track.id) {
      await play(track);
    }
    if (!audio) return;
    const target = Number(state.position) || 0;
    if (Math.abs(audio.currentTime - target) > 1.5) audio.currentTime = target;
    if (state.is_playing) {
      audio.play().catch(() => {});
    } else if (!audio.paused) {
      audio.pause();
    }
  }

  async function createJam() {
    jamError = "";
    try {
      const result = await api("/api/jams", { method: "POST" });
      jamCode = result.code;
      localStorage.setItem("auralith_jam", result.code);
      jamState = result.state;
      connectJamSocket();
    } catch (cause) {
      jamError = cause.message;
    }
  }

  async function joinJam() {
    const code = jamJoinCode.trim().toUpperCase();
    if (!code) return;
    jamError = "";
    try {
      const result = await api("/api/jams/join", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code })
      });
      jamCode = result.code;
      localStorage.setItem("auralith_jam", result.code);
      jamJoinCode = "";
      jamState = result.state;
      connectJamSocket();
      applyJamPlayback(result.state);
    } catch (cause) {
      jamError = cause.message;
    }
  }

  async function jamControl(action, extra = {}) {
    if (!jamCode) return;
    try {
      const payload = { action, ...extra };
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
      jamError = cause.message;
    }
  }

  async function jamQueueTrack(track, front = false) {
    if (!jamCode) return false;
    try {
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
      jamError = cause.message;
      return false;
    }
  }

  async function jamMoveQueueItem(item, direction) {
    if (!jamCode) return;
    try {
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
      jamError = cause.message;
    }
  }

  async function jamRemoveQueueItem(item) {
    if (!jamCode) return;
    try {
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
      jamError = cause.message;
    }
  }

  async function endJam() {
    if (!jamCode) return;
    if (remoteJamId) {
      await leaveJam();
      return;
    }
    try {
      await api(`/api/jams/${jamCode}/end`, { method: "POST" });
    } catch (cause) {
      jamError = cause.message;
    }
    leaveJam();
  }

  async function downloadBackup() {
    try {
      // A relative URL would hit the web origin, not the API, and a new tab cannot
      // carry the bearer token, so fetch the archive and save it as a blob.
      const headers = new Headers();
      if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
      const response = await fetch(`${API_BASE}/api/backup`, { headers, credentials: "include" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "No se pudo crear la copia de seguridad");
      }
      const disposition = response.headers.get("Content-Disposition") || "";
      const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || "auralith-backup.zip";
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      error = "";
    } catch (cause) {
      error = cause.message;
    }
  }

  async function restoreBackup(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      await api("/api/restore", { method: "POST", body: form });
      await load();
      error = "";
    } catch (cause) {
      error = cause.message;
    }
  }

  async function exportListeningHistory() {
    if (historyBusy) return;
    historyBusy = true;
    historyStatus = "";
    try {
      // Same reason as the backup: a plain link would not carry the session token.
      const headers = new Headers();
      if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
      const response = await fetch(`${API_BASE}/api/stats/plays/export`, {
        headers,
        credentials: "include"
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "No se pudo exportar el historial");
      }
      const disposition = response.headers.get("Content-Disposition") || "";
      const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || "auralith-historico.csv";
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      historyStatus = "Historial exportado.";
    } catch (cause) {
      historyStatus = cause.message;
    } finally {
      historyBusy = false;
    }
  }

  async function deleteListeningHistory(days) {
    if (historyBusy) return;
    const scope = days ? `las escuchas de hace más de ${days} días` : "todo el historial de escucha";
    // Deleting plays rewrites the stats and the wrapped summary, so confirm first.
    if (!(await askConfirm(`Se borrarán ${scope}. No se puede deshacer.`, "Borrar historial"))) return;
    historyBusy = true;
    historyStatus = "";
    try {
      const query = days ? `?days=${encodeURIComponent(days)}` : "?everything=true";
      const result = await api(`/api/stats/plays${query}`, { method: "DELETE" });
      const deleted = Number(result?.deleted) || 0;
      historyStatus = deleted === 1 ? "Se borró 1 escucha." : `Se borraron ${deleted} escuchas.`;
      if (activeView === "stats") await loadStats(statsPeriod);
    } catch (cause) {
      historyStatus = cause.message;
    } finally {
      historyBusy = false;
    }
  }

  async function play(track) {
    if (!track?.stream_url) {
      error = "No se pudo reproducir la canción";
      return;
    }
    if (currentTrack?.id !== track.id) flushListening();
    resumeState = null;
    if (!playbackQueue.some((item) => item.id === track.id)) {
      playbackQueue = [track];
    }
    if (currentTrack?.id === track.id && audio) {
      if (audio.paused) {
        audio.play();
        playerVisible = true;
      } else {
        audio.pause();
      }
      return;
    }
    currentTrack = track;
    playerVisible = true;
    progress = 0;
    duration = 0;
    remoteRetryCount = 0;
    remoteRetryWindowStart = 0;
    pendingRemoteSeek = null;
    recordPlay(track);
    updateMediaSession(track);
    await tick();
    if (audio) {
      audio.volume = volume;
      audio.load();
      try {
        await audio.play();
      } catch {
        isPlaying = false;
      }
    }
  }

  function togglePlayback() {
    if (jamCode) {
      jamControl(jamState?.is_playing ? "pause" : "play", { position: audio?.currentTime || 0 });
      return;
    }
    if (!audio) return;
    if (audio.paused) {
      audio.play();
      playerVisible = true;
    } else {
      audio.pause();
    }
  }

  function getNextQueueIndex() {
    return nextQueueIndex(playbackQueue, currentTrack?.id, { shuffle: shuffleMode });
  }

  function playNext() {
    if (jamCode) {
      jamControl("next");
      return;
    }
    const index = getNextQueueIndex();
    if (index >= 0) play(playbackQueue[index]);
  }

  // Every play button goes through here, so a jam never plays something its members cannot hear.
  function playTrack(track) {
    if (jamCode) {
      jamControl("play", { track_id: track.id, position: 0 });
      return;
    }
    if (
      activeView === "library" &&
      !searchQuery.trim() &&
      selectedPlaylist?.tracks?.some((item) => item.id === track.id)
    ) {
      playbackQueue = selectedPlaylist.tracks;
    } else if (!playbackQueue.some((item) => item.id === track.id)) {
      playbackQueue = [track];
    }
    play(track);
  }

  function playPrevious() {
    if (jamCode) {
      jamControl("seek", { position: 0 });
      return;
    }
    if (!playbackQueue.length) return;
    if (audio?.currentTime > 3) {
      audio.currentTime = 0;
      return;
    }
    const currentIndex = playbackQueue.findIndex((track) => track.id === currentTrack?.id);
    const index = currentIndex > 0 ? currentIndex - 1 : playbackQueue.length - 1;
    play(playbackQueue[index]);
  }

  function toggleShuffle() {
    shuffleMode = !shuffleMode;
  }

  function enqueueTrack(tracksOrTrack, front = false) {
    const incoming = (Array.isArray(tracksOrTrack) ? tracksOrTrack : [tracksOrTrack]).filter(Boolean);
    if (!incoming.length) return false;
    if (jamCode) {
      if (incoming.length === 1) return jamQueueTrack(incoming[0], front);
      // Queue the batch one by one so the server keeps the arrival order.
      return (async () => {
        let succeeded = true;
        for (const track of incoming) {
          if (!(await jamQueueTrack(track, front))) succeeded = false;
        }
        return succeeded;
      })();
    }
    const { queue, added } = addToQueue(playbackQueue, incoming, {
      currentTrackId: currentTrack?.id,
      front
    });
    if (!added.length) return false;
    playbackQueue = queue;
    if (!currentTrack) play(queue[0]);
    return true;
  }

  function reorderQueuedTrack(fromId, toId) {
    playbackQueue = reorderQueue(playbackQueue, fromId, toId, {
      currentTrackId: currentTrack?.id
    });
  }

  function removeQueuedTrack(trackId) {
    playbackQueue = playbackQueue.filter((track) => track.id !== trackId);
  }

  function moveQueuedTrack(trackId, direction) {
    const index = playbackQueue.findIndex((track) => track.id === trackId);
    const firstUpcomingIndex = currentQueueIndex >= 0
      ? currentQueueIndex + 1
      : 0;
    const destination = index + direction;
    if (
      index < firstUpcomingIndex ||
      destination < firstUpcomingIndex ||
      destination >= playbackQueue.length
    ) {
      return;
    }
    const nextQueue = [...playbackQueue];
    const [track] = nextQueue.splice(index, 1);
    nextQueue.splice(destination, 0, track);
    playbackQueue = nextQueue;
  }

  function clearPlaybackQueue() {
    playbackQueue = currentTrack ? [currentTrack] : [];
  }

  function cycleLoopMode() {
    loopMode = loopMode === "off" ? "all" : loopMode === "all" ? "one" : "off";
  }

  function handleTrackEnded() {
    flushListening();
    if (jamCode) {
      // Every member's player reports the end; the server advances only once.
      jamControl("next", {
        expected_track_id: currentTrack?.remote?.remote_jam_id
          ? currentTrack.remote.source_track_id
          : currentTrack?.id
      });
      return;
    }
    if (loopMode === "one") {
      if (audio) {
        audio.currentTime = 0;
        audio.play();
      }
      return;
    }
    const currentIndex = playbackQueue.findIndex((track) => track.id === currentTrack?.id);
    if (loopMode === "all" || currentIndex < playbackQueue.length - 1) {
      playNext();
    }
  }

  function toggleUploadPlaylist(playlistId) {
    uploadPlaylistIds = uploadPlaylistIds.includes(playlistId)
      ? uploadPlaylistIds.filter((id) => id !== playlistId)
      : [...uploadPlaylistIds, playlistId];
  }

  async function confirmUploadPlaylist() {
    showUploadPlaylistPicker = false;
    await runUpload(pendingUploadFiles);
  }

  function seek(event) {
    if (!audio || !duration) return;
    const next = Number(event.currentTarget.value);
    audio.currentTime = next;
    progress = next;
  }

  function changeVolume(event) {
    volume = Number(event.currentTarget.value);
    if (audio) audio.volume = volume;
    try {
      localStorage.setItem("auralith_volume", String(volume));
    } catch {}
  }

  function pullTouchStart(event) {
    if (event.touches.length !== 1) return;
    const panel = event.currentTarget;
    if (panel.scrollTop <= 0) {
      pullStart = event.touches[0].clientY;
      pulling = true;
    }
  }

  function pullTouchMove(event) {
    if (!pulling) return;
    const distance = event.touches[0].clientY - pullStart;
    if (distance > 0) {
      pullDistance = Math.min(distance * 0.55, 96);
    }
  }

  async function pullTouchEnd() {
    if (!pulling) return;
    pulling = false;
    if (pullDistance >= 64) {
      refreshing = true;
      pullDistance = 64;
      await Promise.all([loadTracks(), loadPlaylists(), loadFavorites()]);
    }
    refreshing = false;
    pullDistance = 0;
  }

  function updateMediaSession(track) {
    if (!("mediaSession" in navigator) || !track) return;
    const artwork = track.cover_url
      ? [{ src: assetUrl(track.cover_url), sizes: "512x512", type: "image/webp" }]
      : [{ src: `${window.location.origin}/icon.svg`, sizes: "any", type: "image/svg+xml" }];
    navigator.mediaSession.metadata = new MediaMetadata({
      title: text(track.title, "Canción sin título"),
      artist: text(track.artist, "Auralith"),
      album: text(track.album, "Auralith"),
      artwork
    });
    syncMediaSession();
  }

  // Windows reads playbackState and position from the Media Session to draw the taskbar
  // controls of an installed PWA, so keep them in step with the audio element.
  function syncMediaSession() {
    if (!("mediaSession" in navigator)) return;
    navigator.mediaSession.playbackState = audio && !audio.paused ? "playing" : "paused";
    if (audio && Number.isFinite(audio.duration) && audio.duration > 0) {
      try {
        navigator.mediaSession.setPositionState({
          duration: audio.duration,
          playbackRate: audio.playbackRate || 1,
          position: Math.min(audio.currentTime, audio.duration)
        });
      } catch {}
    }
  }

  // Handlers are registered once, so the taskbar buttons keep working across track changes.
  function setupMediaSession() {
    if (!("mediaSession" in navigator)) return;
    const actions = {
      play: () => {
        if (jamCode ? !jamState?.is_playing : audio?.paused) togglePlayback();
      },
      pause: () => {
        if (jamCode ? jamState?.is_playing : !audio?.paused) togglePlayback();
      },
      previoustrack: playPrevious,
      nexttrack: playNext,
      seekto: (details) => {
        if (audio && Number.isFinite(details.seekTime)) audio.currentTime = details.seekTime;
      },
      seekbackward: () => {
        if (audio) audio.currentTime = Math.max(0, audio.currentTime - 10);
      },
      seekforward: () => {
        if (audio) audio.currentTime = Math.min(duration || Infinity, audio.currentTime + 10);
      }
    };
    for (const [action, handler] of Object.entries(actions)) {
      try {
        navigator.mediaSession.setActionHandler(action, handler);
      } catch {
        // Some browsers do not support every action; the others still work.
      }
    }
  }

  // Devices: each signed-in tab reports what it plays and can receive commands from the others.
  function describeDevice() {
    const ua = navigator.userAgent;
    const os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Mac OS/.test(ua) ? "Mac" : "Linux";
    const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Navegador";
    const installed = window.matchMedia?.("(display-mode: standalone)").matches ? " · app" : "";
    return `${os} · ${browser}${installed}`;
  }

  function connectDevicesSocket() {
    clearTimeout(devicesRetry);
    if (devicesSocket) {
      devicesSocket.onclose = null;
      devicesSocket.close();
    }
    const base = API_BASE || window.location.origin;
    const socket = new WebSocket(`${base.replace(/^http/, "ws")}/ws/devices`);
    devicesSocket = socket;
    socket.onopen = () => socket.send(JSON.stringify({ token: sessionToken, device_id: deviceId, name: describeDevice() }));
    socket.onmessage = (event) => {
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message.type === "devices") {
        devices = message.devices;
        if (remoteTargetId && !devices.some((device) => device.device_id === remoteTargetId)) remoteTargetId = null;
      } else if (message.type === "relay") {
        handleRelay(message.from, message.message);
      }
    };
    socket.onclose = () => {
      if (devicesSocket !== socket) return;
      devicesSocket = null;
      devices = [];
      remoteTargetId = null;
      if (authenticated) devicesRetry = setTimeout(connectDevicesSocket, 4000);
    };
  }

  function publishPresence() {
    if (devicesSocket?.readyState !== WebSocket.OPEN) return;
    devicesSocket.send(JSON.stringify({
      type: "presence",
      is_playing: Boolean(audio && !audio.paused),
      position: audio?.currentTime || 0,
      track: currentTrack
        ? { id: currentTrack.id, title: currentTrack.title, artist: currentTrack.artist, cover_url: currentTrack.cover_url }
        : null
    }));
  }

  function sendRelay(target, message) {
    if (devicesSocket?.readyState !== WebSocket.OPEN) return;
    devicesSocket.send(JSON.stringify({ type: "relay", target, message }));
  }

  async function handleRelay(from, message) {
    if (!message || typeof message !== "object") return;
    switch (message.cmd) {
      case "play":
        if (audio?.paused && currentTrack) audio.play();
        break;
      case "pause":
        audio?.pause();
        break;
      case "next":
        playNext();
        break;
      case "prev":
        playPrevious();
        break;
      case "seek":
        if (audio) audio.currentTime = Number(message.position) || 0;
        break;
      case "handoff":
        // The device that wants the music takes over: send it our track and stop here.
        if (!currentTrack || !audio) break;
        if (currentTrack.remote) {
          // A remote URL is a short-lived grant for this browser; handing it to
          // another device would give it an expiring link. The track stays here.
          error = "Las pistas de otras instancias no se pueden transferir.";
          break;
        }
        sendRelay(from, { cmd: "load", track: currentTrack, position: audio.currentTime, playing: !audio.paused });
        audio.pause();
        break;
      case "load":
        loadRemote(message);
        break;
    }
  }

  async function loadRemote(message) {
    const track = message.track;
    if (!track?.stream_url || track.remote) return;
    if (currentTrack?.id === track.id && audio) {
      audio.currentTime = Number(message.position) || 0;
      if (message.playing) audio.play();
      else audio.pause();
      return;
    }
    pendingLoad = message;
    await play(track);
  }

  function controlDevice(action) {
    if (remoteTargetId) sendRelay(remoteTargetId, { cmd: action });
  }

  function toggleRemoteTarget(device) {
    remoteTargetId = remoteTargetId === device.device_id ? null : device.device_id;
  }

  function takeOverPlayback(device) {
    // The playing device answers with its track; see the "handoff" case above.
    sendRelay(device.device_id, { cmd: "handoff" });
  }

  // State changes that child components ask for through callbacks.
  function goHome() {
    navigateView("library");
    searchQuery = "";
    clearRemoteSearch();
    selectedPlaylistId = null;
    selectedPlaylist = null;
    visibleTracks = tracks;
  }

  async function goSearch() {
    navigateView("library");
    await tick();
    searchInput?.focus();
  }

  function openArtist(name, album = null) {
    const resolved = typeof name === "string" && name.trim() ? name.trim() : "Artista desconocido";
    history.pushState({ view: "artist" }, "", `/artist/${encodeURIComponent(resolved)}`);
    selectedArtistKey = artistKeyForName(resolved);
    selectedArtistAlbum = album;
    activeView = "artist";
    nowPlayingOpen = false;
    if (mainPanel) mainPanel.scrollTop = 0;
  }

  function playCollection(collection) {
    const playable = (collection || []).filter((track) => track?.stream_url);
    if (!playable.length) return;
    playbackQueue = playable;
    play(playable[0]);
  }

  function loadPlayCounts() {
    try {
      return JSON.parse(localStorage.getItem("auralith_play_counts") || "{}") || {};
    } catch {
      return {};
    }
  }

  function recordPlay(track) {
    // Remote tracks belong to another instance: they must not enter the local
    // play counts, favorites or listening history.
    if (!track?.id || track.remote || track.offline) return;
    playCounts = { ...playCounts, [track.id]: (playCounts[track.id] || 0) + 1 };
    try {
      localStorage.setItem("auralith_play_counts", JSON.stringify(playCounts));
    } catch {}
  }

  async function toggleCurrentFavorite() {
    if (!currentTrack) return;
    if (currentTrack.offline) {
      error = "Las copias offline no se guardan en favoritos.";
      return;
    }
    if (currentTrack.remote) {
      error = "Las pistas de otras instancias no se guardan en favoritos.";
      return;
    }
    return toggleFavorite(currentTrack);
  }

  async function loadWrapped(year) {
    const request = ++wrappedRequestId;
    wrappedLoading = true;
    wrappedError = "";
    try {
      const years = await api("/api/stats/years");
      const result = await api(`/api/stats/wrapped?year=${encodeURIComponent(year)}`);
      // Changing the year quickly can make an older response arrive last.
      if (request !== wrappedRequestId) return;
      wrappedYears = years;
      wrapped = result;
      wrappedYear = result.year;
    } catch (cause) {
      if (request === wrappedRequestId) wrappedError = cause.message;
    } finally {
      if (request === wrappedRequestId) wrappedLoading = false;
    }
  }

  async function loadStats(period = statsPeriod) {
    const request = ++statsRequestId;
    statsLoading = true;
    statsError = "";
    try {
      const [overview, layout] = await Promise.all([
        api(`/api/stats/overview?period=${encodeURIComponent(period)}`),
        api("/api/stats/dashboard")
      ]);
      if (request !== statsRequestId) return;
      statsOverview = overview;
      statsPeriod = period;
      dashboardWidgets = layout.widgets || [];
    } catch (cause) {
      if (request === statsRequestId) statsError = cause.message;
    } finally {
      if (request === statsRequestId) statsLoading = false;
    }
  }

  // Layout writes are chained so two quick edits cannot reach the server out of
  // order and leave the older design stored. Only the newest answer is applied.
  function saveDashboardWidgets(widgets) {
    const request = ++dashboardSaveId;
    dashboardWidgets = widgets;
    dashboardSaving = true;
    statsError = "";
    dashboardSaveChain = dashboardSaveChain.then(async () => {
      try {
        const saved = await api("/api/stats/dashboard", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ widgets })
        });
        if (request === dashboardSaveId) dashboardWidgets = saved.widgets || widgets;
      } catch (cause) {
        if (request !== dashboardSaveId) return;
        statsError = cause.message;
        // Do not leave edits on screen that the server rejected.
        await loadStats(statsPeriod);
      } finally {
        if (request === dashboardSaveId) dashboardSaving = false;
      }
    });
    return dashboardSaveChain;
  }

  function resetDashboard() {
    const request = ++dashboardSaveId;
    dashboardSaving = true;
    statsError = "";
    dashboardSaveChain = dashboardSaveChain.then(async () => {
      try {
        const saved = await api("/api/stats/dashboard/reset", { method: "POST" });
        if (request === dashboardSaveId) dashboardWidgets = saved.widgets || [];
      } catch (cause) {
        if (request === dashboardSaveId) statsError = cause.message;
      } finally {
        if (request === dashboardSaveId) dashboardSaving = false;
      }
    });
    return dashboardSaveChain;
  }

  // Listening time is measured from the media element, so seeks and buffering do not
  // count as minutes. One report is sent per track session.
  function trackListening(element) {
    // Listening time is reported to this instance only; a remote track counts
    // on the instance that owns it, not here.
    if (!currentTrack || currentTrack.remote || element.paused) return;
    if (!listenedTrack || listenedTrack.id !== currentTrack.id) {
      flushListening();
      listenedTrack = currentTrack;
      listenedSeconds = 0;
      listenedAt = element.currentTime;
      return;
    }
    const delta = element.currentTime - listenedAt;
    listenedAt = element.currentTime;
    if (delta > 0 && delta <= 5) listenedSeconds += delta;
  }

  function flushListening({ keepalive = false } = {}) {
    const track = listenedTrack;
    const seconds = Math.round(listenedSeconds);
    listenedTrack = null;
    listenedSeconds = 0;
    listenedAt = 0;
    // Very short previews are noise, and the API rejects them anyway.
    if (!track || track.remote || track.offline || seconds < 5) return Promise.resolve();
    const headers = new Headers({ "Content-Type": "application/json" });
    if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
    return fetch(`${API_BASE}/api/stats/plays`, {
      method: "POST",
      headers,
      credentials: "include",
      keepalive,
      body: JSON.stringify({ track_id: track.id, seconds })
    }).catch(() => {});
  }

  function closeUploadPlaylistPicker() {
    showUploadPlaylistPicker = false;
    pendingUploadFiles = [];
  }

  setupMediaSession();
  setInterval(publishPresence, 5000);

  // Keep the last partial session when the tab is hidden or closed.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      flushListening({ keepalive: true });
      persistPlayerState();
    }
  });
  window.addEventListener("pagehide", () => {
    flushListening({ keepalive: true });
    persistPlayerState();
  });

  load().catch(() => {});
</script>

{#if !authenticated}
  <LoginView
    {inviteCode}
    bind:username
    bind:password
    bind:inviteUsername
    bind:invitePassword
    bind:inviteDisplayName
    {error}
    onActivateInvite={activateInvite}
    onLogin={login}
  />
{:else}
  <div class="app-shell" class:player-visible={playerVisible}>
    <Sidebar
      {activeView}
      {showDevicesPanel}
      {playlists}
      {selectedPlaylistId}
      favoriteSelected={selectedPlaylist?.automatic || false}
      favoriteCount={favorites.length}
      {dragOverPlaylistId}
      bind:playlistName
      {profile}
      {profileName}
      onNavigate={navigateView}
      onHome={goHome}
      onSearch={goSearch}
      onToggleDevices={() => showDevicesPanel = !showDevicesPanel}
      onUpload={upload}
      onCreatePlaylist={createPlaylist}
      onSelectPlaylist={selectPlaylist}
      onOpenFavorites={openFavorites}
      onPlayFavorites={playFavorites}
      onPlayPlaylist={playPlaylist}
      onDragOver={dragTrackOver}
      onDragLeave={leavePlaylistDrop}
      onDrop={dropTracksOnPlaylist}
    />

    <main
      class="main-panel"
      bind:this={mainPanel}
      ontouchstart={pullTouchStart}
      ontouchmove={pullTouchMove}
      ontouchend={pullTouchEnd}
    >
      {#if pullDistance > 0}
        <div
          class="pull-refresh"
          class:ready={pullDistance >= 64}
          style={`transform: translateY(${pullDistance}px)`}
        >
          <span>{refreshing ? "↻" : pullDistance >= 64 ? "↓" : "↕"}</span>
        </div>
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
      {#if activeView === "jam"}
        <JamPage
          {jamCode}
          {remoteJamId}
          {jamState}
          {jamError}
          bind:jamJoinCode
          bind:jamSearch
          {tracks}
          {profile}
          {playlists}
          {remoteJams}
          remoteFriends={jamRemoteFriends}
          remotePlaylistTracks={remoteJamPlaylistTracks}
          bind:jamInvitePlaylistId
          bind:jamInviteFriendKey
          {jamInviteStatus}
          onCreate={createJam}
          onJoin={joinJam}
          onRemoteJoin={joinRemoteJam}
          onInviteRemote={inviteRemoteJam}
          onLeave={leaveJam}
          onEnd={endJam}
          onTogglePlayback={togglePlayback}
          onControl={jamControl}
          onMoveQueueItem={jamMoveQueueItem}
          onRemoveQueueItem={jamRemoveQueueItem}
          onPlayTrack={playTrack}
          onEnqueue={enqueueTrack}
        />
      {/if}
      {#if activeView === "profile"}
        <ProfilePage
          {profile}
          bind:profileName
          bind:profileUsername
          bind:invitationName
          {invitationCode}
          {ownerUsers}
          {ownerInvitations}
          onNavigate={navigateView}
          onSave={saveProfile}
          onUploadAvatar={uploadProfileAvatar}
          {historyStatus}
          {historyBusy}
          {storageSettings}
          {storageBusy}
          {storageStatus}
          onChangeStorageMode={changeStorageMode}
          {genreLookupEnabled}
          onChangeGenreLookup={setGenreLookupEnabled}
          {federationSettings}
          {federationBusy}
          {federationStatus}
          {federationSecret}
          bind:federationUrl
          onChangeFederationMode={changeFederationMode}
          onChangeFederationOutboxPage={changeFederationOutboxPage}
          onRetryFederationDelivery={retryFederationDelivery}
          onAddFederationInstance={addFederationInstance}
          onBlockFederationInstance={blockFederationInstance}
          onUnblockFederationInstance={unblockFederationInstance}
          onRemoveFederationInstance={removeFederationInstance}
          onAcceptFederationRequest={acceptFederationRequest}
          onRejectFederationRequest={rejectFederationRequest}
          {friends}
          {friendsBusy}
          {friendsStatus}
          bind:friendUsername
          onSendFriendRequest={sendFriendRequest}
          onAcceptFriend={acceptFriend}
          onDeclineFriend={declineFriend}
          onCancelFriend={cancelFriend}
          onRemoveFriend={removeFriend}
          onBlockFriend={blockFriend}
          onUnblockFriend={unblockFriend}
          onAcceptRemoteFriend={acceptRemoteFriend}
          onDeclineRemoteFriend={declineRemoteFriend}
          onCancelRemoteFriend={cancelRemoteFriend}
          onRemoveRemoteFriend={removeRemoteFriend}
          onBlockRemoteFriend={blockRemoteFriend}
          onUnblockRemoteFriend={unblockRemoteFriend}
          onOpenRemoteProfile={openRemoteProfile}
          onSaveRemoteProfile={saveRemoteProfile}
          {remoteProfileBusy}
          {remoteProfileStatus}
          {libraryShares}
          onShareLibrary={shareLibraryWithRemote}
          onRevokeLibraryShare={revokeLibraryShare}
          onToggleLibraryAudio={toggleLibraryAudio}
          onDownloadBackup={downloadBackup}
          onRestoreBackup={restoreBackup}
          onExportHistory={exportListeningHistory}
          onDeleteHistory={deleteListeningHistory}
          onLogout={logout}
          onCreateInvitation={createInvitation}
          onCopyInvitation={copyInvitation}
          onRevokeInvitation={revokeInvitation}
          onDeleteGuest={deleteGuest}
        />
      {:else if activeView === "offline"}
        <OfflineDownloadsPage
          downloads={offlineDownloads}
          status={offlineStatus}
          usedBytes={offlineUsedBytes}
          quotaBytes={offlineQuotaBytes}
          maxFileBytes={offlineMaxFileBytes}
          onPlay={playOfflineDownload}
          onDelete={deleteOfflineDownload}
        />
      {:else if activeView === "playlists"}
        <PlaylistsPage
          {playlists}
          favoriteCount={favorites.length}
          onOpenFavorites={openFavorites}
          onPlayFavorites={playFavorites}
          bind:playlistName
          bind:csvPlaylistName
          {csvImporting}
          {csvImportReport}
          onCreatePlaylist={createPlaylist}
          onImportCsv={importPlaylistCsv}
          onCloseReport={() => csvImportReport = null}
          onConfirmCandidate={confirmImportCandidate}
          onNavigate={navigateView}
          onSelectPlaylist={selectPlaylist}
          onToggleLibrary={togglePlaylistLibrary}
          onPlayPlaylist={playPlaylist}
          onSetVisibility={setPlaylistVisibility}
          onSetDownloads={setPlaylistDownloads}
          onPlayRemoteTrack={playRemoteTrack}
          onDownloadRemoteTrack={downloadRemoteTrack}
          offlineStatus={offlineStatus}
          {remotePlaylists}
          {remotePlaylistDetail}
          {remotePlaylistsStatus}
          onOpenRemotePlaylist={openRemotePlaylist}
          onRefreshRemotePlaylist={refreshRemotePlaylist}
          onForgetRemotePlaylist={forgetRemotePlaylist}
          onLoadRemoteShares={loadRemoteShares}
          onShareRemote={sharePlaylistWithRemote}
          onRevokeRemoteShare={revokeRemotePlaylistShare}
          onToggleRemoteDownload={toggleRemotePlaylistDownloads}
          {publicPlaylistInstances}
          bind:publicPlaylistInstanceId
          {publicPlaylists}
          publicPlaylistsTotal={publicPlaylistsTotal}
          {publicPlaylistsStatus}
          {publicPlaylistsBusy}
          onLoadPublicPlaylists={loadPublicPlaylists}
          onLoadMorePublicPlaylists={loadMorePublicPlaylists}
          onAddPublicPlaylist={addPublicPlaylist}
          {remoteLibraries}
          {remoteLibraryDetail}
          {remoteLibrariesStatus}
          onOpenRemoteLibrary={openRemoteLibrary}
          onForgetRemoteLibrary={forgetRemoteLibrary}
          onPlayRemoteLibraryTrack={playRemoteLibraryTrack}
          {remoteItems}
          {remoteItemDetail}
          {remoteItemsStatus}
          onOpenRemoteItem={openRemoteItem}
          onForgetRemoteItem={forgetRemoteItem}
          onPlayRemoteItemTrack={playRemoteItemTrack}
        />
      {/if}
      {#if uploadQueue.length}
        <UploadPanel {uploadQueue} {uploading} {uploadProgress} onClose={() => uploadQueue = []} />
      {/if}
      <ItemSharePanel
        target={itemShareTarget}
        friends={itemShareFriends}
        shares={itemShares}
        busy={itemShareBusy}
        error={itemShareError}
        notice={itemShareNotice}
        onShare={shareRemoteItem}
        onRevoke={revokeItemShare}
        onClose={closeItemShare}
      />
      <RemoteProfilePanel
        target={remoteProfileTarget}
        data={remoteProfileData}
        status={remoteProfileError}
        onClose={closeRemoteProfile}
      />
      {#if activeView === "library"}
        <header class="topbar">
          <label class="search-box">
            <span aria-hidden="true">⌕</span>
            <input
              class="search"
              bind:this={searchInput}
              bind:value={searchQuery}
              oninput={scheduleRemoteSearch}
              placeholder="¿Qué quieres reproducir?"
            />
          </label>
          {#if searchQuery.trim()}
            <button class="search-clear" onclick={() => { searchQuery = ""; clearRemoteSearch(); }} aria-label="Limpiar búsqueda" title="Limpiar búsqueda">×</button>
          {/if}
        </header>
      {/if}

      {#if activeView === "library" && searchQuery.trim()}
        <SearchResults
          results={searchResults}
          trackGroups={federatedTrackGroups}
          {remoteSearchBusy}
          {remoteSearchInstances}
          {remoteSearchSkipped}
          remoteSearchStatus={remoteSearchStatus}
          {currentTrack}
          {isPlaying}
          onPlayTrack={playTrack}
          onPlayRemoteMatch={playRemoteSearchMatch}
          onPlayCollection={playCollection}
          onEnqueue={enqueueTrack}
          onOpenArtist={openArtist}
        />
      {:else if activeView === "library" && selectedPlaylist}
        <PlaylistView
          {selectedPlaylist}
          {currentTrack}
          {isPlaying}
          {favorites}
          onFavorite={toggleFavorite}
          onOpenArtist={openArtist}
          onUploadCover={uploadPlaylistCover}
          onShare={openSharePanel}
          onSetVisibility={setPlaylistVisibility}
          onSetDownloads={setPlaylistDownloads}
          onToggleLibrary={togglePlaylistLibrary}
          onPlayTrack={playTrack}
          onPlayCollection={playCollection}
          onEnqueue={enqueueTrack}
          onRemove={removeFromPlaylist}
          onDragStart={startTrackDrag}
          onDragEnd={endTrackDrag}
        />
      {:else if activeView === "library"}
        {#if discoveryRecent.length || discoveryForYou.length}
          <DiscoveryShelves
            recent={discoveryRecent}
            forYou={discoveryForYou}
            {currentTrack}
            {isPlaying}
            onPlayTrack={playTrack}
            onEnqueue={enqueueTrack}
            onShare={(track) => openItemShare({ kind: "track", track_id: track.id, name: track.title })}
          />
        {/if}
        {#if resumeState}
          <ContinueListening resume={resumeState} onResume={resumeListening} onDismiss={dismissResume} />
        {/if}
        <TrackGrid
          {visibleTracks}
          {currentTrack}
          {isPlaying}
          {favorites}
          {selectedTrackIds}
          {uploading}
          onUpload={upload}
          onPlayTrack={playTrack}
          onEnqueue={enqueueTrack}
          onOpenPlaylistPicker={openTrackPlaylistPicker}
          onFavorite={toggleFavorite}
          onEnrichGenre={enrichTrackGenre}
          {genreLookupBusyTrackId}
          {genreLookupStatus}
          onDelete={deleteTrack}
          onToggleSelection={toggleTrackSelection}
          onDragStart={startTrackDrag}
          onDragEnd={endTrackDrag}
          onOpenArtist={openArtist}
          onShare={(track) => openItemShare({ kind: "track", track_id: track.id, name: track.title })}
        />
      {:else if activeView === "stats"}
        <DashboardPage
          overview={statsOverview}
          widgets={dashboardWidgets}
          period={statsPeriod}
          loading={statsLoading || (!statsOverview && !statsError)}
          error={statsError}
          saving={dashboardSaving}
          onChangePeriod={loadStats}
          onSaveWidgets={saveDashboardWidgets}
          onResetWidgets={resetDashboard}
          onOpenArtist={openArtist}
        />
      {:else if activeView === "wrapped"}
        <WrappedPage
          {wrapped}
          years={wrappedYears}
          year={wrappedYear}
          loading={wrappedLoading || (!wrapped && !wrappedError)}
          error={wrappedError}
          onChangeYear={loadWrapped}
          onOpenArtist={openArtist}
        />
      {:else if activeView === "artist"}
        {#if selectedArtist}
          <ArtistPage
            artist={selectedArtist}
            {currentTrack}
            {isPlaying}
            {playCounts}
            initialAlbum={selectedArtistAlbum}
            onBack={() => navigateView("library")}
            onPlayTrack={playTrack}
            onPlayCollection={playCollection}
            onEnqueue={enqueueTrack}
            onShareTrack={(track) => openItemShare({ kind: "track", track_id: track.id, name: track.title })}
            onShareAlbum={(album) => openItemShare({ kind: "album", album: album.album, artist: album.artist, name: album.name })}
          />
        {:else if tracks.length}
          <section class="empty-state">
            <h2>Artista no encontrado</h2>
            <p>Ese artista ya no tiene canciones en esta biblioteca.</p>
            <button onclick={() => navigateView("library")}>Volver a la biblioteca</button>
          </section>
        {/if}
      {/if}
    </main>

    {#if currentTrack && playerVisible}
      <PlayerBar
        {currentTrack}
        {isPlaying}
        {shuffleMode}
        {loopMode}
        {showQueuePanel}
        {queueLength}
        {progress}
        {duration}
        {volume}
        onToggleShuffle={toggleShuffle}
        onPrevious={playPrevious}
        onTogglePlayback={togglePlayback}
        onNext={playNext}
        onToggleQueue={() => showQueuePanel = !showQueuePanel}
        onCycleLoop={cycleLoopMode}
        onSeek={seek}
        onVolume={changeVolume}
        onOpenNowPlaying={() => nowPlayingOpen = true}
      >
        <audio
          bind:this={audio}
          autoplay
          preload="metadata"
          src={streamUrl(currentTrack)}
          onplay={() => {
            isPlaying = true;
            // Playback recovered (including after a fresh grant): the retry guard
            // starts over, so the next legitimate expiry can retry too.
            remoteRetryCount = 0;
            remoteRetryWindowStart = 0;
            syncMediaSession();
            publishPresence();
          }}
          onpause={() => { isPlaying = false; syncMediaSession(); publishPresence(); }}
          ontimeupdate={(event) => {
            progress = event.currentTarget.currentTime;
            trackListening(event.currentTarget);
          }}
          onloadedmetadata={(event) => {
            const element = event.currentTarget;
            duration = element.duration;
            if (pendingRemoteSeek && pendingRemoteSeek.id === currentTrack?.id) {
              element.currentTime = pendingRemoteSeek.position;
              pendingRemoteSeek = null;
            }
            if (pendingLoad) {
              element.currentTime = Number(pendingLoad.position) || 0;
              if (!pendingLoad.playing) element.pause();
              pendingLoad = null;
            }
            syncMediaSession();
          }}
          onvolumechange={(event) => volume = event.currentTarget.volume}
          onended={handleTrackEnded}
          onerror={handleAudioError}
        ></audio>
      </PlayerBar>
    {/if}
    {#if nowPlayingOpen && currentTrack}
      <NowPlayingView
        {currentTrack}
        {isPlaying}
        {progress}
        {duration}
        {volume}
        {shuffleMode}
        {loopMode}
        favorite={favorites.some((item) => item.id === currentTrack.id)}
        canFavorite={!currentTrack.remote && !currentTrack.offline}
        {queueLength}
        onClose={() => nowPlayingOpen = false}
        onTogglePlayback={togglePlayback}
        onPrevious={playPrevious}
        onNext={playNext}
        onToggleShuffle={toggleShuffle}
        onCycleLoop={cycleLoopMode}
        onSeek={seek}
        onVolume={changeVolume}
        onToggleQueue={() => showQueuePanel = !showQueuePanel}
        onToggleFavorite={toggleCurrentFavorite}
        onOpenArtist={() => openArtist(artistName(currentTrack))}
        lyrics={lyricsText}
        {lyricsState}
      />
    {/if}
    {#if showQueuePanel}
      <QueuePanel
        {playbackQueue}
        {tracks}
        {currentTrack}
        {playerVisible}
        raised={nowPlayingOpen}
        onClose={() => showQueuePanel = false}
        onPlayTrack={playTrack}
        onRemove={removeQueuedTrack}
        onMove={moveQueuedTrack}
        onReorder={reorderQueuedTrack}
        onClear={clearPlaybackQueue}
        onEnqueue={enqueueTrack}
      />
    {/if}
    {#if confirmRequest}
      <ConfirmDialog
        message={confirmRequest.message}
        confirmLabel={confirmRequest.confirmLabel}
        danger={confirmRequest.danger}
        onResolve={resolveConfirm}
      />
    {/if}
  </div>
  {#if showDevicesPanel}
    <DevicesPanel
      {devices}
      connected={Boolean(devicesSocket)}
      {deviceId}
      {remoteTargetId}
      {playerVisible}
      onClose={() => showDevicesPanel = false}
      onToggleRemoteTarget={toggleRemoteTarget}
      onTakeOver={takeOverPlayback}
      onControl={controlDevice}
    />
  {/if}
  {#if selectedTrackIds.length}
    <SelectionBar
      count={selectedTrackIds.length}
      {playerVisible}
      onAddToPlaylist={() => showPlaylistPicker = true}
      onClear={() => selectedTrackIds = []}
    />
  {/if}

  {#if showPlaylistPicker}
    <PlaylistPicker
      {playlists}
      bind:newPlaylistName
      {playerVisible}
      onClose={() => showPlaylistPicker = false}
      onCreateWithSelection={createPlaylistWithSelection}
      onAddToPlaylist={addSelectedToPlaylist}
    />
  {/if}
  {#if sharePanelPlaylistId && selectedPlaylist}
    <SharePanel
      playlistTitle={selectedPlaylist.name}
      {playlistShares}
      {shareError}
      bind:shareUsername
      bind:shareRole
      onClose={closeSharePanel}
      onShare={sharePlaylist}
      onUpdateRole={updateShareRole}
      onUnshare={unsharePlaylist}
      friends={friends?.friends ?? []}
      onShareFriend={sharePlaylistWithFriend}
    />
  {/if}
  {#if showUploadPlaylistPicker}
    <UploadPlaylistPicker
      fileCount={pendingUploadFiles.length}
      {playlists}
      bind:uploadNewPlaylistName
      {uploadPlaylistIds}
      onClose={closeUploadPlaylistPicker}
      onToggle={toggleUploadPlaylist}
      onConfirm={confirmUploadPlaylist}
    />
  {/if}
{/if}
