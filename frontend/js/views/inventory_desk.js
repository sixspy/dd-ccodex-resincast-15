const InventoryDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>树脂料桶</h2>
      <table class="rc-table"><thead><tr><th>桶号</th><th>配方</th><th>余量</th><th>状态</th></tr></thead>
      <tbody><tr v-for="p in items" :key="p.id">
        <td>{{ p.pail_code }}</td><td>{{ p.recipe_code }}</td>
        <td>{{ p.remain_kg }} kg</td><td>{{ p.status }}</td>
      </tr></tbody></table>
      <p class="rc-hint">料桶只在正式浇注记重时同笔扣减；未点检模具的影子排程不得预扣。</p>
    </div>`
};
