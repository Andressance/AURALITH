// Wrapped, stats overview and dashboard layout, moved out of App.svelte.
// Request ids and the save chain stay inside this module; the caller owns the
// reactive values used by the page components.

export function createStats({
  api,
  getWrapped,
  setWrapped,
  getWrappedYears,
  setWrappedYears,
  getWrappedYear,
  setWrappedYear,
  setWrappedLoading,
  setWrappedError,
  getStatsOverview,
  setStatsOverview,
  getStatsPeriod,
  setStatsPeriod,
  setStatsLoading,
  setStatsError,
  getDashboardWidgets,
  setDashboardWidgets,
  setDashboardSaving
}) {
  let wrappedRequestId = 0;
  let statsRequestId = 0;
  let dashboardSaveId = 0;
  let dashboardSaveChain = Promise.resolve();

  async function loadWrapped(year) {
    const request = ++wrappedRequestId;
    setWrappedLoading(true);
    setWrappedError("");
    try {
      const years = await api("/api/stats/years");
      const result = await api(`/api/stats/wrapped?year=${encodeURIComponent(year)}`);
      // Changing the year quickly can make an older response arrive last.
      if (request !== wrappedRequestId) return;
      setWrappedYears(years);
      setWrapped(result);
      setWrappedYear(result.year);
    } catch (cause) {
      if (request === wrappedRequestId) setWrappedError(cause.message);
    } finally {
      if (request === wrappedRequestId) setWrappedLoading(false);
    }
  }

  async function loadStats(period = getStatsPeriod()) {
    const request = ++statsRequestId;
    setStatsLoading(true);
    setStatsError("");
    try {
      const [overview, layout] = await Promise.all([
        api(`/api/stats/overview?period=${encodeURIComponent(period)}`),
        api("/api/stats/dashboard")
      ]);
      if (request !== statsRequestId) return;
      setStatsOverview(overview);
      setStatsPeriod(period);
      setDashboardWidgets(layout.widgets || []);
    } catch (cause) {
      if (request === statsRequestId) setStatsError(cause.message);
    } finally {
      if (request === statsRequestId) setStatsLoading(false);
    }
  }

  // Layout writes are chained so two quick edits cannot reach the server out of
  // order and leave the older design stored. Only the newest answer is applied.
  function saveDashboardWidgets(widgets) {
    const request = ++dashboardSaveId;
    setDashboardWidgets(widgets);
    setDashboardSaving(true);
    setStatsError("");
    dashboardSaveChain = dashboardSaveChain.then(async () => {
      try {
        const saved = await api("/api/stats/dashboard", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ widgets })
        });
        if (request === dashboardSaveId) setDashboardWidgets(saved.widgets || widgets);
      } catch (cause) {
        if (request !== dashboardSaveId) return;
        setStatsError(cause.message);
        // Do not leave edits on screen that the server rejected.
        await loadStats(getStatsPeriod());
      } finally {
        if (request === dashboardSaveId) setDashboardSaving(false);
      }
    });
    return dashboardSaveChain;
  }

  function resetDashboard() {
    const request = ++dashboardSaveId;
    setDashboardSaving(true);
    setStatsError("");
    dashboardSaveChain = dashboardSaveChain.then(async () => {
      try {
        const saved = await api("/api/stats/dashboard/reset", { method: "POST" });
        if (request === dashboardSaveId) setDashboardWidgets(saved.widgets || []);
      } catch (cause) {
        if (request === dashboardSaveId) setStatsError(cause.message);
      } finally {
        if (request === dashboardSaveId) setDashboardSaving(false);
      }
    });
    return dashboardSaveChain;
  }

  return { loadWrapped, loadStats, saveDashboardWidgets, resetDashboard };
}
