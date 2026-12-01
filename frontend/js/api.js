window.OAApi = (function () {
  let token = localStorage.getItem("oreassay_token") || "";

  async function req(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (token) headers.Authorization = "Bearer " + token;
    const res = await fetch(path, Object.assign({}, opts, { headers }));
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = { detail: text }; }
    if (!res.ok) {
      const msg = (data && (data.detail || data.message)) || res.statusText;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return data;
  }

  return {
    setToken(t) {
      token = t || "";
      if (t) localStorage.setItem("oreassay_token", t);
      else localStorage.removeItem("oreassay_token");
    },
    getToken() { return token; },
    login: (username, password) => req("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
    me: () => req("/api/auth/me"),
    logout: () => req("/api/auth/logout", { method: "POST" }),
    health: () => req("/api/health"),
    dashboard: () => req("/api/dashboard"),
    mines: () => req("/api/mines"),
    createMine: (body) => req("/api/mines", { method: "POST", body: JSON.stringify(body) }),
    suspendMine: (id) => req(`/api/mines/${id}/suspend`, { method: "POST" }),
    lots: (q) => req("/api/lots" + (q ? "?" + new URLSearchParams(q) : "")),
    createLot: (body) => req("/api/lots", { method: "POST", body: JSON.stringify(body) }),
    markAssaying: (id) => req(`/api/lots/${id}/mark-assaying`, { method: "POST" }),
    samples: (q) => req("/api/samples" + (q ? "?" + new URLSearchParams(q) : "")),
    registerSample: (body) => req("/api/samples", { method: "POST", body: JSON.stringify(body) }),
    sealSample: (id) => req(`/api/samples/${id}/seal`, { method: "POST" }),
    assays: (q) => req("/api/assays" + (q ? "?" + new URLSearchParams(q) : "")),
    startAssay: (body) => req("/api/assays", { method: "POST", body: JSON.stringify(body) }),
    completeAssay: (id, body) => req(`/api/assays/${id}/complete`, { method: "POST", body: JSON.stringify(body) }),
    grades: () => req("/api/grades"),
    issueOfficial: (body) => req("/api/grades/official", { method: "POST", body: JSON.stringify(body) }),
    issueShadow: (body) => req("/api/grades/shadow", { method: "POST", body: JSON.stringify(body) }),
    moisture: (q) => req("/api/moisture" + (q ? "?" + new URLSearchParams(q) : "")),
    createMoisture: (body) => req("/api/moisture", { method: "POST", body: JSON.stringify(body) }),
    lockMoisture: (id) => req(`/api/moisture/${id}/lock`, { method: "POST" }),
    settle: () => req("/api/settle"),
    postSettle: (body) => req("/api/settle/post", { method: "POST", body: JSON.stringify(body) }),
    rejects: () => req("/api/rejects"),
    openReject: (body) => req("/api/rejects", { method: "POST", body: JSON.stringify(body) }),
    ship: () => req("/api/ship"),
    releaseShip: (body) => req("/api/ship/release", { method: "POST", body: JSON.stringify(body) }),
    labs: () => req("/api/labs"),
    upsertLab: (body) => req("/api/labs", { method: "POST", body: JSON.stringify(body) }),
    calibrateLab: (id) => req(`/api/labs/${id}/calibrate`, { method: "POST" }),
    timeline: () => req("/api/history/timeline"),
    audit: () => req("/api/audit"),
    reconcileShipSettle: () => req("/api/audit/reconcile/ship-settle"),
    locks: () => req("/api/locks"),
    activeLocks: () => req("/api/locks/active"),
    acquireLock: (body) => req("/api/locks/acquire", { method: "POST", body: JSON.stringify(body) }),
    releaseLock: (body) => req("/api/locks/release", { method: "POST", body: JSON.stringify(body) }),
    stubs: () => req("/api/stubs"),
    stubSatellite: () => req("/api/stubs/satellite_grade_bridge/push", { method: "POST", body: "{}" }),
    stubCustoms: () => req("/api/stubs/customs_manifest_bridge/submit", { method: "POST", body: "{}" }),
  };
})();