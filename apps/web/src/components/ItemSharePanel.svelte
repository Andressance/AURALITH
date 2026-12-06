<script>
  export let target = null;
  export let friends = [];
  export let shares = [];
  export let busy = false;
  export let error = "";
  export let notice = "";
  export let onShare;
  export let onRevoke;
  export let onClose;
</script>

{#if target}
  <div class="upload-playlist-picker share-panel" role="dialog" aria-modal="true" aria-label="Compartir con un amigo de otra instancia">
    <div class="sheet-heading">
      <strong>Compartir “{target.name}”</strong>
      <button onclick={onClose} aria-label="Cerrar">×</button>
    </div>
    <p class="share-hint">
      {target.kind === "album" ? "El álbum se envía" : "La canción se envía"} en solo lectura a un amigo de otra instancia. Podrá escucharlo desde el origen y dejará de verlo si retiras el acceso.
    </p>
    {#if friends.length}
      <div class="share-friends">
        {#each friends as friend (friend.instance_id + friend.key)}
          <button type="button" onclick={() => onShare(friend)} disabled={busy}>
            {friend.display_name} <small>@{friend.username} · {friend.instance_name}</small>
          </button>
        {/each}
      </div>
    {:else}
      <p class="remote-status">Aún no tienes amigos en otras instancias.</p>
    {/if}
    {#if shares.length}
      <div class="item-shares">
        <span class="share-section-label">Compartidas por ti</span>
        <ul>
          {#each shares as share (share.share_id)}
            <li>
              <span>
                <strong>{share.name}</strong>
                <small>
                  {share.kind === "album" ? `${share.track_count} pistas` : "canción"} ·
                  {share.user.display_name} · {share.user.instance_name}
                </small>
              </span>
              <button
                type="button"
                onclick={() => onRevoke(share)}
                disabled={busy}
                aria-label={`Dejar de compartir ${share.name} con ${share.user.display_name}`}
                title="Dejar de compartir"
              >×</button>
            </li>
          {/each}
        </ul>
      </div>
    {/if}
    {#if notice}<p class="remote-status" role="status">{notice}</p>{/if}
    {#if error}<p class="error">{error}</p>{/if}
  </div>
{/if}
