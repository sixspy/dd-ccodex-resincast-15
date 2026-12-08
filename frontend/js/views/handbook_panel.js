const HandbookPanel = {
  props: ['sections'],
  template: `<div>
    <div v-for="s in sections" :key="s.id"
         :class="['rc-card', s.body.indexOf('口诀不等于点检') >= 0 ? 'rc-card-warn' : '']">
      <h3>{{ s.title }}<span v-if="s.body.indexOf('口诀不等于点检') >= 0" class="rc-tag rc-tag-block">口播不等于点检</span></h3>
      <p>{{ s.body }}</p>
    </div>
  </div>`
};
