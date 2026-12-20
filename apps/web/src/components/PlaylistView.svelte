<script>
  import { assetUrl, hideBrokenImage, text } from "../lib/format.js";
  import { filterPlaylistTracks, foldSearchText } from "../lib/playlistSearch.js";

  export let selectedPlaylist;
  export let currentTrack;
  export let isPlaying;
  export let favorites = [];
  export let onFavorite = async () => false;
  export let onOpenArtist;
  export let onUploadCover;
  export let onShare;
  export let onSetVisibility = async () => {};
  export let onSetDownloads = async () => {};
  export let onToggleLibrary;
  export let onPlayTrack;
  export let onPlayCollection;
  export let onEnqueue;
  export let onRemove;
  export let onDragStart;
  export let onDragEnd;

  let feedbackKey = "";
  let feedbackTimer;
  let searchQuery = "";
  let lastPlaylistId = null;

  // A new playlist starts with an empty search, so one filter never leaks into another list.
  $: if (selectedPlaylist?.id !== lastPlaylistId) {
    lastPlaylistId = selectedPlaylist?.id;
    searchQuery = "";
  }
  $: playlistTracks = selectedPlaylist.tracks || [];
  $: normalizedQuery = foldSearchText(searchQuery);
  $: filteredTracks = filterPlaylistTracks(playlistTracks, searchQuery);

  async function runAction(key, action) {
    const succeeded = await action();
    if (succeeded === false) return;
    feedbackKey = key;
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => feedbackKey = "", 800);
  }
</script>

