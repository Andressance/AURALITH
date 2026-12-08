<script>
  import { assetUrl, formatTime, hideBrokenImage, text, titleInitial } from "../lib/format.js";

  export let results = { artists: [], albums: [], tracks: [] };
  export let trackGroups = [];
  export let currentTrack;
  export let isPlaying;
  export let remoteSearchBusy = false;
  export let remoteSearchInstances = [];
  export let remoteSearchSkipped = 0;
  export let remoteSearchStatus = "";
  export let onPlayTrack;
  export let onPlayCollection;
  export let onPlayRemoteMatch;
  export let onEnqueue;
  export let onOpenArtist;

  let feedbackTrackId = null;
  let feedbackTimer;

  $: total = results.artists.length + results.albums.length + trackGroups.length;

  async function enqueue(track) {
    const succeeded = await onEnqueue(track);
    if (succeeded === false) return;
    feedbackTrackId = track.id;
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => feedbackTrackId = null, 800);
  }

  function playSource(source) {
    if (source.type === "local") onPlayTrack(source.track);
    else if (source.can_stream) onPlayRemoteMatch(source);
  }

  function groupIsPlaying(group) {
    return group.sources.some((source) =>
      source.type === "local"
        ? currentTrack?.id === source.track.id
        : currentTrack?.remote?.public_instance_id === source.instance_id &&
          currentTrack?.remote?.track_id === source.track.id
    ) && isPlaying;
  }
</script>

{#if remoteSearchBusy}
  <p class="search-status" role="status">Buscando en las playlists públicas de instancias emparejadas…</p>
{/if}
{#if remoteSearchStatus}
  <p class="search-status" role="status">{remoteSearchStatus}</p>
{/if}
{#if remoteSearchInstances.length}
  <p class="search-status">Los ms miden el tiempo de respuesta de búsqueda; no el ancho de banda del audio.</p>
  <div class="search-peer-status" aria-label="Estado de búsqueda federada">
    {#each remoteSearchInstances as instance (instance.instance_id)}
      <span class:unavailable={instance.status !== "ok"}>
        {instance.name}: {instance.status === "ok" ? `${instance.latency_ms} ms` : "no disponible"}
      </span>
    {/each}
    {#if remoteSearchSkipped}
      <span class="unavailable">{remoteSearchSkipped} instancias omitidas (búsqueda no compatible o límite)</span>
    {/if}
  </div>
{/if}

{#if !total && !remoteSearchBusy}
  <p class="search-empty">No hay artistas, álbumes ni canciones que coincidan con tu búsqueda.</p>
{/if}
{#if total}
  <div class="search-results">
    {#if results.artists.length}
      <section class="search-section">
        <h3>Artistas</h3>
        <div class="artist-chips">
          {#each results.artists as artist (artist.key)}
            <button class="artist-chip" onclick={() => onOpenArtist(artist.name)}>
              <span class="artist-chip-art">
                {#if artist.cover_url}
                  <img src={assetUrl(artist.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                {:else}
                  {titleInitial(artist.name)}
                {/if}
              </span>
              <span>
                <strong>{artist.name}</strong>
                <small>{artist.tracks.length} canciones · {artist.albums.length} álbumes</small>
              </span>
            </button>
          {/each}
        </div>
      </section>
    {/if}

    {#if results.albums.length}
      <section class="search-section">
        <h3>Álbumes</h3>
        <div class="album-grid">
          {#each results.albums as album (album.key)}
            <article class="album-card">
              <button
                class="album-card-cover"
                onclick={() => onOpenArtist(album.artist, album.key)}
                aria-label={`Abrir ${album.name} de ${album.artist}`}
              >
                {#if album.cover_url}
                  <img src={assetUrl(album.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                {:else}
                  ♫
                {/if}
              </button>
              <strong>{album.name}</strong>
              <small>{album.artist}{album.year ? ` · ${album.year}` : ""}</small>
              <button
                class="album-card-play"
                onclick={() => onPlayCollection(album.tracks)}
                aria-label={`Reproducir ${album.name}`}
                title={`Reproducir ${album.name}`}
              >▶</button>
            </article>
          {/each}
        </div>
      </section>
    {/if}

    {#if trackGroups.length}
      <section class="search-section">
        <h3>Canciones</h3>
        <div class="song-list">
          {#each trackGroups.slice(0, 100) as group, index (group.key)}
            {@const track = group.track}
            {@const primarySource = group.sources[0]}
            <article class:playing={groupIsPlaying(group)}>
              <span class="song-index">{groupIsPlaying(group) ? "Ⅱ" : index + 1}</span>
              <button
                class="song-cover"
                onclick={() => playSource(primarySource)}
                disabled={primarySource.type === "remote" && !primarySource.can_stream}
                aria-label={`Reproducir ${text(track.title, "Canción sin título")}`}
              >
                {#if track.cover_url}
                  <img src={assetUrl(track.cover_url)} alt="" loading="lazy" decoding="async" onerror={hideBrokenImage} />
                {:else}
                  <span>{titleInitial(track.title)}</span>
                {/if}
              </button>
              <button
                class="song-title"
                onclick={() => playSource(primarySource)}
                disabled={primarySource.type === "remote" && !primarySource.can_stream}
              >
                <strong>{text(track.title, "Canción sin título")}</strong>
                <small>{text(track.artist, "Artista desconocido")}{track.album ? ` · ${track.album}` : ""}</small>
              </button>
              <span class="song-duration">{formatTime(track.duration)}</span>
              {#if group.sources.length > 1}
                <details class="search-source-picker">
                  <summary>{group.sources.length} fuentes</summary>
                  <div>
                    {#each group.sources as source (source.source_id)}
                      <button
                        type="button"
                        onclick={() => playSource(source)}
                        disabled={source.type === "remote" && !source.can_stream}
                      >
                        <strong>{source.instance_name}</strong>
                        <small>{source.type === "local" ? "Local" : `${source.latency_ms} ms`}</small>
                      </button>
                    {/each}
                  </div>
                </details>
              {:else}
                <span class="search-source-latency">{primarySource.type === "local" ? "Local" : `${primarySource.latency_ms} ms`}</span>
              {/if}
              {#if group.localTrack}
                <button
                  class="song-action"
                  class:action-success={feedbackTrackId === group.localTrack.id}
                  onclick={() => enqueue(group.localTrack)}
                  aria-label={feedbackTrackId === group.localTrack.id ? `Añadida ${text(track.title, "canción")} a la cola` : `Añadir ${text(track.title, "canción")} a la cola`}
                  title={feedbackTrackId === group.localTrack.id ? "Añadida a la cola" : "Añadir a la cola"}
                >{feedbackTrackId === group.localTrack.id ? "✓" : "＋"}</button>
              {/if}
            </article>
          {/each}
        </div>
      </section>
    {/if}
  </div>
{/if}
