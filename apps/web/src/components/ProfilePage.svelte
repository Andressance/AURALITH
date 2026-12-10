<script>
  import { assetUrl } from "../lib/format.js";
  import OwnerPanel from "./OwnerPanel.svelte";

  export let profile;
  export let profileName;
  export let profileUsername;
  export let invitationName;
  export let invitationCode;
  export let ownerUsers;
  export let ownerInvitations;
  export let onNavigate;
  export let onSave;
  export let onUploadAvatar;
  export let historyStatus;
  export let historyBusy;
  export let storageSettings = null;
  export let storageBusy = false;
  export let storageStatus = "";
  export let onDownloadBackup;
  export let onRestoreBackup;
  export let onExportHistory;
  export let onDeleteHistory;
  export let onChangeStorageMode = () => {};
  export let genreLookupEnabled = false;
  export let onChangeGenreLookup = () => {};
  export let federationSettings = null;
  export let federationBusy = false;
  export let federationStatus = "";
  export let federationSecret = "";
  export let federationUrl = "";
  export let onChangeFederationMode = () => {};
  export let onChangeFederationOutboxPage = () => {};
  export let onRetryFederationDelivery = () => {};
  export let onAddFederationInstance = () => {};
  export let onBlockFederationInstance = () => {};
  export let onUnblockFederationInstance = () => {};
  export let onRemoveFederationInstance = () => {};
  export let onAcceptFederationRequest = () => {};
  export let onRejectFederationRequest = () => {};
  export let friends = null;
  export let friendsBusy = false;
  export let friendsStatus = "";
  export let onAcceptRemoteFriend = () => {};
  export let onDeclineRemoteFriend = () => {};
  export let onCancelRemoteFriend = () => {};
  export let onRemoveRemoteFriend = () => {};
  export let onBlockRemoteFriend = () => {};
  export let onUnblockRemoteFriend = () => {};
  export let onOpenRemoteProfile = () => {};
  export let onSaveRemoteProfile = () => {};
  export let remoteProfileBusy = false;
  export let remoteProfileStatus = "";
  export let libraryShares = [];
  export let onShareLibrary = () => {};
  export let onRevokeLibraryShare = () => {};
  export let onToggleLibraryAudio = () => {};
  export let friendUsername = "";
  export let onSendFriendRequest = () => {};
  export let onAcceptFriend = () => {};
  export let onDeclineFriend = () => {};
  export let onCancelFriend = () => {};
  export let onRemoveFriend = () => {};
  export let onBlockFriend = () => {};
  export let onUnblockFriend = () => {};
  export let onLogout;
  export let onCreateInvitation;
  export let onCopyInvitation;
  export let onRevokeInvitation;
  export let onDeleteGuest;

  $: remoteProfilePrivate = (profile?.remote_profile_visibility || "friends") === "private";
</script>

