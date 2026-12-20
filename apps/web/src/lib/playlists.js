// CSV import, public playlist directory and remote/local playlist actions.
// App.svelte keeps the reactive values; this module owns the requests and the
// status messages shown on the playlists page.

export function createPlaylists({
  api,
  apiErrorMessage,
  loadPlaylists,
  getCsvName,
  setCsvName,
  setCsvImporting,
  getCsvReport,
  setCsvReport,
  setError,
  getSelectedPlaylist,
  setSelectedPlaylist,
  setRemotePlaylists,
  setRemotePlaylistDetail,
  setRemoteStatus,
  setPublicInstances,
  getPublicInstanceId,
  setPublicInstanceId,
  getPublicPlaylists,
  setPublicPlaylists,
  setPublicTotal,
  setPublicStatus,
  setPublicBusy
}) {
  async function importCsv(event) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const file = formElement.querySelector('input[type="file"]')?.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("name", getCsvName());
    setCsvImporting(true);
    setError("");
    try {
      setCsvReport(await api("/api/playlists/import/csv", { method: "POST", body: form }));
      setCsvName("");
      formElement.reset();
      await loadPlaylists();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setCsvImporting(false);
    }
  }

  async function confirmImportCandidate(result) {
    const report = getCsvReport();
    if (!report || !result.candidate || result.confirmed) return;
    try {
      await api(`/api/playlists/${report.playlist_id}/tracks/${result.candidate.id}`, {
        method: "POST"
      });
      setCsvReport({
        ...report,
        results: report.results.map((item) =>
          item.row === result.row ? { ...item, confirmed: true } : item
        )
      });
    } catch (cause) {
      setError(cause.message);
    }
  }

  async function loadRemotePlaylists({ keepStatus = false } = {}) {
    try {
      setRemotePlaylists(await api("/api/remote-playlists"));
      if (!keepStatus) setRemoteStatus("");
    } catch (cause) {
      setRemotePlaylists([]);
      setRemoteStatus(apiErrorMessage(cause));
    }
  }

  async function openRemotePlaylist(playlist) {
    setRemoteStatus("");
    try {
      setRemotePlaylistDetail(await api(`/api/remote-playlists/${playlist.id}`));
    } catch (cause) {
      setRemoteStatus(apiErrorMessage(cause));
    }
  }

  async function refreshRemotePlaylist(playlist) {
    setRemoteStatus("");
    try {
      setRemotePlaylistDetail(await api(`/api/remote-playlists/${playlist.id}/refresh`, {
        method: "POST"
      }));
      await loadRemotePlaylists();
    } catch (cause) {
      setRemoteStatus(apiErrorMessage(cause));
      setRemotePlaylistDetail(null);
      // The card may be gone now (a revoked playlist is purged), but the reason
      // must stay on screen instead of being cleared by the reload.
      await loadRemotePlaylists({ keepStatus: true });
    }
  }

  async function forgetRemotePlaylist(playlist) {
    try {
      await api(`/api/remote-playlists/${playlist.id}`, { method: "DELETE" });
      setRemotePlaylistDetail(null);
      await loadRemotePlaylists();
    } catch (cause) {
      setRemoteStatus(apiErrorMessage(cause));
    }
  }

  function loadRemoteShares(playlist) {
    return api(`/api/playlists/${playlist.id}/remote-shares`);
  }

  function shareWithRemote(playlist, handle) {
    return api(`/api/playlists/${playlist.id}/remote-shares`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handle })
    });
  }

  function toggleRemoteDownloads(playlist, shareId, allowDownloads) {
    return api(`/api/playlists/${playlist.id}/remote-shares/${shareId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_downloads: allowDownloads })
    });
  }

  function revokeRemoteShare(playlist, shareId) {
    return api(`/api/playlists/${playlist.id}/remote-shares/${shareId}`, {
      method: "DELETE"
    });
  }

  async function setVisibility(playlist) {
    const visibility = playlist.visibility === "public" ? "private" : "public";
    try {
      await api(`/api/playlists/${playlist.id}/visibility`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ visibility })
      });
      await loadPlaylists();
      const selected = getSelectedPlaylist();
      if (selected?.id === playlist.id) {
        setSelectedPlaylist({ ...selected, visibility });
      }
    } catch (cause) {
      setRemoteStatus(apiErrorMessage(cause));
    }
  }

  async function setDownloads(playlist) {
    const allowDownloads = !playlist.allow_downloads;
    try {
      await api(`/api/playlists/${playlist.id}/visibility`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allow_downloads: allowDownloads })
      });
      await loadPlaylists();
      const selected = getSelectedPlaylist();
      if (selected?.id === playlist.id) {
        setSelectedPlaylist({ ...selected, allow_downloads: allowDownloads });
      }
    } catch (cause) {
      setRemoteStatus(apiErrorMessage(cause));
    }
  }

  async function toggleLibrary(playlist) {
    try {
      await api(`/api/playlists/${playlist.id}/library`, {
        method: playlist.saved ? "DELETE" : "POST"
      });
      await loadPlaylists();
      const selected = getSelectedPlaylist();
      if (selected?.id === playlist.id) {
        setSelectedPlaylist(await api(`/api/playlists/${playlist.id}`));
      }
    } catch (cause) {
      setError(cause.message);
    }
  }

  async function loadPublicPlaylists(
    instanceId = getPublicInstanceId(),
    offset = 0,
    append = false
  ) {
    if (!instanceId) {
      setPublicPlaylists([]);
      setPublicTotal(0);
      return;
    }
    setPublicBusy(true);
    setPublicStatus("");
    try {
      const query = new URLSearchParams({ instance_id: instanceId, offset: String(offset) });
      const result = await api(`/api/remote-playlists/public?${query}`);
      setPublicTotal(result.total || 0);
      setPublicPlaylists(
        append
          ? [...getPublicPlaylists(), ...(result.playlists || [])]
          : result.playlists || []
      );
    } catch (cause) {
      setPublicPlaylists([]);
      setPublicTotal(0);
      setPublicStatus(apiErrorMessage(cause));
    } finally {
      setPublicBusy(false);
    }
  }

  async function loadPublicInstances() {
    try {
      const instances = await api("/api/remote-playlists/public/instances");
      setPublicInstances(instances);
      if (!instances.some((instance) => instance.instance_id === getPublicInstanceId())) {
        setPublicInstanceId(instances[0]?.instance_id || "");
      }
      if (getPublicInstanceId()) {
        await loadPublicPlaylists(getPublicInstanceId());
      } else {
        setPublicPlaylists([]);
        setPublicTotal(0);
        setPublicStatus("");
      }
    } catch (cause) {
      setPublicInstances([]);
      setPublicPlaylists([]);
      setPublicTotal(0);
      setPublicStatus(apiErrorMessage(cause));
    }
  }

  async function loadMorePublicPlaylists() {
    await loadPublicPlaylists(getPublicInstanceId(), getPublicPlaylists().length, true);
  }

  async function addPublicPlaylist(instanceId, playlist) {
    setPublicStatus("");
    try {
      await api("/api/remote-playlists/public", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instance_id: instanceId,
          playlist_id: playlist.playlist_id
        })
      });
      await Promise.all([loadRemotePlaylists(), loadPublicPlaylists(instanceId)]);
    } catch (cause) {
      setPublicStatus(apiErrorMessage(cause));
    }
  }

  return {
    importCsv,
    confirmImportCandidate,
    loadRemotePlaylists,
    openRemotePlaylist,
    refreshRemotePlaylist,
    forgetRemotePlaylist,
    loadRemoteShares,
    shareWithRemote,
    toggleRemoteDownloads,
    revokeRemoteShare,
    setVisibility,
    setDownloads,
    toggleLibrary,
    loadPublicInstances,
    loadPublicPlaylists,
    loadMorePublicPlaylists,
    addPublicPlaylist
  };
}
