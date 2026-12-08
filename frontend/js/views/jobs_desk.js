const JobsDesk = {
  props: ['items'],
  computed: {
    formalItems() {
      return this.items.filter(j => !j.shadow_schedule);
    },
    shadowItems() {
      return this.items.filter(j => j.shadow_schedule === 1);
    },
  },
  template: `
    <div>
      <div class="rc-card"><h2>浇注工单 · 正式队列</h2>
        <table class="rc-table">
          <thead><tr><th>工单号</th><th>模具</th><th>配方</th><th>状态</th><th>可开浇</th></tr></thead>
          <tbody>
            <tr v-for="j in formalItems" :key="j.id">
              <td>{{ j.job_code }}</td><td>{{ j.mold_code }}</td><td>{{ j.recipe_code }}</td>
              <td>{{ j.status }}</td>
              <td>
                <span v-if="j.can_pour" class="rc-tag rc-tag-ok">可开浇</span>
                <span v-else class="rc-tag rc-tag-muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="rc-card"><h2>影子下一模条（未升正，禁开浇）</h2>
        <p v-if="shadowItems.length === 0" class="rc-hint">暂无影子排程</p>
        <table v-else class="rc-table">
          <thead><tr><th>工单号</th><th>模具</th><th>配方</th><th>状态</th><th>放行标记</th></tr></thead>
          <tbody>
            <tr v-for="j in shadowItems" :key="j.id" class="rc-row-shadow">
              <td>{{ j.job_code }}</td><td>{{ j.mold_code }}</td><td>{{ j.recipe_code }}</td>
              <td>{{ j.status }}</td>
              <td><span class="rc-tag rc-tag-block">影子·禁开浇</span></td>
            </tr>
          </tbody>
        </table>
        <p class="rc-hint">上一模脱模点检（销钉/分型面/残料）三格勾齐且离房后原子升正，升正前不进正式队列、不计浇注数、不预扣料桶。</p>
      </div>
    </div>`
};
