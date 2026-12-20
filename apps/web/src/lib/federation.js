// Federation settings and pairing actions, moved out of App.svelte.
// The caller owns the reactive state through getters and setters so the
// component keeps the same bindings and markup.

export function createFederation({
  api,
  askConfirm,
  getSettings,
  setSettings,
  getBusy,
  setBusy,
  setStatus,
  setSecret,
  getUrl,
  setUrl
}) {
  async function loadSettings() {
    try {
      const settings = await api("/api/federation");
      setSettings(settings);
      return settings;
    } catch {
      // An instance without the federation tables hides the section.
      setSettings(null);
      return null;
    }
  }

  async function loadOutbox(offset = 0) {
    const page = await api(`/api/federation/outbox?offset=${offset}&limit=10`);
    const current = getSettings();
    if (current) {
      setSettings({
        ...current,
        outbox: { ...current.outbox, ...page }
      });
    }
  }

  async function changeOutboxPage(offset) {
    if (getBusy()) return;
    setBusy(true);
    try {
      await loadOutbox(offset);
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function retryDelivery(deliveryId) {
    if (getBusy() || !deliveryId) return;
    setBusy(true);
    setStatus("");
    try {
      const result = await api(
        `/api/federation/outbox/${encodeURIComponent(deliveryId)}/retry`,
        { method: "POST" }
      );
      setStatus(`Reintento iniciado: ${result.scheduled} entrega(s) de esa instancia.`);
      await loadOutbox(getSettings()?.outbox?.offset || 0);
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function changeMode(mode) {
    const current = getSettings();
    if (getBusy() || !current || current.mode === mode) return;
    setBusy(true);
    setStatus("");
    setSecret("");
    try {
      const settings = await api("/api/federation/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode })
      });
      setSettings(settings);
      setStatus(
        mode === "federated"
          ? "Guardado: la instancia ya se anuncia y acepta peticiones firmadas."
          : "Guardado: la instancia es privada y no responde a nadie. Las instancias emparejadas quedan guardadas."
      );
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function addInstance() {
    const url = getUrl().trim();
    if (getBusy() || !url) return;
    setBusy(true);
    setStatus("");
    setSecret("");
    try {
      const instance = await api("/api/federation/instances", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url })
      });
      setUrl("");
      const secret = instance.secret || "";
      setSecret(secret);
      setSettings(await api("/api/federation"));
      if (secret) {
        setStatus("Emparejamiento creado. Copia el secreto ahora: no se vuelve a mostrar.");
      } else if (instance.pairing?.paired) {
        setStatus("Emparejadas: las dos instancias ya se reconocen.");
      } else if (instance.pairing?.pending) {
        setStatus("Solicitud enviada. La otra instancia tiene que aceptarla desde su perfil.");
      } else {
        setStatus("Instancia actualizada. El emparejamiento automático no se completó.");
      }
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function answerRequest(instanceId, accept) {
    if (getBusy() || !instanceId) return;
    setBusy(true);
    setStatus("");
    try {
      if (accept) {
        const instance = await api(
          `/api/federation/requests/${encodeURIComponent(instanceId)}/accept`,
          { method: "POST" }
        );
        setStatus(
          instance.verified
            ? "Emparejamiento aceptado: las dos instancias ya pueden hablar."
            : "Emparejamiento guardado, pero la otra instancia no respondió todavía."
        );
      } else {
        await api(`/api/federation/requests/${encodeURIComponent(instanceId)}`, {
          method: "DELETE"
        });
        setStatus("Solicitud de emparejamiento rechazada.");
      }
      setSettings(await api("/api/federation"));
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function blockInstance(instanceId) {
    if (
      getBusy() ||
      !instanceId ||
      !(await askConfirm(
        "¿Bloquear esta instancia? Se desemparejará y se eliminarán amistades, recursos compartidos y permisos.",
        "Bloquear"
      ))
    ) return;
    setBusy(true);
    setStatus("");
    setSecret("");
    try {
      await api(`/api/federation/instances/${encodeURIComponent(instanceId)}/block`, {
        method: "POST"
      });
      setSettings(await api("/api/federation"));
      setStatus("Instancia bloqueada y sus datos federados eliminados.");
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function unblockInstance(instanceId) {
    if (getBusy() || !instanceId) return;
    setBusy(true);
    setStatus("");
    try {
      await api(`/api/federation/blocked/${encodeURIComponent(instanceId)}`, {
        method: "DELETE"
      });
      setSettings(await api("/api/federation"));
      setStatus("Instancia desbloqueada; podrá volver a solicitar emparejamiento.");
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function removeInstance(instanceId) {
    if (getBusy() || !instanceId) return;
    setBusy(true);
    setStatus("");
    setSecret("");
    try {
      await api(`/api/federation/instances/${encodeURIComponent(instanceId)}`, { method: "DELETE" });
      setSettings(await api("/api/federation"));
      setStatus("Instancia eliminada.");
    } catch (cause) {
      setStatus(cause.message);
    } finally {
      setBusy(false);
    }
  }

  return {
    loadSettings,
    changeOutboxPage,
    retryDelivery,
    changeMode,
    addInstance,
    answerRequest,
    blockInstance,
    unblockInstance,
    removeInstance
  };
}
