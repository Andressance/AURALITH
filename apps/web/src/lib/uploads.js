// Track upload queue, progress, genre lookup and destination playlists.
// App.svelte keeps the reactive variables; this module owns the workflow.

export function createUploads({
  api,
  apiErrorMessage,
  getSelectedPlaylistId,
  isGenreLookupEnabled,
  setError,
  getUploading,
  setUploading,
  getProgress,
  setProgress,
  getQueue,
  setQueue,
  getShowPicker,
  setShowPicker,
  getPendingFiles,
  setPendingFiles,
  getPlaylistIds,
  setPlaylistIds,
  getNewPlaylistName,
  setNewPlaylistName,
  loadTracks,
  refreshSelectedPlaylist
}) {
  function setItem(index, patch) {
    setQueue(
      getQueue().map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...patch } : item
      )
    );
  }

  async function upload(event) {
    const files = Array.from(event.target.files || []);
    if (!files.length) return;
    if (files.length > 1) {
      setPendingFiles(files);
      setPlaylistIds([]);
      setNewPlaylistName("");
      setShowPicker(true);
      event.target.value = "";
      return;
    }
    await run(files);
  }

  async function run(files) {
    if (!files?.length) return;
    setError("");
    setUploading(true);
    setQueue(files.map((file) => ({ name: file.name, status: "pending", detail: "En cola" })));
    setProgress(`0 de ${files.length} completadas`);

    const uploadedTrackIds = [];
    const selectedPlaylistId = getSelectedPlaylistId();
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      setItem(index, { status: "uploading", detail: "Subiendo..." });
      setProgress(`${index} de ${files.length} completadas`);
      const form = new FormData();
      form.append("file", file);
      try {
        const uploadedTrack = await api("/api/tracks", { method: "POST", body: form });
        if (uploadedTrack.id) uploadedTrackIds.push(uploadedTrack.id);
        if (selectedPlaylistId && uploadedTrack.id) {
          await api(`/api/playlists/${selectedPlaylistId}/tracks/${uploadedTrack.id}`, { method: "POST" });
        }
        let genreDetail = "";
        if (isGenreLookupEnabled() && uploadedTrack.id && !uploadedTrack.genre) {
          setItem(index, { detail: "Subida completada; buscando género..." });
          try {
            const result = await api(`/api/tracks/${uploadedTrack.id}/enrich-genre`, { method: "POST" });
            genreDetail = result.found
              ? ` · Género: ${result.track.genre}`
              : " · Sin género en MusicBrainz";
          } catch (cause) {
            genreDetail = " · No se pudo consultar el género";
            setError(`La canción se subió, pero no se pudo consultar MusicBrainz: ${apiErrorMessage(cause)}`);
          }
        }
        setItem(index, {
          status: "done",
          detail: `${uploadedTrack.duplicate ? "Ya estaba en la biblioteca" : "Subida completada"}${genreDetail}`
        });
      } catch (cause) {
        setItem(index, { status: "error", detail: cause.message });
        setError("Algunas canciones no se pudieron subir.");
      }
    }
    setProgress(`${files.length} de ${files.length} completadas`);
    setUploading(false);
    const newPlaylistName = getNewPlaylistName().trim();
    if (newPlaylistName && uploadedTrackIds.length) {
      await api("/api/playlists", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: newPlaylistName, track_ids: uploadedTrackIds })
      });
    }
    for (const playlistId of getPlaylistIds()) {
      if (uploadedTrackIds.length) {
        await api(`/api/playlists/${playlistId}/tracks`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ track_ids: uploadedTrackIds })
        });
      }
    }
    setPlaylistIds([]);
    setNewPlaylistName("");
    setPendingFiles([]);
    await Promise.all([loadTracks(), selectedPlaylistId ? refreshSelectedPlaylist() : Promise.resolve()]);
  }

  function togglePlaylist(playlistId) {
    const ids = getPlaylistIds();
    setPlaylistIds(
      ids.includes(playlistId)
        ? ids.filter((id) => id !== playlistId)
        : [...ids, playlistId]
    );
  }

  async function confirmPlaylist() {
    setShowPicker(false);
    await run(getPendingFiles());
  }

  function closePicker() {
    setShowPicker(false);
    setPendingFiles([]);
  }

  return {
    upload,
    run,
    togglePlaylist,
    confirmPlaylist,
    closePicker,
    isUploading: getUploading,
    isPickerOpen: getShowPicker
  };
}