<section class="playlist-hero">
  <div class="hero-cover">
    {#if selectedPlaylist.cover_url}
      <img src={assetUrl(selectedPlaylist.cover_url)} alt="" fetchpriority="low" loading="lazy" decoding="async" onerror={hideBrokenImage} />
    {:else if selectedPlaylist.automatic}
      ♥
    {:else}
      ♫
    {/if}
    {#if selectedPlaylist.role === "owner"}
      {#if !selectedPlaylist.automatic}
        <label title="Cambiar foto">✎<input type="file" accept="image/jpeg,image/png,image/webp" onchange={onUploadCover} /></label>
      {/if}
    {/if}
  </div>
  <div>
    <span>
      {#if selectedPlaylist.automatic}
        Playlist automática · se actualiza al marcar canciones
      {:else if selectedPlaylist.role === "owner"}
        Playlist · {selectedPlaylist.visibility === "public" ? "Pública" : "Privada"}
      {:else if selectedPlaylist.role === "editor"}
        Colaboras en esta playlist
      {:else}
        Compartida contigo
      {/if}
    </span>
    <h2>{selectedPlaylist.name}</h2>
    <p>{selectedPlaylist.automatic ? "Tus favoritas" : selectedPlaylist.shared ? `De ${selectedPlaylist.owner}` : "Auralith"} · {selectedPlaylist.tracks.length} canciones</p>
    <div class="hero-actions">
      {#if selectedPlaylist.automatic}
        <button class="share-playlist" onclick={() => onPlayCollection(selectedPlaylist.tracks)} disabled={!selectedPlaylist.tracks.length}>Reproducir</button>
      {:else if selectedPlaylist.role === "owner"}
        <button class="share-playlist" onclick={onShare}>Compartir</button>
        <button class="share-playlist" onclick={() => onSetVisibility(selectedPlaylist)}>
          {selectedPlaylist.visibility === "public" ? "Hacer privada" : "Hacer pública"}
        </button>
        {#if selectedPlaylist.visibility === "public"}
          <button
            class="share-playlist"
            class:active={selectedPlaylist.allow_downloads}
            aria-pressed={Boolean(selectedPlaylist.allow_downloads)}
            onclick={() => onSetDownloads(selectedPlaylist)}
          >{selectedPlaylist.allow_downloads ? "Desactivar descargas" : "Permitir descargas"}</button>
        {/if}
      {:else}
        <button class="share-playlist" onclick={() => onToggleLibrary(selectedPlaylist)}>
          {selectedPlaylist.saved ? "Quitar de mi biblioteca" : "Añadir a mi biblioteca"}
        </button>
      {/if}
    </div>
  </div>
</section>
{#if playlistTracks.length}
  <div class="playlist-search" role="search" aria-label="Buscar canciones en esta playlist">
    <span aria-hidden="true">⌕</span>
    <input
      type="search"
      bind:value={searchQuery}
      placeholder="Buscar por título, artista o álbum"
      aria-label="Buscar canciones en esta playlist"
      autocomplete="off"
    />
    {#if searchQuery}
      <button
        type="button"
        class="playlist-search-clear"
        onclick={() => (searchQuery = "")}
        aria-label="Limpiar búsqueda"
        title="Limpiar búsqueda"
      >×</button>
    {/if}
  </div>
  {#if normalizedQuery}
    <p class="playlist-search-status" role="status">
      {filteredTracks.length === 0
        ? `Sin resultados para «${searchQuery.trim()}»`
        : `${filteredTracks.length} de ${playlistTracks.length} canciones`}
    </p>
  {/if}
{/if}
<section class="track-list playlist-tracks">
  {#if normalizedQuery && !filteredTracks.length}
    <p class="playlist-search-empty">
      Sin resultados para «{searchQuery.trim()}». Prueba con otro título, artista o álbum.
    </p>
  {:else}
  {#each filteredTracks as track (track.id)}
    <article
      class:playing={currentTrack?.id === track.id}
      draggable="true"
      ondragstart={(event) => onDragStart(event, track.id)}
      ondragend={onDragEnd}
    >
      <span class="track-index">{playlistTracks.indexOf(track) + 1}</span>
      <button
        class="track-play"
        onclick={() => onPlayTrack(track)}
        aria-label={`${currentTrack?.id === track.id && isPlaying ? "Pausar" : "Reproducir"} ${text(track.title, "canción sin título")}`}
        title={currentTrack?.id === track.id && isPlaying ? "Pausar" : "Reproducir"}
      >{currentTrack?.id === track.id && isPlaying ? "Ⅱ" : "▶"}</button>
      <div>
        <strong>{text(track.title, "Canción sin título")}</strong>
        <button class="track-artist" onclick={() => onOpenArtist(track.artist)} title={`Ver ${text(track.artist, "Artista desconocido")}`}>{text(track.artist, "Artista desconocido")}</button>
      </div>
      <button class="row-action" class:action-success={feedbackKey === `next:${track.id}`} onclick={() => runAction(`next:${track.id}`, () => onEnqueue(track, true))} title={feedbackKey === `next:${track.id}` ? "Se reproducirá después" : "Reproducir después"} aria-label={feedbackKey === `next:${track.id}` ? "Se reproducirá después" : "Reproducir después"}>{feedbackKey === `next:${track.id}` ? "✓" : "⏭"}</button>
      <button class="row-action" class:action-success={feedbackKey === `queue:${track.id}`} onclick={() => runAction(`queue:${track.id}`, () => onEnqueue(track))} title={feedbackKey === `queue:${track.id}` ? "Añadida a la cola" : "Añadir a la cola"} aria-label={feedbackKey === `queue:${track.id}` ? "Añadida a la cola" : "Añadir a la cola"}>{feedbackKey === `queue:${track.id}` ? "✓" : "＋"}</button>
      <button
        class="row-action favorite-action"
        class:active={favorites.some((item) => item.id === track.id)}
        class:action-success={feedbackKey === `favorite:${track.id}`}
        onclick={() => runAction(`favorite:${track.id}`, () => onFavorite(track))}
        aria-pressed={favorites.some((item) => item.id === track.id)}
        aria-label={favorites.some((item) => item.id === track.id) ? "Quitar de canciones que me gustan" : "Añadir a canciones que me gustan"}
        title="Me gusta"
      >{feedbackKey === `favorite:${track.id}` ? "✓" : "♥"}</button>
      {#if selectedPlaylist.role !== "viewer"}
        <button class="row-action" onclick={() => onRemove(track)} title="Quitar" aria-label={`Quitar ${text(track.title, "canción")} de la playlist`}>×</button>
      {/if}
    </article>
  {/each}
  {/if}
</section>
