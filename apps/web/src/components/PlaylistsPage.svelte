<script>
  import { assetUrl } from "../lib/format.js";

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
  export let onToggleLibrary;
  export let onPlayPlaylist;
  export let remotePlaylists = [];
  export let remotePlaylistDetail = null;
  export let remotePlaylistsStatus = "";
  export let onOpenRemotePlaylist = () => {};
  export let onRefreshRemotePlaylist = () => {};
  export let onForgetRemotePlaylist = () => {};
  export let onLoadRemoteShares = async () => ({ shares: [], remote_friends: [] });
  export let onShareRemote = async () => ({ shares: [] });
  export let onRevokeRemoteShare = async () => ({ shares: [] });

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
      shareError = cause.message;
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
      shareError = cause.message;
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
      shareError = cause.message;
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
  <div class="playlist-create-page">
    <input bind:value={playlistName} placeholder="Nombre de la playlist" maxlength="200" />
    <button onclick={onCreatePlaylist}>Crear</button>
  </div>
  <form class="csv-import-form" onsubmit={onImportCsv}>
    <div>
      <strong>Importar desde CSV</strong>
      <span>Se añadirán automáticamente solo coincidencias exactas.</span>
    </div>
    <input bind:value={csvPlaylistName} maxlength="200" placeholder="Nombre de la playlist (opcional)" />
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
    {#each playlists as playlist}
      <article class="playlist-card">
        <button class="playlist-card-open" onclick={() => { onNavigate("library"); onSelectPlaylist(playlist); }}>
        {#if playlist.cover_url}
          <img src={assetUrl(playlist.cover_url)} alt="" />
        {:else}
          <span>♫</span>
        {/if}
        <strong>{playlist.name}</strong>
        <small>{playlist.shared ? `De ${playlist.owner}${playlist.role === "editor" ? " · colaboras" : ""}` : "Playlist"}</small>
        </button>
        {#if playlist.shared}
          <button class="playlist-library" class:saved={playlist.saved} onclick={() => onToggleLibrary(playlist)}>
            {playlist.saved ? "✓ En tu biblioteca" : "＋ Añadir a mi biblioteca"}
          </button>
        {:else}
          <button class="playlist-library" onclick={() => openSharePanel(playlist)}>Compartir</button>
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
  {#if remotePlaylists.length}
    <div class="page-heading remote-heading">
      <div>
        <span>De otras instancias</span>
        <h2>Compartidas contigo</h2>
      </div>
      <span class="remote-readonly">Solo lectura</span>
    </div>
    {#if remotePlaylistsStatus}<p class="remote-status">{remotePlaylistsStatus}</p>{/if}
    <div class="playlist-grid">
      {#each remotePlaylists as playlist (playlist.id)}
        <article class="playlist-card remote-card">
          <button class="playlist-card-open" onclick={() => onOpenRemotePlaylist(playlist)}>
            <span>♫</span>
            <strong>{playlist.name}</strong>
            <small>
              De {playlist.owner.display_name} · {playlist.instance.name} ·
              {playlist.track_count} pistas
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
      {#if shareError}<p class="remote-status">{shareError}</p>{/if}
      {#if remoteShares.length}
        <ul class="share-list">
          {#each remoteShares as share (share.share_id)}
            <li>
              <span>
                <strong>{share.user.display_name}</strong>
                <small> · {share.user.username}@{share.user.instance_name}</small>
              </span>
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
            {remotePlaylistDetail.instance.name} · solo lectura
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
            <li>
              <strong>{track.title}</strong>
              <span>{track.artist || "Artista desconocido"}{track.album ? ` · ${track.album}` : ""}</span>
            </li>
          {/each}
        </ol>
      {:else}
        <p class="remote-status">Esta playlist no tiene pistas.</p>
      {/if}
    </section>
  {/if}
</section>
