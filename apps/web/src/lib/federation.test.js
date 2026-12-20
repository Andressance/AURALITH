import test from "node:test";
import assert from "node:assert/strict";
import { createFederation } from "./federation.js";

function setup(overrides = {}) {
  const calls = [];
  const state = {
    settings: { mode: "private", outbox: { offset: 0 } },
    busy: false,
    status: "",
    secret: "",
    url: "https://other.example"
  };
  const federation = createFederation({
    api: async (path, options = {}) => {
      calls.push({ path, options });
      if (overrides.api) return overrides.api(path, options, state);
      return {};
    },
    askConfirm: async () => true,
    getSettings: () => state.settings,
    setSettings: (value) => { state.settings = value; },
    getBusy: () => state.busy,
    setBusy: (value) => { state.busy = value; },
    setStatus: (value) => { state.status = value; },
    setSecret: (value) => { state.secret = value; },
    getUrl: () => state.url,
    setUrl: (value) => { state.url = value; }
  });
  return { federation, state, calls };
}

test("loadSettings hides the section when the endpoint is missing", async () => {
  const { federation, state } = setup({
    api: async () => { throw new Error("not found"); }
  });
  await federation.loadSettings();
  assert.equal(state.settings, null);
});

test("changeMode saves and sets the private/federated message", async () => {
  const { federation, state, calls } = setup({
    api: async () => ({ mode: "federated" })
  });
  await federation.changeMode("federated");
  assert.equal(state.settings.mode, "federated");
  assert.equal(state.busy, false);
  assert.match(state.status, /se anuncia y acepta peticiones firmadas/);
  assert.equal(calls[0].path, "/api/federation/settings");
  assert.equal(calls[0].options.body, JSON.stringify({ mode: "federated" }));
});

test("changeMode does nothing when the mode is already active", async () => {
  const { federation, calls } = setup();
  await federation.changeMode("private");
  assert.equal(calls.length, 0);
});

test("addInstance stores the pairing secret and refreshes settings", async () => {
  const { federation, state, calls } = setup({
    api: async (path) => {
      if (path === "/api/federation/instances") return { secret: "s3cret", pairing: {} };
      return { mode: "private", instances: [] };
    }
  });
  await federation.addInstance();
  assert.equal(state.url, "");
  assert.equal(state.secret, "s3cret");
  assert.deepEqual(state.settings, { mode: "private", instances: [] });
  assert.match(state.status, /Copia el secreto/);
  assert.equal(calls.length, 2);
});

test("addInstance reports accepted and pending pairings", async () => {
  for (const [pairing, expected] of [
    [{ paired: true }, /ya se reconocen/],
    [{ pending: true }, /Solicitud enviada/],
    [{}, /no se completó/]
  ]) {
    const { federation, state } = setup({
      api: async (path) => path === "/api/federation/instances" ? { pairing } : {}
    });
    await federation.addInstance();
    assert.match(state.status, expected);
  }
});

test("blockInstance asks first and does nothing when rejected", async () => {
  let asked = 0;
  const { federation, state, calls } = setup({
    api: async (path) => path === "/api/federation" ? { mode: "private" } : {}
  });
  const original = createFederation;
  assert.ok(original);
  // Recreate with askConfirm returning false.
  const blocked = createFederation({
    api: async (path, options = {}) => { calls.push({ path, options }); return {}; },
    askConfirm: async () => { asked += 1; return false; },
    getSettings: () => state.settings,
    setSettings: (value) => { state.settings = value; },
    getBusy: () => state.busy,
    setBusy: (value) => { state.busy = value; },
    setStatus: (value) => { state.status = value; },
    setSecret: (value) => { state.secret = value; },
    getUrl: () => state.url,
    setUrl: (value) => { state.url = value; }
  });
  await blocked.blockInstance("inst-1");
  assert.equal(asked, 1);
  assert.equal(calls.length, 0);
  assert.equal(federation.loadSettings instanceof Function, true);
});

test("blockInstance posts and clears the secret", async () => {
  const { federation, state, calls } = setup({
    api: async (path) => path === "/api/federation" ? { mode: "private" } : {}
  });
  state.secret = "old";
  await federation.blockInstance("inst 1");
  assert.equal(calls[0].path, "/api/federation/instances/inst%201/block");
  assert.equal(calls[0].options.method, "POST");
  assert.equal(state.secret, "");
  assert.match(state.status, /bloqueada/);
});

test("answerRequest accepts and rejects with distinct messages", async () => {
  const accepted = setup({
    api: async (path) => path === "/api/federation" ? { mode: "federated" } : { verified: true }
  });
  await accepted.federation.answerRequest("i1", true);
  assert.equal(accepted.calls[0].path, "/api/federation/requests/i1/accept");
  assert.match(accepted.state.status, /ya pueden hablar/);

  const rejected = setup({
    api: async () => ({ mode: "private" })
  });
  await rejected.federation.answerRequest("i1", false);
  assert.equal(rejected.calls[0].options.method, "DELETE");
  assert.match(rejected.state.status, /rechazada/);
});

test("retryDelivery reloads the current outbox page and reports count", async () => {
  const { federation, state, calls } = setup({
    api: async (path) => {
      if (path.includes("/retry")) return { scheduled: 3 };
      return { items: [], offset: 10 };
    }
  });
  state.settings = { mode: "private", outbox: { offset: 10 } };
  await federation.retryDelivery("delivery-1");
  assert.equal(calls[0].path, "/api/federation/outbox/delivery-1/retry");
  assert.equal(calls[1].path, "/api/federation/outbox?offset=10&limit=10");
  assert.match(state.status, /3 entrega/);
  assert.equal(state.settings.outbox.offset, 10);
});

test("outbox pagination errors stay in status and release busy", async () => {
  const { federation, state } = setup({
    api: async () => { throw new Error("outbox failed"); }
  });
  await federation.changeOutboxPage(20);
  assert.equal(state.status, "outbox failed");
  assert.equal(state.busy, false);
});
