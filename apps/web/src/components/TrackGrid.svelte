<script>
  import { assetUrl, hideBrokenImage, text, titleInitial } from "../lib/format.js";

  export let visibleTracks;
  export let currentTrack;
  export let isPlaying;
  export let favorites = [];
  export let selectedTrackIds;
  export let uploading;
  export let onUpload;
  export let onPlayTrack;
  export let onEnqueue;
  export let onOpenArtist;
  export let onOpenPlaylistPicker;
  export let onFavorite;
  export let onEnrichGenre = () => {};
  export let genreLookupBusyTrackId = null;
  export let genreLookupStatus = "";
  export let onDelete;
  export let onShare = () => {};
  export let onToggleSelection;
  export let onDragStart;
  export let onDragEnd;

  let feedbackKey = "";
  let feedbackTimer;

  async function runAction(key, action) {
    const succeeded = await action();
    if (succeeded === false) return;
    feedbackKey = key;
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => feedbackKey = "", 800);
  }
</script>

<section class="library-header">
  <div><span>Tu música</span><h2>Made for you</h2></div>
  <label class="primary-upload" class:disabled={uploading}>Subir canciones<input type="file" multiple accept=".mp3,.flac,audio/mpeg,audio/flac" onchange={onUpload} disabled={uploading} /></label>
</section>
{#if genreLookupStatus}
  <p class="search-status" role="status">{genreLookupStatus}</p>
{/if}
<section class="track-grid">
  {#each visibleTracks as track}
    <article
      class:playing={currentTrack?.id === track.id}
      draggable="true"
      ondragstart={(event) => onDragStart(event, track.id)}
      ondragend={onDragEnd}
    >
      <label class="track-select">
        <input
          type="checkbox"
          checked={selectedTrackIds.includes(track.id)}
          onchange={() => onToggleSelection(track.id)}
          aria-label={`Seleccionar ${text(track.title, "Canción")}`}
        />
      </label>
      <button class="cover" onclick={() => onPlayTrack(track)} aria-label={`Reproducir ${text(track.title, "Canción sin título")}`}>
        {#if track.cover_url}
          <img src={assetUrl(track.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
        {:else}
          <span>{titleInitial(track.title)}</span>
        {/if}
        <b>{currentTrack?.id === track.id && isPlaying ? "Ⅱ" : "▶"}</b>
      </button>
      <strong>{text(track.title, "Canción sin título")}</strong>
      <button class="track-artist" onclick={() => onOpenArtist(track.artist)} title={`Ver ${text(track.artist, "Artista desconocido")}`}>{text(track.artist, "Artista desconocido")}</button>
      <div class="track-actions">
        <button class:action-success={feedbackKey === `next:${track.id}`} onclick={() => runAction(`next:${track.id}`, () => onEnqueue(track, true))} aria-label={feedbackKey === `next:${track.id}` ? "Se reproducirá después" : "Reproducir después"} title={feedbackKey === `next:${track.id}` ? "Se reproducirá después" : "Reproducir después"}>{feedbackKey === `next:${track.id}` ? "✓" : "⏭"}</button>
        <button class:action-success={feedbackKey === `queue:${track.id}`} onclick={() => runAction(`queue:${track.id}`, () => onEnqueue(track))} aria-label={feedbackKey === `queue:${track.id}` ? "Añadida a la cola" : "Añadir a la cola"} title={feedbackKey === `queue:${track.id}` ? "Añadida a la cola" : "Añadir a la cola"}>{feedbackKey === `queue:${track.id}` ? "✓" : "↗"}</button>
        <button onclick={() => onOpenPlaylistPicker(track.id)} aria-label="Añadir a playlist" title="Añadir a playlist">＋</button>
        <button onclick={() => onShare(track)} aria-label={`Compartir ${text(track.title, "canción")} con un amigo de otra instancia`} title="Compartir con un amigo de otra instancia">⤴</button>
        {#if !track.genre}
          <button
            disabled={genreLookupBusyTrackId === track.id}
            onclick={() => onEnrichGenre(track)}
            aria-label="Buscar género en MusicBrainz"
            title={genreLookupBusyTrackId === track.id ? "Buscando género..." : "Buscar género en MusicBrainz"}
          >{genreLookupBusyTrackId === track.id ? "…" : "G"}</button>
        {/if}
        <button
          class:active={favorites.some((item) => item.id === track.id)}
          class:action-success={feedbackKey === `favorite:${track.id}`}
          onclick={() => runAction(`favorite:${track.id}`, () => onFavorite(track))}
          aria-pressed={favorites.some((item) => item.id === track.id)}
          aria-label={favorites.some((item) => item.id === track.id) ? "Quitar de canciones que me gustan" : "Añadir a canciones que me gustan"}
          title={favorites.some((item) => item.id === track.id) ? "Quitar de canciones que me gustan" : "Añadir a canciones que me gustan"}
        >{feedbackKey === `favorite:${track.id}` ? "✓" : "♥"}</button>
        <button onclick={() => onDelete(track)} aria-label="Eliminar" title="Eliminar">×</button>
      </div>
    </article>
  {/each}
</section>
