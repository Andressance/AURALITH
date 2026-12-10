<script>
  import { apiErrorMessage, assetUrl, formatTime } from "../lib/format.js";

  export let playlists;
  export let playlistName;
  export let csvPlaylistName;
  export let csvImporting;
  export let csvImportReport;
  export let onCreatePlaylist;
  export let onImportCsv;
  export let onCloseReport;
  export let onConfirmCandidate;
  export let onNavigate;
  export let onSelectPlaylist;
  export let favoriteCount = 0;
  export let onOpenFavorites;
  export let onPlayFavorites;
  export let onToggleLibrary;
  export let onPlayPlaylist;
  export let onSetVisibility = async () => {};
  export let offlineStatus = "";
  export let remotePlaylists = [];
  export let remotePlaylistDetail = null;
  export let remotePlaylistsStatus = "";
  export let onOpenRemotePlaylist = () => {};
  export let onPlayRemoteTrack = () => {};
  export let onDownloadRemoteTrack = () => {};
  export let onRefreshRemotePlaylist = () => {};
  export let onForgetRemotePlaylist = () => {};
  export let onLoadRemoteShares = async () => ({ shares: [], remote_friends: [] });
  export let remoteLibraries = [];
  export let remoteLibraryDetail = null;
  export let remoteLibrariesStatus = "";
  export let onOpenRemoteLibrary = () => {};
  export let onForgetRemoteLibrary = () => {};
  export let onPlayRemoteLibraryTrack = () => {};
  export let remoteItems = [];
  export let remoteItemDetail = null;
  export let remoteItemsStatus = "";
  export let onOpenRemoteItem = () => {};
  export let onForgetRemoteItem = () => {};
  export let onPlayRemoteItemTrack = () => {};
  export let onShareRemote = async () => ({ shares: [] });
  export let onRevokeRemoteShare = async () => ({ shares: [] });
  export let onToggleRemoteDownload = async () => ({ shares: [] });
  export let publicPlaylistInstances = [];
  export let publicPlaylistInstanceId = "";
  export let publicPlaylists = [];
  export let publicPlaylistsTotal = 0;
  export let publicPlaylistsStatus = "";
  export let publicPlaylistsBusy = false;
  export let onLoadPublicPlaylists = async () => {};
  export let onLoadMorePublicPlaylists = async () => {};
  export let onAddPublicPlaylist = async () => {};

  let sharePanel = null;
  let remoteFriends = [];
  let remoteShares = [];
  let shareHandle = "";
  let shareBusy = false;
  let shareError = "";

  async function openSharePanel(playlist) {
    sharePanel = playlist;
    shareHandle = "";
    shareError = "";
    remoteFriends = [];
    remoteShares = [];
    try {
      const data = await onLoadRemoteShares(playlist);
      remoteFriends = data.remote_friends || [];
      remoteShares = data.shares || [];
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function submitShare() {
    if (!shareHandle) return;
    shareBusy = true;
    shareError = "";
    try {
      const data = await onShareRemote(sharePanel, shareHandle);
      remoteShares = data.shares || [];
      remoteFriends = data.remote_friends || remoteFriends;
      shareHandle = "";
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    } finally {
      shareBusy = false;
    }
  }

  async function revokeShare(share) {
    shareError = "";
    try {
      const data = await onRevokeRemoteShare(sharePanel, share.share_id);
      remoteShares = data.shares || [];
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  async function toggleShareDownloads(share) {
    shareError = "";
    try {
      const data = await onToggleRemoteDownload(
        sharePanel,
        share.share_id,
        !share.allow_downloads
      );
      remoteShares = data.shares || [];
    } catch (cause) {
      shareError = apiErrorMessage(cause);
    }
  }

  function handleFor(friend) {
    if (!friend.instance_url) return "";
    try {
      return `${friend.username}@${new URL(friend.instance_url).host}`;
    } catch {
      return "";
    }
  }
</script>

<section class="playlist-page">
  <div class="page-heading">
    <div>
      <span>Tu biblioteca</span>
      <h2>Playlists</h2>
    </div>
    <button class="primary-upload" onclick={() => playlistName = ""}>Nueva playlist</button>
  </div>
  {#if offlineStatus}<p class="remote-status" aria-live="polite">{offlineStatus}</p>{/if}
  <div class="playlist-create-page">
    <input bind:value={playlistName} placeholder="Nombre de la playlist" aria-label="Nombre de la nueva playlist" maxlength="200" />
    <button onclick={onCreatePlaylist}>Crear</button>
  </div>
  <form class="csv-import-form" onsubmit={onImportCsv}>
    <div>
      <strong>Importar desde CSV</strong>
      <span>Se añadirán automáticamente solo coincidencias exactas.</span>
    </div>
    <input bind:value={csvPlaylistName} maxlength="200" placeholder="Nombre de la playlist (opcional)" aria-label="Nombre de la playlist para el CSV (opcional)" />
    <input type="file" accept=".csv,text/csv" required />
    <button type="submit" disabled={csvImporting}>
      {csvImporting ? "Importando…" : "Importar CSV"}
    </button>
  </form>
  {#if csvImportReport}
    <section class="csv-import-report" aria-live="polite">
      <div>
        <strong>{csvImportReport.playlist_name}</strong>
        <span>{csvImportReport.added} coincidencias exactas añadidas</span>
      </div>
      <button onclick={onCloseReport} aria-label="Cerrar informe">×</button>
      {#each csvImportReport.results as result}
        <article>
          <div>
            <strong>{result.title}</strong>
            <span>{result.artist || "Artista desconocido"} · {result.status.replaceAll("_", " ")}</span>
            {#if result.candidate}
              <small>Sugerencia: {result.candidate.title} — {result.candidate.artist || "Artista desconocido"}</small>
            {/if}
          </div>
          {#if result.candidate && !result.confirmed && result.status !== "EXACT"}
            <button onclick={() => onConfirmCandidate(result)}>Añadir</button>
          {:else if result.confirmed}
            <span class="csv-import-confirmed">Añadida</span>
          {/if}
        </article>
      {/each}
    </section>
  {/if}
  <div class="playlist-grid">
    <article class="playlist-card">
      <button class="playlist-card-open" onclick={onOpenFavorites}>
        <span class="favorite-cover">♥</span>
        <strong>Canciones que me gustan</strong>
        <small>{favoriteCount} canciones · automática</small>
      </button>
      <button
        class="playlist-card-play"
        onclick={onPlayFavorites}
        aria-label="Reproducir Canciones que me gustan"
        title="Reproducir Canciones que me gustan"
      >▶</button>
    </article>
    {#each playlists as playlist}
      <article class="playlist-card">
        <button class="playlist-card-open" onclick={() => { onNavigate("library"); onSelectPlaylist(playlist); }}>
        {#if playlist.cover_url}
          <img src={assetUrl(playlist.cover_url)} alt="" />
        {:else}
          <span>♫</span>
        {/if}
        <strong>{playlist.name}</strong>
        <small>
          {playlist.shared ? `De ${playlist.owner}${playlist.role === "editor" ? " · colaboras" : ""}` : "Playlist"}
          · {playlist.visibility === "public" ? "Pública" : "Privada"}
        </small>
        </button>
        {#if playlist.shared}
          <button class="playlist-library" class:saved={playlist.saved} onclick={() => onToggleLibrary(playlist)}>
            {playlist.saved ? "✓ En tu biblioteca" : "＋ Añadir a mi biblioteca"}
          </button>
        {:else}
          <button class="playlist-library" onclick={() => openSharePanel(playlist)}>Compartir</button>
        <button class="playlist-library" onclick={() => onSetVisibility(playlist)}>
          Hacer {playlist.visibility === "public" ? "privada" : "pública"}
        </button>
        {/if}
        <button
          class="playlist-card-play"
          onclick={() => onPlayPlaylist(playlist)}
          aria-label={`Reproducir playlist ${playlist.name}`}
          title={`Reproducir ${playlist.name}`}
        >▶</button>
      </article>
    {/each}
  </div>
  {#if publicPlaylistInstances.length}
    <section class="public-playlist-discovery">
      <div class="page-heading remote-heading">
        <div>
          <span>Descubre música</span>
          <h2>Playlists públicas</h2>
        </div>
        <div class="public-playlist-controls">
          <select
            bind:value={publicPlaylistInstanceId}
            onchange={(event) => onLoadPublicPlaylists(event.currentTarget.value)}
            aria-label="Instancia para explorar"
          >
            {#each publicPlaylistInstances as instance (instance.instance_id)}
              <option value={instance.instance_id}>{instance.name}</option>
            {/each}
          </select>
          <button onclick={() => onLoadPublicPlaylists(publicPlaylistInstanceId)} disabled={publicPlaylistsBusy}>
            {publicPlaylistsBusy ? "Buscando…" : "Actualizar"}
          </button>
        </div>
      </div>
      {#if publicPlaylistsStatus}<p class="error">{publicPlaylistsStatus}</p>{/if}
      {#if publicPlaylists.length}
        <div class="playlist-grid">
          {#each publicPlaylists as playlist (playlist.playlist_id)}
            <article class="playlist-card remote-card">
              <div class="playlist-card-open">
                <span>♫</span>
                <strong>{playlist.name}</strong>
                <small>
                  De {playlist.owner.display_name || playlist.owner.username} ·
                  {playlist.track_count} pistas · Pública
                </small>
              </div>
              <button
                class="playlist-library"
                onclick={() => onAddPublicPlaylist(publicPlaylistInstanceId, playlist)}
                disabled={playlist.subscribed || publicPlaylistsBusy}
              >
                {playlist.subscribed ? "✓ Añadida a tu biblioteca" : "＋ Añadir a mi biblioteca"}
              </button>
            </article>
          {/each}
        </div>
      {:else if !publicPlaylistsBusy && !publicPlaylistsStatus}
        <p class="remote-status">No hay playlists públicas en esta instancia.</p>
      {/if}
      {#if publicPlaylists.length < publicPlaylistsTotal}
        <button
          class="playlist-library"
          onclick={onLoadMorePublicPlaylists}
          disabled={publicPlaylistsBusy}
        >
          {publicPlaylistsBusy ? "Cargando…" : "Cargar más playlists"}
        </button>
      {/if}
    </section>
  {/if}
  {#if remotePlaylistsStatus}<p class="error">{remotePlaylistsStatus}</p>{/if}
  {#if remotePlaylists.length}
    <div class="page-heading remote-heading">
      <div>
        <span>De otras instancias</span>
        <h2>Compartidas contigo</h2>
      </div>
      <span class="remote-readonly">Solo lectura</span>
    </div>
    <div class="playlist-grid">
      {#each remotePlaylists as playlist (playlist.id)}
        <article class="playlist-card remote-card">
          <button class="playlist-card-open" onclick={() => onOpenRemotePlaylist(playlist)}>
            <span>♫</span>
            <strong>{playlist.name}</strong>
            <small>
              De {playlist.owner.display_name} · {playlist.instance.name} ·
              {playlist.track_count} pistas
              · {playlist.visibility === "public" ? "Pública" : "Privada"}
            </small>
          </button>
          <button class="playlist-library" onclick={() => onRefreshRemotePlaylist(playlist)}>
            ↻ Actualizar
          </button>
          <button
            class="playlist-card-play"
            onclick={() => onOpenRemotePlaylist(playlist)}
            aria-label={`Abrir playlist remota ${playlist.name}`}
            title="Ver pistas"
          >▶</button>
        </article>
      {/each}
    </div>
  {/if}
  {#if remoteLibrariesStatus}<p class="error">{remoteLibrariesStatus}</p>{/if}
  {#if remoteLibraries.length}
    <div class="page-heading remote-heading">
      <div>
        <span>De otras instancias</span>
        <h2>Bibliotecas de amigos</h2>
      </div>
      <span class="remote-readonly">Solo lectura</span>
    </div>
    <div class="playlist-grid">
      {#each remoteLibraries as library (library.id)}
        <article class="playlist-card remote-card">
          <button class="playlist-card-open" onclick={() => onOpenRemoteLibrary(library)}>
            <span>▤</span>
            <strong>{library.owner.display_name}</strong>
            <small>
              {library.instance.name} · {library.track_count} pistas ·
              {library.album_count} álbumes
            </small>
          </button>
        </article>
      {/each}
    </div>
  {/if}
  {#if remoteItemsStatus}<p class="error">{remoteItemsStatus}</p>{/if}
  {#if remoteItems.length}
    <div class="page-heading remote-heading">
      <div>
        <span>De otras instancias</span>
        <h2>Canciones y álbumes de amigos</h2>
      </div>
      <span class="remote-readonly">Solo lectura</span>
    </div>
    <div class="playlist-grid">
      {#each remoteItems as item (item.id)}
        <article class="playlist-card remote-card">
          <button class="playlist-card-open" onclick={() => onOpenRemoteItem(item)}>
            <span>{item.kind === "album" ? "▤" : "♪"}</span>
            <strong>{item.name}</strong>
            <small>
              De {item.owner.display_name} · {item.instance.name} ·
              {item.kind === "album" ? `${item.track_count} pistas` : "canción"}
            </small>
          </button>
          <button
            class="playlist-card-play"
            onclick={() => onOpenRemoteItem(item)}
            aria-label={`Abrir ${item.name}`}
            title="Ver pistas"
          >▶</button>
        </article>
      {/each}
    </div>
  {/if}
  {#if sharePanel}
    <section class="remote-detail" aria-live="polite">
      <header>
        <div>
          <strong>Compartir “{sharePanel.name}”</strong>
          <span>Solo lectura, con un amigo de otra instancia.</span>
        </div>
        <div class="remote-detail-actions">
          <button onclick={() => (sharePanel = null)} aria-label="Cerrar">×</button>
        </div>
      </header>
      {#if remoteFriends.length}
        <div class="share-form">
          <select bind:value={shareHandle}>
            <option value="">Elige un amigo remoto</option>
            {#each remoteFriends as friend}
              <option value={handleFor(friend)}>{friend.display_name} · {friend.instance_name}</option>
            {/each}
          </select>
          <button onclick={submitShare} disabled={shareBusy || !shareHandle}>
            {shareBusy ? "Compartiendo…" : "Compartir"}
          </button>
        </div>
      {:else}
        <p class="remote-status">Aún no tienes amigos en otras instancias.</p>
      {/if}
      {#if shareError}<p class="error">{shareError}</p>{/if}
      {#if remoteShares.length}
        <ul class="share-list">
          {#each remoteShares as share (share.share_id)}
            <li>
              <span>
                <strong>{share.user.display_name}</strong>
                <small> · {share.user.username}@{share.user.instance_name}</small>
              </span>
              <button
                class:permission-enabled={share.allow_downloads}
                aria-pressed={Boolean(share.allow_downloads)}
                onclick={() => toggleShareDownloads(share)}
              >{share.allow_downloads ? "Descargas permitidas" : "Permitir descargas"}</button>
              <button onclick={() => revokeShare(share)}>Dejar de compartir</button>
            </li>
          {/each}
        </ul>
      {/if}
    </section>
  {/if}
  {#if remotePlaylistDetail}
    <section class="remote-detail" aria-live="polite">
      <header>
        <div>
          <strong>{remotePlaylistDetail.name}</strong>
          <span>
            De {remotePlaylistDetail.owner.display_name} ·
            {remotePlaylistDetail.instance.name} · solo lectura{remotePlaylistDetail.can_stream ? " · audio desde la otra instancia" : ""}
          </span>
        </div>
        <div class="remote-detail-actions">
          <button onclick={() => onRefreshRemotePlaylist(remotePlaylistDetail)}>↻ Actualizar</button>
          <button onclick={() => onForgetRemotePlaylist(remotePlaylistDetail)}>Quitar</button>
          <button onclick={() => (remotePlaylistDetail = null)} aria-label="Cerrar">×</button>
        </div>
      </header>
      {#if remotePlaylistDetail.tracks.length}
        <ol>
          {#each remotePlaylistDetail.tracks as track}
            <li class="remote-track" class:downloadable={remotePlaylistDetail.can_download}>
              <button
                class="remote-track-play"
                onclick={() => onPlayRemoteTrack(remotePlaylistDetail, track)}
                disabled={!remotePlaylistDetail.can_stream}
                aria-label={remotePlaylistDetail.can_stream ? `Reproducir ${track.title}` : "El origen no anuncia audio remoto"}
                title={remotePlaylistDetail.can_stream ? `Reproducir ${track.title}` : "El origen no anuncia audio remoto"}
              >▶</button>
              {#if remotePlaylistDetail.can_download}
                <button
                  class="remote-track-download"
                  onclick={() => onDownloadRemoteTrack(remotePlaylistDetail, track)}
                  aria-label={`Descargar ${track.title} para escuchar offline`}
                  title="Descargar para escuchar offline"
                >⇩</button>
              {/if}
              <div>
                <strong>{track.title}</strong>
                <span>{track.artist || "Artista desconocido"}{track.album ? ` · ${track.album}` : ""}</span>
              </div>
            </li>
          {/each}
        </ol>
      {:else}
        <p class="remote-status">Esta playlist no tiene pistas.</p>
      {/if}
    </section>
  {/if}
  {#if remoteLibraryDetail}
    <section class="remote-detail" aria-live="polite">
      <header>
        <div>
          <strong>Biblioteca de {remoteLibraryDetail.owner.display_name}</strong>
          <span>
            {remoteLibraryDetail.instance.name} · solo lectura ·
            {remoteLibraryDetail.artist_count} artistas ·
            {remoteLibraryDetail.album_count} álbumes{remoteLibraryDetail.can_stream ? " · audio desde la otra instancia" : ""}
          </span>
        </div>
        <div class="remote-detail-actions">
          <button onclick={() => onOpenRemoteLibrary(remoteLibraryDetail)}>↻ Actualizar</button>
          <button onclick={() => onForgetRemoteLibrary(remoteLibraryDetail)}>Quitar</button>
          <button onclick={() => (remoteLibraryDetail = null)} aria-label="Cerrar">×</button>
        </div>
      </header>
      {#if remoteLibraryDetail.tracks.length}
        <ol>
          {#each remoteLibraryDetail.tracks as track (track.id)}
            <li class="remote-track">
              <button
                class="remote-track-play"
                onclick={() => onPlayRemoteLibraryTrack(remoteLibraryDetail, track)}
                disabled={!remoteLibraryDetail.can_stream}
                aria-label={remoteLibraryDetail.can_stream ? `Reproducir ${track.title}` : "El dueño no comparte el audio de esta biblioteca"}
                title={remoteLibraryDetail.can_stream ? `Reproducir ${track.title}` : "El dueño no comparte el audio de esta biblioteca"}
              >▶</button>
              <div>
                <strong>{track.title}</strong>
                <span>
                  {track.artist || "Artista desconocido"}{track.album ? ` · ${track.album}` : ""}{track.year ? ` · ${track.year}` : ""}
                </span>
              </div>
            </li>
          {/each}
        </ol>
        {#if remoteLibraryDetail.truncated}
          <p class="remote-status">Se muestran las primeras {remoteLibraryDetail.tracks.length} pistas.</p>
        {/if}
      {:else}
        <p class="remote-status">Esta biblioteca está vacía.</p>
      {/if}
    </section>
  {/if}
  {#if remoteItemDetail}
    <section class="remote-detail" aria-live="polite">
      <header>
        <div>
          <strong>{remoteItemDetail.name}</strong>
          <span>
            {remoteItemDetail.kind === "album" ? "Álbum" : "Canción"} de {remoteItemDetail.owner.display_name} ·
            {remoteItemDetail.instance.name} · solo lectura{remoteItemDetail.can_stream ? " · audio desde la otra instancia" : ""}
          </span>
        </div>
        <div class="remote-detail-actions">
          <button onclick={() => onOpenRemoteItem(remoteItemDetail)}>↻ Actualizar</button>
          <button onclick={() => onForgetRemoteItem(remoteItemDetail)}>Quitar</button>
          <button onclick={() => (remoteItemDetail = null)} aria-label="Cerrar">×</button>
        </div>
      </header>
      {#if remoteItemDetail.tracks.length}
        <ol>
          {#each remoteItemDetail.tracks as track (track.id)}
            <li class="remote-track">
              <button
                class="remote-track-play"
                onclick={() => onPlayRemoteItemTrack(remoteItemDetail, track)}
                disabled={!remoteItemDetail.can_stream}
                aria-label={remoteItemDetail.can_stream ? `Reproducir ${track.title}` : "El origen no anuncia audio remoto"}
                title={remoteItemDetail.can_stream ? `Reproducir ${track.title}` : "El origen no anuncia audio remoto"}
              >▶</button>
              <div>
                <strong>{track.title}</strong>
                <span>
                  {track.artist || "Artista desconocido"}{track.album ? ` · ${track.album}` : ""}{track.duration ? ` · ${formatTime(track.duration)}` : ""}
                </span>
              </div>
            </li>
          {/each}
        </ol>
      {:else}
        <p class="remote-status">Este elemento no tiene pistas disponibles.</p>
      {/if}
    </section>
  {/if}
</section>
