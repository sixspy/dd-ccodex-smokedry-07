import { PendingStrip } from "./pending_strip.js";
import { pairText } from "./format.js";

const ACTIONS = [
  { cut: 7, label: "标可售成品" },
];

export const LibraryPage = {
  components: { PendingStrip },
  props: ["library", "detail"],
  emits: ["cut", "open"],
  computed: {
    actions() {
      return ACTIONS;
    },
  },
  methods: {
    pairText,
    boxState(item) {
      if (!item.shadow_box) {
        return "空";
      }
      return item.shadow_box.state;
    },
    postingRoute(item) {
      return item.posting ? item.posting.route : "未落";
    },
  },
  template: `
    <section class="library-page" v-if="library">
      <header class="library-head">
        <div>
          <strong>库页 · 可售成品</strong>
          <span v-if="library.cut">{{ library.cut.title }}</span>
        </div>
        <p class="num">
          可售 {{ library.counts.sellable }} / {{ library.counts.runs }}
          · 试熏 {{ library.counts.trial }}
          · 影子匣待升正 {{ library.counts.held_intent }}
          · 已落账 {{ library.counts.posted }}
        </p>
      </header>
      <div class="library-rows" v-if="library.items.length">
        <article
          v-for="item in library.items"
          :key="item.run_code"
          class="library-row"
          :class="{ trial: item.trial_only, sellable: item.sellable }"
        >
          <p class="row-code">{{ item.run_code }} · {{ item.batch_label }}</p>
          <p class="row-room">{{ item.room_name }} · {{ item.species }} · {{ item.phase }}</p>
          <p class="row-state">{{ item.state_text }}</p>
          <dl class="row-trail">
            <div><dt>房次册</dt><dd>试熏 {{ item.register.trial_only ? "是" : "否" }} · 可售 {{ item.register.sale_marked ? "已标" : "空" }}</dd></div>
            <div><dt>影子匣</dt><dd>{{ boxState(item) }}</dd></div>
            <div><dt>互斥牌</dt><dd>{{ item.mutex_holder || "无人持有" }}</dd></div>
            <div><dt>落账单</dt><dd>{{ postingRoute(item) }}</dd></div>
            <div><dt>风味侧栏</dt><dd>样 {{ item.flavor.count }} · 未回 {{ item.flavor.pending_return }}</dd></div>
          </dl>
          <button type="button" class="ghost-btn" @click="$emit('open', item.run_code)">打开房次</button>
        </article>
      </div>
      <p v-else class="wait">库页还没有房次</p>
      <PendingStrip :actions="actions" @cut="(cut, extra) => $emit('cut', cut, extra)" />
    </section>
    <p v-else class="wait">正在铺库页</p>
  `,
};
