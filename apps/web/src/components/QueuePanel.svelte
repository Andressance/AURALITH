<script>
  export let playbackQueue;
  export let tracks = [];
  export let currentTrack;
  export let playerVisible;
  export let raised = false;
  export let onClose;
  export let onPlayTrack;
  export let onRemove;
  export let onMove;
  export let onReorder = () => {};
  export let onClear;
  export let onEnqueue;

  let queueSearch = "";
  let draggingId = null;

  function startDrag(event, trackId) {
    draggingId = trackId;
    event.dataTransfer?.setData?.("text/plain", String(trackId));
    if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
  }

  function dragOver(event) {
    if (draggingId != null) event.preventDefault();
  }

  function dropOn(trackId) {
    if (draggingId != null && draggingId !== trackId) onReorder(draggingId, trackId);
    draggingId = null;
  }

  $: currentIndex = playbackQueue.findIndex(
    (track) => track.id === currentTrack?.id
  );
  $: upcomingTracks = currentIndex >= 0
    ? playbackQueue.slice(currentIndex + 1)
    : playbackQueue;
  $: queuedIds = new Set(playbackQueue.map((track) => track.id));
  $: query = queueSearch.trim().toLocaleLowerCase();
  $: searchResults = query
    ? tracks
        .filter((track) =>
          !queuedIds.has(track.id) &&
          `${track.title || ""} ${track.artist || ""} ${track.album || ""}`
            .toLocaleLowerCase()
            .includes(query)
        )
        .slice(0, 8)
    : [];
</script>

<aside class="queue-panel" class:player-visible={playerVisible} class:raised aria-label="Cola de reproducción">
  <div class="queue-heading">
    <div>
      <strong>Cola de reproducción</strong>
      <span>{upcomingTracks.length} próximas</span>
    </div>
    <button class="queue-clear" onclick={onClear} disabled={!upcomingTracks.length}>Borrar cola</button>
    <button onclick={onClose} aria-label="Cerrar cola">×</button>
  </div>
  {#if currentTrack}
    <div class="queue-current">
      <small>Reproduciendo ahora</small>
      <strong>{currentTrack.title}</strong>
      <span>{currentTrack.artist || "Artista desconocido"}</span>
    </div>
  {/if}
  {#each upcomingTracks as track, index (track.id)}
    <article
      class="queue-item"
      class:dragging={draggingId === track.id}
      draggable="true"
      ondragstart={(event) => startDrag(event, track.id)}
      ondragover={dragOver}
      ondrop={(event) => { event.preventDefault(); dropOn(track.id); }}
      ondragend={() => (draggingId = null)}
    >
      <span class="queue-position">{index + 1}</span>
      <button class="queue-track" onclick={() => onPlayTrack(track)}>
        <strong>{track.title}</strong>
        <span>{track.artist || "Artista desconocido"}</span>
      </button>
      <div class="queue-item-actions">
        <button onclick={() => onMove(track.id, -1)} disabled={index === 0} aria-label={`Subir ${track.title}`} title="Subir">↑</button>
        <button onclick={() => onMove(track.id, 1)} disabled={index === upcomingTracks.length - 1} aria-label={`Bajar ${track.title}`} title="Bajar">↓</button>
        <button onclick={() => onRemove(track.id)} aria-label={`Quitar ${track.title} de la cola`} title="Quitar">×</button>
      </div>
    </article>
  {:else}
    <p class="queue-empty">No hay canciones próximas. Añade alguna desde tu biblioteca.</p>
  {/each}
  <section class="queue-add">
    <label for="queue-search">Añadir canciones</label>
    <input
      id="queue-search"
      bind:value={queueSearch}
      placeholder="Buscar por canción, artista o álbum"
      autocomplete="off"
    />
    {#if query}
      <div class="queue-search-results">
        {#each searchResults as track (track.id)}
          <article>
            <div>
              <strong>{track.title}</strong>
              <span>{track.artist || "Artista desconocido"}</span>
            </div>
            <button onclick={() => onEnqueue(track)} aria-label={`Añadir ${track.title} a la cola`}>＋</button>
          </article>
        {:else}
          <p>No hay coincidencias disponibles.</p>
        {/each}
      </div>
    {/if}
  </section>
</aside>