<section class="profile-page">
  <button class="page-back" onclick={() => onNavigate("library")}><span>←</span> Volver a la biblioteca</button>
  <div class="profile-hero">
    <div class="profile-avatar-large">
      {#if profile?.avatar_url}
        <img src={assetUrl(profile.avatar_url)} alt="" />
      {:else}
        <span>{profileName.slice(0, 1).toUpperCase()}</span>
      {/if}
      <label title="Cambiar foto">✎<input type="file" accept="image/jpeg,image/png,image/webp" onchange={onUploadAvatar} /></label>
    </div>
    <div class="profile-heading">
      <span>Perfil</span>
      <h2>{profileName}</h2>
      <p>@{profileUsername} · {profile?.role === "owner" ? "Propietario" : "Invitado"}</p>
    </div>
  </div>
  <form class="profile-form" onsubmit={onSave}>
    <section class="profile-form-section">
      <div>
        <span>Detalles públicos</span>
        <p>Cómo quieres que aparezca tu nombre dentro de Auralith.</p>
      </div>
      <label>
        <span>Nombre visible</span>
        <input bind:value={profileName} maxlength="100" placeholder="Tu nombre" />
      </label>
    </section>
    <section class="profile-form-section">
      <div>
        <span>Cuenta</span>
        <p>Usuario que utilizas para iniciar sesión.</p>
      </div>
      <label>
        <span>Usuario</span>
        <input bind:value={profileUsername} maxlength="63" autocomplete="username" />
      </label>
    </section>
    <div class="profile-actions">
      <button type="button" class="profile-cancel" onclick={() => onNavigate("library")}>Cancelar</button>
      <button type="submit" class="profile-save">Guardar cambios</button>
    </div>
  </form>
  <section class="profile-account-actions">
    <div>
      <span>Géneros de canciones</span>
      <p>MusicBrainz es gratuito. Las consultas automáticas están desactivadas por defecto en este navegador y solo envían el nombre del artista; también puedes completar géneros manualmente desde la biblioteca.</p>
    </div>
    <label class="remote-profile-stats-toggle">
      <input
        type="checkbox"
        checked={genreLookupEnabled}
        onchange={(event) => onChangeGenreLookup(event.currentTarget.checked)}
      />
      <span>Buscar géneros automáticamente al subir canciones sin género</span>
    </label>
  </section>
  <section class="profile-account-actions">
    <div>
      <span>Perfil remoto</span>
      <p>Qué pueden ver tus amigos de otras instancias. Tu biblioteca y tus playlists no se abren por esto.</p>
    </div>
    <div class="remote-profile-controls">
      <div class="remote-profile-visibility">
        <button
          type="button"
          class:active={!remoteProfilePrivate}
          onclick={() => onSaveRemoteProfile("friends", Boolean(profile?.remote_profile_stats))}
          disabled={remoteProfileBusy}
        >Visible para amigos</button>
        <button
          type="button"
          class:active={remoteProfilePrivate}
          onclick={() => onSaveRemoteProfile("private", false)}
          disabled={remoteProfileBusy}
        >Privado</button>
      </div>
      <label class="remote-profile-stats-toggle">
        <input
          type="checkbox"
          checked={Boolean(profile?.remote_profile_stats)}
          disabled={remoteProfilePrivate || remoteProfileBusy}
          onchange={(event) => onSaveRemoteProfile("friends", event.currentTarget.checked)}
        />
        <span>Mostrar estadísticas (pistas, playlists y lo que comparto con esa persona)</span>
      </label>
      {#if remoteProfileStatus}
        <p class="history-status" role="status">{remoteProfileStatus}</p>
      {/if}
    </div>
  </section>
  <section class="profile-account-actions">
    <div>
      <span>Cuenta y datos</span>
      <p>Gestiona tu sesión y las copias locales de la biblioteca.</p>
    </div>
    <div class="profile-action-grid">
      {#if profile?.role === "owner"}
        <button type="button" onclick={onDownloadBackup}>
          <span>↧</span>
          <strong>Copia de seguridad</strong>
        </button>
        <label>
          <span>↥</span>
          <strong>Restaurar</strong>
          <input type="file" accept=".zip" onchange={onRestoreBackup} />
        </label>
      {/if}
      <button type="button" class="danger" onclick={onLogout}>
        <span>⏻</span>
        <strong>Cerrar sesión</strong>
      </button>
    </div>
  </section>
  <section class="profile-account-actions">
    <div>
      <span>Historial de escucha</span>
      <p>Alimenta tus estadísticas y el Wrapped. Puedes descargarlo en CSV o borrar las escuchas antiguas.</p>
    </div>
    <div class="history-actions">
      <button type="button" onclick={onExportHistory} disabled={historyBusy}>
        ↧ Exportar historial en CSV
      </button>
      <div class="history-delete">
        <button type="button" onclick={() => onDeleteHistory(90)} disabled={historyBusy}>Borrar +90 días</button>
        <button type="button" onclick={() => onDeleteHistory(365)} disabled={historyBusy}>Borrar +1 año</button>
        <button type="button" class="danger" onclick={() => onDeleteHistory(0)} disabled={historyBusy}>Borrar todo</button>
      </div>
      {#if historyStatus}
        <p class="history-status" role="status">{historyStatus}</p>
      {/if}
    </div>
  </section>
  {#if profile?.role === "owner" && storageSettings}
    <section class="profile-account-actions">
      <div>
        <span>Almacenamiento</span>
        <p>Elige cómo se guardan las canciones entre los proveedores conectados.</p>
      </div>
      <div class="storage-choices">
        {#if storageSettings.single}
          <p class="history-status">Con un solo proveedor no hay nada que repartir. Añade otro (por ejemplo Neon y Supabase) para poder elegir.</p>
        {:else}
          <button
            type="button"
            class:active={storageSettings.mode === "mirror"}
            onclick={() => onChangeStorageMode("mirror")}
            disabled={storageBusy}
          >
            <strong>Copias en todos</strong>
            <span>Cada canción se guarda en todos los proveedores. Gasta más cuota, pero perder uno no borra nada.</span>
          </button>
          <button
            type="button"
            class:active={storageSettings.mode === "balance"}
            onclick={() => onChangeStorageMode("balance")}
            disabled={storageBusy}
          >
            <strong>Repartido entre ambos</strong>
            <span>Cada canción se guarda en un solo proveedor, el que menos tiene. Así se comparten las cuotas y el ancho de banda.</span>
          </button>
          {#if storageStatus}
            <p class="history-status" role="status">{storageStatus}</p>
          {/if}
        {/if}
      </div>
    </section>
  {/if}
  {#if profile?.role === "owner" && federationSettings}
    <section class="profile-account-actions">
      <div>
        <span>Federación</span>
        <p>Una instancia privada no publica nada y solo existe para ti. Una federada se anuncia y acepta peticiones firmadas de las instancias que emparejes; emparejar no da acceso a tu biblioteca, eso se concede aparte desde Amigos.</p>
      </div>
      <div class="storage-choices">
        <button
          type="button"
          class:active={federationSettings.mode === "private"}
          onclick={() => onChangeFederationMode("private")}
          disabled={federationBusy}
        >
          <strong>Privada</strong>
          <span>No responde a otras instancias ni publica su identidad.</span>
        </button>
        <button
          type="button"
          class:active={federationSettings.mode === "federated"}
          onclick={() => onChangeFederationMode("federated")}
          disabled={federationBusy}
        >
          <strong>Federada</strong>
          <span>Se anuncia en {federationSettings.discovery} y acepta peticiones firmadas de las instancias emparejadas.</span>
        </button>
        {#if federationSettings.mode === "federated"}
          <p class="history-status">Identidad: {federationSettings.instance_id}</p>
          {#if federationSettings.outbox?.pending}
            <p class="history-status">
              {federationSettings.outbox.pending}
              {federationSettings.outbox.pending === 1 ? "entrega pendiente" : "entregas pendientes"}:
              la cola se reintenta automáticamente.
            </p>
            {#each federationSettings.outbox.deliveries || [] as delivery (delivery.id)}
              <div class="federation-instance">
                <div>
                  <strong>{delivery.instance_name || delivery.instance_id}</strong>
                  <span>
                    {delivery.path} · {delivery.attempts} {delivery.attempts === 1 ? "intento" : "intentos"}
                    · Próximo intento {new Date(delivery.next_attempt_at).toLocaleString()}
                  </span>
                  {#if delivery.last_error}
                    <span>Último error: {delivery.last_error}</span>
                  {/if}
                </div>
                <button
                  type="button"
                  title="Reintentar la cola de esta instancia respetando el orden"
                  onclick={() => onRetryFederationDelivery(delivery.id)}
                  disabled={federationBusy}
                >Reintentar cola</button>
              </div>
            {/each}
            {#if federationSettings.outbox.pending > federationSettings.outbox.limit}
              <div class="friends-actions">
                <button
                  type="button"
                  onclick={() => onChangeFederationOutboxPage(Math.max(0, federationSettings.outbox.offset - federationSettings.outbox.limit))}
                  disabled={federationBusy || federationSettings.outbox.offset === 0}
                >Anterior</button>
                <span>
                  {federationSettings.outbox.offset + 1}–{Math.min(federationSettings.outbox.offset + federationSettings.outbox.limit, federationSettings.outbox.pending)}
                  de {federationSettings.outbox.pending}
                </span>
                <button
                  type="button"
                  onclick={() => onChangeFederationOutboxPage(federationSettings.outbox.offset + federationSettings.outbox.limit)}
                  disabled={federationBusy || !federationSettings.outbox.has_more}
                >Siguiente</button>
              </div>
            {/if}
          {/if}
          {#each federationSettings.instances as instance (instance.instance_id)}
            <div class="federation-instance">
              <div>
                <strong>{instance.name || instance.base_url}</strong>
                <span>{instance.base_url} · {instance.status === "paired" ? "emparejada" : "sin confirmar"}</span>
              </div>
              <div class="friends-actions">
                <button
                  type="button"
                  onclick={() => onRemoveFederationInstance(instance.instance_id)}
                  disabled={federationBusy}
                  title="Desempareja y elimina los datos compartidos, pero permite volver a emparejar."
                >Quitar</button>
                <button
                  type="button"
                  onclick={() => onBlockFederationInstance(instance.instance_id)}
                  disabled={federationBusy}
                  title="Desempareja, elimina los datos compartidos y rechaza futuras solicitudes."
                >Bloquear</button>
              </div>
            </div>
          {/each}
          {#if federationSettings.blocked_instances?.length}
            <p class="friends-label">Instancias bloqueadas</p>
            {#each federationSettings.blocked_instances as instance (instance.instance_id)}
              <div class="federation-instance">
                <div>
                  <strong>{instance.name || instance.base_url}</strong>
                  <span>{instance.base_url} · bloqueada</span>
                </div>
                <button
                  type="button"
                  onclick={() => onUnblockFederationInstance(instance.instance_id)}
                  disabled={federationBusy}
                >Desbloquear</button>
              </div>
            {/each}
          {/if}
          {#if federationSettings.requests?.length}
            <p class="friends-label">Solicitudes de emparejamiento</p>
            {#each federationSettings.requests as request (request.instance_id)}
              <div class="federation-instance">
                <div>
                  <strong>{request.name || request.instance_id}</strong>
                  <span>{request.base_url} · esperando tu respuesta</span>
                </div>
                <div class="friends-actions">
                  <button type="button" onclick={() => onAcceptFederationRequest(request.instance_id)} disabled={federationBusy}>Aceptar</button>
                  <button type="button" onclick={() => onRejectFederationRequest(request.instance_id)} disabled={federationBusy}>Rechazar</button>
                </div>
              </div>
            {/each}
          {/if}
          <form
            class="federation-form"
            onsubmit={(event) => {
              event.preventDefault();
              onAddFederationInstance();
            }}
          >
            <input
              bind:value={federationUrl}
              placeholder="https://otra-instancia"
              aria-label="URL de la otra instancia"
              maxlength="255"
            />
            <button type="submit" disabled={federationBusy || !federationUrl.trim()}>Emparejar</button>
          </form>
          {#if federationSecret}
            <p class="federation-secret">Secreto para la otra instancia (se muestra una sola vez): <code>{federationSecret}</code></p>
          {/if}
        {/if}
        {#if federationStatus}
          <p class="history-status" role="status">{federationStatus}</p>
        {/if}
      </div>
    </section>
  {/if}
  {#if friends}
    <section class="profile-account-actions">
      <div>
        <span>Amigos</span>
        <p>Añade a otras personas de esta instancia o de otra instancia emparejada con usuario@instancia. Ser amigo no da acceso a nada por sí solo: compartes playlists y tu biblioteca una a una, y puedes retirar cada permiso cuando quieras.</p>
      </div>
      <div class="friends-panel">
        <form
          class="federation-form"
          onsubmit={(event) => {
            event.preventDefault();
            onSendFriendRequest();
          }}
        >
          <input
            bind:value={friendUsername}
            placeholder="@usuario o usuario@instancia"
            aria-label="Usuario para añadir como amigo"
            maxlength="255"
          />
          <button type="submit" disabled={friendsBusy || !friendUsername.trim()}>Enviar solicitud</button>
        </form>
        {#if friends.incoming.length}
          <p class="friends-label">Solicitudes recibidas</p>
          {#each friends.incoming as request (request.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{request.user.display_name}</strong>
                <span>@{request.user.username}</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onAcceptFriend(request.request_id)} disabled={friendsBusy}>Aceptar</button>
                <button type="button" onclick={() => onDeclineFriend(request.request_id)} disabled={friendsBusy}>Rechazar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.friends.length}
          <p class="friends-label">Tus amigos</p>
          {#each friends.friends as friend (friend.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{friend.user.display_name}</strong>
                <span>@{friend.user.username}</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onBlockFriend(friend.user)} disabled={friendsBusy}>Bloquear</button>
                <button type="button" onclick={() => onRemoveFriend(friend.user)} disabled={friendsBusy}>Quitar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.outgoing.length}
          <p class="friends-label">Solicitudes enviadas</p>
          {#each friends.outgoing as request (request.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{request.user.display_name}</strong>
                <span>@{request.user.username} · pendiente</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onCancelFriend(request.request_id)} disabled={friendsBusy}>Cancelar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.blocked.length}
          <p class="friends-label">Bloqueados</p>
          {#each friends.blocked as blocked (blocked.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{blocked.user.display_name}</strong>
                <span>@{blocked.user.username}</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onUnblockFriend(blocked.user)} disabled={friendsBusy}>Desbloquear</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.remote?.incoming.length}
          <p class="friends-label">Solicitudes de otras instancias</p>
          {#each friends.remote.incoming as request (request.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{request.user.display_name}</strong>
                <span>@{request.user.username} · {request.user.instance_name}</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onAcceptRemoteFriend(request.request_id)} disabled={friendsBusy}>Aceptar</button>
                <button type="button" onclick={() => onDeclineRemoteFriend(request.request_id)} disabled={friendsBusy}>Rechazar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.remote?.friends.length}
          <p class="friends-label">Amigos en otras instancias</p>
          {#each friends.remote.friends as friend (friend.request_id)}
            {@const libraryShare = libraryShares.find((share) => share.user.key === friend.user.key && share.user.instance_id === friend.user.instance_id)}
            <div class="federation-instance">
              <div>
                <strong>{friend.user.display_name}</strong>
                <span>@{friend.user.username} · {friend.user.instance_name}</span>
              </div>
              <div class="friends-actions">
                {#if friend.user.instance_url}
                  <button type="button" onclick={() => onOpenRemoteProfile(friend)} disabled={friendsBusy}>Ver perfil</button>
                  {#if libraryShare}
                    <button
                      type="button"
                      aria-pressed={libraryShare.allow_audio}
                      onclick={() => onToggleLibraryAudio(friend)}
                      disabled={friendsBusy}
                    >{libraryShare.allow_audio ? "Audio activado" : "Permitir audio"}</button>
                    <button type="button" onclick={() => onRevokeLibraryShare(friend)} disabled={friendsBusy}>No compartir biblioteca</button>
                  {:else}
                    <button type="button" onclick={() => onShareLibrary(friend)} disabled={friendsBusy}>Compartir biblioteca</button>
                  {/if}
                {/if}
                <button type="button" onclick={() => onBlockRemoteFriend(friend)} disabled={friendsBusy}>Bloquear</button>
                <button type="button" onclick={() => onRemoveRemoteFriend(friend)} disabled={friendsBusy}>Quitar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.remote?.outgoing.length}
          <p class="friends-label">Solicitudes enviadas a otras instancias</p>
          {#each friends.remote.outgoing as request (request.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{request.user.display_name}</strong>
                <span>@{request.user.username} · {request.user.instance_name} · pendiente</span>
              </div>
              <div class="friends-actions">
                <button type="button" onclick={() => onCancelRemoteFriend(request.request_id)} disabled={friendsBusy}>Cancelar</button>
              </div>
            </div>
          {/each}
        {/if}
        {#if friends.remote?.blocked.length}
          <p class="friends-label">Bloqueados en otras instancias</p>
          {#each friends.remote.blocked as blocked (blocked.request_id)}
            <div class="federation-instance">
              <div>
                <strong>{blocked.user.display_name}</strong>
                <span>@{blocked.user.username} · {blocked.user.instance_name}{blocked.status === "remote_blocked" ? " · te bloqueó" : ""}</span>
              </div>
              <div class="friends-actions">
                {#if blocked.status === "blocked"}
                  <button type="button" onclick={() => onUnblockRemoteFriend(blocked)} disabled={friendsBusy}>Desbloquear</button>
                {/if}
              </div>
            </div>
          {/each}
        {/if}
        {#if !friends.friends.length && !friends.incoming.length && !friends.outgoing.length && !friends.blocked.length && !friends.remote?.friends.length && !friends.remote?.incoming.length && !friends.remote?.outgoing.length && !friends.remote?.blocked.length}
          <p class="history-status">Todavía no tienes amigos. Escribe un usuario o usuario@instancia para enviarle una solicitud.</p>
        {/if}
        {#if friendsStatus}
          <p class="history-status" role="status">{friendsStatus}</p>
        {/if}
      </div>
    </section>
  {/if}
  {#if profile?.role === "owner"}
    <OwnerPanel
      bind:invitationName
      {invitationCode}
      {ownerUsers}
      {ownerInvitations}
      {onCreateInvitation}
      {onCopyInvitation}
      {onRevokeInvitation}
      {onDeleteGuest}
    />
  {/if}
</section>
