const MetricDashboard = {
  props: ['tiles', 'busyBays', 'lowPails', 'shadowSchedule'],
  emits: ['open-pour', 'open-claim', 'open-demold'],
  template: `
    <section>
      <div class="rc-tiles">
        <div class="rc-tile" v-for="(n, label) in tiles" :key="label">
          <h3>{{ label }}</h3>
          <div class="num">{{ n }}</div>
        </div>
      </div>
      <div class="rc-actions">
        <button class="rc-btn-primary" @click="$emit('open-pour')">开浇注</button>
        <button class="rc-btn-ghost" @click="$emit('open-claim')">占模具</button>
        <button class="rc-btn-ghost" @click="$emit('open-demold')">脱模点检</button>
      </div>
      <div class="rc-card">
        <p>固化房占用：{{ busyBays }} 间 · 低余量料桶：{{ lowPails }} 桶</p>
        <p>影子下一模条：<strong>{{ shadowSchedule || 0 }}</strong> 张（未升正，<em>不计入浇注块</em>、不预扣料桶）</p>
      </div>
    </section>
  `,
};
