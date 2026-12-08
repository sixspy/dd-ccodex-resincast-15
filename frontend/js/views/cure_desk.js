const CureDesk = {
  props: ['items'],
  template: `
    <div class="rc-card"><h2>固化房位</h2>
      <table class="rc-table"><thead><tr><th>房位</th><th>区域</th><th>探头</th><th>房位灯</th><th>占用工单</th><th>状态</th></tr></thead>
      <tbody><tr v-for="b in items" :key="b.id">
        <td>{{ b.bay_code }}</td><td>{{ b.zone }}</td>
        <td>{{ b.probe_ok ? '正常' : '断线' }}</td>
        <td>
          <span v-if="b.status !== '空闲'" class="rc-tag rc-tag-block">灯亮·占房</span>
          <span v-else class="rc-tag rc-tag-ok">灯灭·已离房</span>
        </td>
        <td>{{ b.job_code || '—' }}</td>
        <td>{{ b.status }}</td>
      </tr></tbody></table>
      <p class="rc-hint">上一模房位灯还亮时，同模具新工单只能停影子条，不得开下一模。</p>
    </div>`
};
