window.OAStubs = {
  props: ["refreshKey"],
  data() { return { items: [], err: "", probe: "" }; },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      try { this.items = await OAApi.stubs(); this.err = ""; }
      catch (e) { this.err = e.message; }
    },
    async trySatellite() {
      try { await OAApi.stubSatellite(); this.probe = "意外成功"; }
      catch (e) { this.probe = e.message; }
    },
    async tryCustoms() {
      try { await OAApi.stubCustoms(); this.probe = "意外成功"; }
      catch (e) { this.probe = e.message; }
    }
  },
  template: `
  <div class="view-stubs">
    <h2 class="section-title">外部系统空桩</h2>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="stub-grid">
      <article class="panel" v-for="s in items" :key="s.name">
        <h3>{{ s.title }}</h3>
        <p class="muted">{{ s.note }}</p>
        <span class="badge stub">{{ s.status }}</span>
      </article>
    </div>
    <div class="actions">
      <button type="button" class="btn ghost" @click="trySatellite">试调卫星品位桥</button>
      <button type="button" class="btn ghost" @click="tryCustoms">试调海关舱单桥</button>
    </div>
    <p class="msg" v-if="probe">{{ probe }}</p>
  </div>`
};
