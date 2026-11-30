const { createApp, ref, computed, onMounted } = Vue;

const NAV = [
  { id: "dashboard", title: "总览" },
  { id: "mines", title: "矿山" },
  { id: "lots", title: "矿批" },
  { id: "samples", title: "封样" },
  { id: "assays", title: "化验" },
  { id: "grades", title: "品位证" },
  { id: "moisture", title: "扣湿" },
  { id: "settle", title: "交割吨" },
  { id: "rejects", title: "退样复检" },
  { id: "ship", title: "发运" },
  { id: "labs", title: "化验台" },
  { id: "history", title: "沿革" },
  { id: "stubs", title: "空桩" },
];

createApp({
  components: {
    dashboard: OADashboard,
    mines: OAMines,
    lots: OALots,
    samples: OASamples,
    assays: OAAssays,
    grades: OAGrades,
    moisture: OAMoisture,
    settle: OASettle,
    rejects: OARejects,
    ship: OAShip,
    labs: OALabs,
    history: OAHistory,
    stubs: OAStubs,
  },
  setup() {
    const user = ref(null);
    const page = ref("dashboard");
    const refreshKey = ref(0);
    const loginForm = ref({ username: "admin", password: "admin123" });
    const err = ref("");
    const health = ref(null);
    const title = computed(() => (NAV.find((x) => x.id === page.value) || {}).title || "");

    async function tryMe() {
      if (!OAApi.getToken()) return;
      try {
        user.value = await OAApi.me();
        err.value = "";
      } catch (e) {
        OAApi.setToken("");
        user.value = null;
      }
    }

    async function pullHealth() {
      try {
        health.value = await OAApi.health();
      } catch (e) {
        health.value = null;
      }
    }

    async function doLogin() {
      try {
        const res = await OAApi.login(loginForm.value.username, loginForm.value.password);
        OAApi.setToken(res.token);
        user.value = res;
        err.value = "";
        page.value = "dashboard";
        refreshKey.value++;
        await pullHealth();
      } catch (e) {
        err.value = e.message;
      }
    }

    async function doLogout() {
      try {
        await OAApi.logout();
      } catch (e) {}
      OAApi.setToken("");
      user.value = null;
    }

    function go(id) {
      page.value = id;
      refreshKey.value++;
    }

    onMounted(async () => {
      await tryMe();
      if (user.value) await pullHealth();
    });

    return {
      user,
      page,
      refreshKey,
      loginForm,
      err,
      title,
      nav: NAV,
      health,
      doLogin,
      doLogout,
      go,
    };
  },
  template: `
  <div v-if="!user" class="login-shell">
    <div class="login-card ore-card">
      <h1 class="brand-mark">矿样化验封批台</h1>
      <p class="brand-sub">oreassay · 矿业资源化验交割</p>
      <div class="msg err" v-if="err">{{ err }}</div>
      <div class="field"><label>用户</label><input v-model="loginForm.username" autocomplete="username" /></div>
      <div class="field"><label>密码</label><input type="password" v-model="loginForm.password" autocomplete="current-password" /></div>
      <button type="button" class="btn primary" @click="doLogin">进入化验台</button>
      <p class="login-hint">演示账号：admin / assayer / viewer</p>
    </div>
  </div>
  <div v-else class="shell">
    <aside class="rail">
      <div class="brand-mark">矿样化验封批台</div>
      <div class="meta">{{ user.display || user.username }} · {{ user.role }}</div>
      <button type="button" class="nav-btn" v-for="n in nav" :key="n.id" :class="{active: page===n.id}" @click="go(n.id)">{{ n.title }}</button>
      <button type="button" class="btn ghost logout" @click="doLogout">退出</button>
      <div class="rail-foot" v-if="health">
        <span>矿批 {{ health.ore_lots }}</span>
        <span>封样 {{ health.sealed_samples }}</span>
      </div>
    </aside>
    <main class="main">
      <div class="topbar">
        <h1>{{ title }}</h1>
        <div class="userbox">其它垂类行业 · 矿业资源化验交割</div>
      </div>
      <component :is="page" :refresh-key="refreshKey" />
    </main>
  </div>`,
}).mount("#app");