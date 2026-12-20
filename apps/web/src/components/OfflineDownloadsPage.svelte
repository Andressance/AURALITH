<script>
  export let downloads = [];
  export let status = "";
  export let usedBytes = 0;
  export let quotaBytes = 0;
  export let maxFileBytes = 0;
  export let offlineMode = false;
  export let onPlay = () => {};
  export let onDelete = () => {};
  export let onSaveLocal = () => {};
  export let onClearLocal = () => {};

  let confirmClear = false;

  function formatBytes(value) {
    const bytes = Math.max(0, Number(value) || 0);
    if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  async function clearLocal() {
    await onClearLocal();
    confirmClear = false;
  }
</script>

<section class="offline-page">
  <header class="page-heading">
    <div>
      <span>Tu biblioteca</span>
      <h2>Descargas offline</h2>
    </div>
  </header>
  {#if offlineMode}
    <p class="offline-banner" role="status">
      Sin conexión. Solo puedes reproducir las copias guardadas en este dispositivo.
    </p>
  {/if}
  <section class="offline-usage" aria-label="Uso del almacenamiento offline">
    <div>
      <span>En este dispositivo: {formatBytes(usedBytes)} de {formatBytes(quotaBytes)}</span>
      <span>Límite por pista: {formatBytes(maxFileBytes)}</span>
    </div>
    <progress max={Math.max(1, quotaBytes)} value={Math.min(usedBytes, quotaBytes)}></progress>
    {#if usedBytes > 0}
      {#if confirmClear}
        <div class="offline-clear-confirm" role="group" aria-label="Confirmar liberar espacio">
          <span>¿Borrar las copias locales? Las copias del servidor se mantienen.</span>
          <div>
            <button class="offline-clear-danger" onclick={clearLocal}>Sí, liberar</button>
            <button onclick={() => { confirmClear = false; }}>Cancelar</button>
          </div>
        </div>
      {:else}
        <button class="offline-clear" onclick={() => { confirmClear = true; }}>Liberar espacio</button>
      {/if}
    {/if}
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
            {#if download.local_copy}
              <span class="offline-local-badge">Guardado en este dispositivo</span>
            {:else}
              <span class="offline-server-only">Solo en el servidor</span>
            {/if}
          </div>
          <div class="offline-actions">
            {#if !download.local_copy && !offlineMode}
              <button
                class="offline-save"
                onclick={() => onSaveLocal(download)}
                aria-label={`Guardar ${download.title} en este dispositivo`}
              >Guardar aquí</button>
            {/if}
            <button class="offline-delete" onclick={() => onDelete(download)} aria-label={`Borrar descarga de ${download.title}`}>×</button>
          </div>
        </li>
      {/each}
    </ol>
  {:else}
    <p class="remote-status">Todavía no tienes pistas descargadas.</p>
  {/if}
</section>
