window.OAShip = {
  props: ["refreshKey"],
  data() { return { rows: [], driftMap: {}, err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    driftCount() { return Object.keys(this.driftMap).length; }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try {
        const [rows, recon] = await Promise.all([OAApi.ship(), OAApi.reconcileShipSettle()]);
        this.rows = rows;
        this.err = "";
        // 账实漂移由审计对账接口驱动，前端不自行推断，避免假绿。
        this.driftMap = {};
        (recon.drifts || []).forEach((d) => { this.driftMap[d.ship_id] = d; });
      } catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      if (this.driftMap[row.id]) return "row-bad";
      const s = row.status;
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released") return "row-ok";
      if (s === "draft" || s === "open" || s === "running") return "row-warn";
      if (s === "rejected" || s === "voided") return "row-bad";
      return "";
    },
    isDrift(row) { return !!this.driftMap[row.id]; }
  },
  template: `
  <div class="view-ship">
    <div class="view-head">
      <h2 class="section-title">发运台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="drift-banner" v-if="driftCount > 0">
      检出 {{ driftCount }} 笔跳吨账放行（无 posted 交割吨却已 released），账实漂移，禁止当健康放行。
    </div>
    <div class="drift-banner clean" v-else>发运-交割吨账核对一致，无跳吨账漂移。</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>lot_code</th><th>berth</th><th>status</th><th>settle_status</th><th>吨账核对</th><th>released_at</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.lot_code }}</td><td>{{ row.berth }}</td>
            <td>{{ row.status }}</td><td>{{ row.settle_status || 'missing' }}</td>
            <td><span class="badge" :class="isDrift(row) ? 'badge-drift' : 'badge-clean'">{{ isDrift(row) ? '跳吨账漂移' : 'posted 已核' }}</span></td>
            <td>{{ row.released_at }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/ship · 对账 /api/audit/reconcile/ship-settle</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位。</p>
      <p>扣湿锁定后方可交割；放行必核 posted 交割吨，禁止未账先放，跳吨整笔拒写回滚。</p>
    </section>
  </div>`
};
