import test from "node:test";
import assert from "node:assert/strict";
import { createStats } from "./stats.js";

function setup(api) {
  const state = {
    wrapped: null,
    years: [],
    year: 2026,
    wrappedLoading: false,
    wrappedError: "",
    overview: null,
    period: "year",
    statsLoading: false,
    statsError: "",
    widgets: [],
    saving: false
  };
  const stats = createStats({
    api,
    getWrapped: () => state.wrapped,
    setWrapped: (value) => { state.wrapped = value; },
    getWrappedYears: () => state.years,
    setWrappedYears: (value) => { state.years = value; },
    getWrappedYear: () => state.year,
    setWrappedYear: (value) => { state.year = value; },
    setWrappedLoading: (value) => { state.wrappedLoading = value; },
    setWrappedError: (value) => { state.wrappedError = value; },
    getStatsOverview: () => state.overview,
    setStatsOverview: (value) => { state.overview = value; },
    getStatsPeriod: () => state.period,
    setStatsPeriod: (value) => { state.period = value; },
    setStatsLoading: (value) => { state.statsLoading = value; },
    setStatsError: (value) => { state.statsError = value; },
    getDashboardWidgets: () => state.widgets,
    setDashboardWidgets: (value) => { state.widgets = value; },
    setDashboardSaving: (value) => { state.saving = value; }
  });
  return { stats, state };
}

test("loadWrapped stores the years, result and effective year", async () => {
  const { stats, state } = setup(async (path) => {
    if (path === "/api/stats/years") return [2025, 2026];
    return { year: 2025, total_plays: 10 };
  });
  await stats.loadWrapped(2025);
  assert.deepEqual(state.years, [2025, 2026]);
  assert.deepEqual(state.wrapped, { year: 2025, total_plays: 10 });
  assert.equal(state.year, 2025);
  assert.equal(state.wrappedLoading, false);
  assert.equal(state.wrappedError, "");
});

test("loadWrapped ignores an older response that arrives last", async () => {
  let releaseFirst;
  const first = new Promise((resolve) => { releaseFirst = resolve; });
  let call = 0;
  const { stats, state } = setup(async (path) => {
    if (path === "/api/stats/years") return [2025, 2026];
    call += 1;
    if (call === 1) return first;
    return { year: 2026, total_plays: 99 };
  });
  const older = stats.loadWrapped(2025);
  await stats.loadWrapped(2026);
  releaseFirst({ year: 2025, total_plays: 1 });
  await older;
  assert.deepEqual(state.wrapped, { year: 2026, total_plays: 99 });
  assert.equal(state.year, 2026);
});

test("loadWrapped keeps the error message and releases loading", async () => {
  const { stats, state } = setup(async () => { throw new Error("sin datos"); });
  await stats.loadWrapped(2026);
  assert.equal(state.wrappedError, "sin datos");
  assert.equal(state.wrappedLoading, false);
});

test("loadStats stores overview, period and widgets", async () => {
  const { stats, state } = setup(async (path) => {
    if (path.startsWith("/api/stats/overview")) return { plays: 5 };
    return { widgets: [{ id: "top" }] };
  });
  await stats.loadStats("month");
  assert.deepEqual(state.overview, { plays: 5 });
  assert.equal(state.period, "month");
  assert.deepEqual(state.widgets, [{ id: "top" }]);
  assert.equal(state.statsLoading, false);
});

test("loadStats reports failures without replacing the old overview", async () => {
  const { stats, state } = setup(async () => { throw new Error("stats down"); });
  state.overview = { plays: 5 };
  await stats.loadStats("week");
  assert.equal(state.statsError, "stats down");
  assert.deepEqual(state.overview, { plays: 5 });
  assert.equal(state.statsLoading, false);
});

test("dashboard saves run in order and the newest answer wins", async () => {
  const order = [];
  let releaseFirst;
  const gate = new Promise((resolve) => { releaseFirst = resolve; });
  const { stats, state } = setup(async (path, options) => {
    if (path !== "/api/stats/dashboard") return {};
    const widgets = JSON.parse(options.body).widgets;
    order.push(widgets[0].id);
    if (widgets[0].id === "first") {
      await gate;
      return { widgets: [{ id: "first" }] };
    }
    return { widgets };
  });
  const first = stats.saveDashboardWidgets([{ id: "first" }]);
  const second = stats.saveDashboardWidgets([{ id: "second" }]);
  assert.equal(order.length, 0);
  releaseFirst();
  await Promise.all([first, second]);
  assert.deepEqual(order, ["first", "second"]);
  assert.deepEqual(state.widgets, [{ id: "second" }]);
  assert.equal(state.saving, false);
});

test("a rejected dashboard save reloads the stored layout", async () => {
  const calls = [];
  const { stats, state } = setup(async (path) => {
    calls.push(path);
    if (path === "/api/stats/dashboard" && calls.length === 1) throw new Error("bad layout");
    if (path.startsWith("/api/stats/overview")) return { plays: 1 };
    return { widgets: [{ id: "server" }] };
  });
  await stats.saveDashboardWidgets([{ id: "local" }]);
  assert.deepEqual(state.widgets, [{ id: "server" }]);
  assert.equal(calls.filter((path) => path === "/api/stats/dashboard").length, 2);
  assert.equal(calls.includes("/api/stats/dashboard/reset"), false);
  assert.equal(state.saving, false);
});

test("resetDashboard asks the server and stores the returned widgets", async () => {
  const { stats, state } = setup(async () => ({ widgets: [{ id: "default" }] }));
  await stats.resetDashboard();
  assert.deepEqual(state.widgets, [{ id: "default" }]);
  assert.equal(state.saving, false);
});
