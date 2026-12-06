<script>
  export let target = null;
  export let data = null;
  export let status = "";
  export let onClose;

  const REASONS = {
    private: "Esta persona mantiene su perfil privado.",
    unsupported: "Su instancia todavía no comparte perfiles.",
    unavailable: "Ese perfil ya no está disponible."
  };

  $: profile = data?.available ? data.profile : null;
  $: reason = data && !data.available ? REASONS[data.reason] || "No se pudo cargar el perfil." : "";
  // A fresh profile can carry a newer name than the cached friendship row.
  $: displayName = profile?.display_name || target?.user.display_name || "";
  $: username = profile?.username || target?.user.username || "";
</script>

{#if target}
  <div
    class="upload-playlist-picker remote-profile-panel"
    role="dialog"
    aria-modal="true"
    aria-label={`Perfil de ${displayName}`}
  >
    <div class="sheet-heading">
      <strong>Perfil de {displayName}</strong>
      <button onclick={onClose} aria-label="Cerrar">×</button>
    </div>
    <div class="remote-profile-identity">
      <span class="remote-profile-avatar">{displayName.slice(0, 1).toUpperCase()}</span>
      <div>
        <strong>{displayName}</strong>
        <span>@{username} · {target.user.instance_name}</span>
      </div>
    </div>
    {#if status}
      <p class="error" role="alert">{status}</p>
    {:else if !data}
      <p class="remote-status">Cargando perfil…</p>
    {:else if profile}
      <p class="share-hint">
        Solo se muestra lo que esta persona decide compartir. Su biblioteca y sus playlists siguen cerradas.
      </p>
      {#if profile.stats}
        <div class="remote-profile-stats">
          <div><strong>{profile.stats.tracks}</strong><span>pistas</span></div>
          <div><strong>{profile.stats.playlists}</strong><span>playlists</span></div>
          <div><strong>{profile.stats.shared_playlists}</strong><span>playlists contigo</span></div>
          <div><strong>{profile.stats.shared_items}</strong><span>envíos contigo</span></div>
        </div>
      {:else}
        <p class="remote-status">Esta persona no comparte sus estadísticas.</p>
      {/if}
    {:else}
      <p class="remote-status">{reason}</p>
    {/if}
  </div>
{/if}
