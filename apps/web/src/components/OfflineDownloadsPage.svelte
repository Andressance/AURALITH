<script>
  export let downloads = [];
  export let status = "";
  export let usedBytes = 0;
  export let quotaBytes = 0;
  export let maxFileBytes = 0;
  export let onPlay = () => {};
  export let onDelete = () => {};

  function formatBytes(value) {
    const bytes = Math.max(0, Number(value) || 0);
    if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
</script>

<section class="offline-page">
  <header class="page-heading">
    <div>
      <span>Tu biblioteca</span>
      <h2>Descargas offline</h2>
    </div>
  </header>
  <section class="offline-usage" aria-label="Uso del almacenamiento offline">
    <div>
      <span>{formatBytes(usedBytes)} de {formatBytes(quotaBytes)}</span>
      <span>Límite por pista: {formatBytes(maxFileBytes)}</span>
    </div>
    <progress max={Math.max(1, quotaBytes)} value={Math.min(usedBytes, quotaBytes)}></progress>
  </section>
  {#if status}<p class="remote-status" aria-live="polite">{status}</p>{/if}
  {#if downloads.length}
    <ol class="offline-list">
      {#each downloads as download (download.download_id)}
        <li>
          <button class="offline-play" onclick={() => onPlay(download)} aria-label={`Reproducir ${download.title}`}>▶</button>
          <div class="offline-track-info">
            <strong>{download.title}</strong>
            <span>
              {download.artist || "Artista desconocido"} · {download.instance_id}
              · {formatBytes(download.size_bytes)}
            </span>
          </div>
          <button class="offline-delete" onclick={() => onDelete(download)} aria-label={`Borrar descarga de ${download.title}`}>×</button>
        </li>
      {/each}
    </ol>
  {:else}
    <p class="remote-status">Todavía no tienes pistas descargadas.</p>
  {/if}
</section>
