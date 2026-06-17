'use strict';

const { createApp, ref, reactive, computed, onMounted, onUnmounted } = Vue;

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const RECORD_TABS = [
  { id: 'update',     label: 'Updates' },
  { id: 'routing',    label: 'Routing' },
  { id: 'filter',     label: 'Filters' },
  { id: 'middleware', label: 'Middleware' },
  { id: 'fsm',        label: 'FSM' },
  { id: 'di',         label: 'DI' },
  { id: 'sql',        label: 'SQL' },
  { id: 'http',       label: 'HTTP' },
  { id: 'error',      label: 'Errors' },
];

const DIAGRAM_TABS = [
  { id: 'routertree', label: 'Router Tree' },
  { id: 'heatmap',    label: 'Heatmap' },
  { id: 'profiler',   label: 'Profiler' },
];

const TABS = [
  RECORD_TABS[0],                 // Updates
  DIAGRAM_TABS[0],                // Router Tree
  ...RECORD_TABS.slice(1),        // Routing … Errors
  DIAGRAM_TABS[1],                // Heatmap
  DIAGRAM_TABS[2],                // Profiler
];

const DIAGRAM_IDS = new Set(DIAGRAM_TABS.map(t => t.id));

function isInternalHandler(h) {
  return !!(h && h.module && h.module.startsWith('aiogram.'));
}

// ---------------------------------------------------------------------------
// useRecords composable
// ---------------------------------------------------------------------------

function useRecords(historySize = 1000) {
  const records = reactive({});
  const connected = ref(false);
  let ws = null;
  let reconnectTimer = null;

  RECORD_TABS.forEach(t => { records[t.id] = []; });

  function append(kind, record) {
    if (!records[kind]) records[kind] = [];
    records[kind].push(record);
    if (records[kind].length > historySize) {
      records[kind].splice(0, records[kind].length - historySize);
    }
  }

  async function seedHistory() {
    for (const tab of RECORD_TABS) {
      try {
        const res = await fetch(`/api/history?type=${tab.id}`);
        if (!res.ok) continue;
        const data = await res.json();
        const items = Array.isArray(data) ? data : (data.records || []);
        records[tab.id] = [];
        // /api/history returns most-recent-first; store oldest-first.
        items.slice().reverse().forEach(r => append(tab.id, r));
      } catch (_) {
      }
    }
  }

  function connect() {
    if (ws) return;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${proto}//${location.host}/ws`);

    ws.addEventListener('open', () => {
      connected.value = true;
      if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    });

    ws.addEventListener('message', evt => {
      let msg;
      try { msg = JSON.parse(evt.data); } catch (_) { return; }
      const kind = msg.kind || msg.type;
      if (kind) append(kind, msg);
    });

    ws.addEventListener('close', () => {
      connected.value = false;
      ws = null;
      reconnectTimer = setTimeout(connect, 5000);
    });

    ws.addEventListener('error', () => { ws && ws.close(); });
  }

  function disconnect() {
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    if (ws) { ws.close(); ws = null; }
  }

  onMounted(async () => { await seedHistory(); connect(); });
  onUnmounted(() => { disconnect(); });

  return { records, connected };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function fmtMs(ms) {
  if (ms == null) return '—';
  return ms < 1000 ? `${ms.toFixed(1)} ms` : `${(ms / 1000).toFixed(2)} s`;
}

function fmtTs(ts) {
  if (!ts) return '';
  return new Date(ts * 1000).toTimeString().slice(0, 8);
}

function shortState(s) {
  if (s == null) return '∅';
  // Trim long dotted paths like 'aiogram.fsm...Form:name' to the tail.
  const parts = String(s).split(/[.]/);
  return parts[parts.length - 1];
}

// ---------------------------------------------------------------------------
// KeyboardPreview component
// ---------------------------------------------------------------------------

const KeyboardPreview = {
  name: 'KeyboardPreview',
  props: { markup: { type: Object, default: null } },
  setup(props) {
    const rows = computed(() => {
      if (!props.markup) return [];
      if (props.markup.inline_keyboard) return props.markup.inline_keyboard;
      if (props.markup.keyboard) return props.markup.keyboard;
      return [];
    });
    const isInline = computed(() => !!(props.markup && props.markup.inline_keyboard));
    return { rows, isInline };
  },
  template: `
    <div v-if="rows.length" class="mt-2">
      <div v-for="(row, ri) in rows" :key="ri" class="flex flex-wrap gap-1 mb-1">
        <button
          v-for="(btn, bi) in row"
          :key="bi"
          class="px-2 py-1 rounded text-xs font-sans"
          :class="isInline
            ? 'bg-blue-700 hover:bg-blue-600 text-white'
            : 'bg-gray-600 hover:bg-gray-500 text-gray-100'"
          :title="isInline ? (btn.callback_data || btn.url || btn.text) : btn.text"
        >
          {{ btn.text }}
          <span v-if="isInline && btn.url" class="ml-1 text-blue-300 text-xs">↗</span>
        </button>
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// FsmDiffGroup
// ---------------------------------------------------------------------------

const FsmDiffGroup = {
  name: 'FsmDiffGroup',
  props: { diff: { type: Object, required: true } },
  setup() { return { open: ref(false) }; },
  template: `
    <div class="mt-1">
      <button
        class="text-xs text-gray-400 hover:text-gray-200 flex items-center gap-1"
        @click="open = !open"
      >
        <span>{{ open ? '▾' : '▸' }}</span>
        <span>data diff</span>
        <span class="text-gray-600">
          (+{{ Object.keys(diff.added || {}).length }}
           ~{{ Object.keys(diff.changed || {}).length }}
           -{{ Object.keys(diff.removed || {}).length }})
        </span>
      </button>
      <div v-if="open" class="mt-1 pl-3 border-l border-gray-700 text-xs space-y-0.5">
        <div v-for="(val, key) in diff.added || {}" :key="'a-'+key" class="text-green-400">
          + {{ key }}: {{ JSON.stringify(val) }}
        </div>
        <div v-for="(val, key) in diff.changed || {}" :key="'c-'+key" class="text-yellow-400">
          ~ {{ key }}: {{ JSON.stringify(val.old) }} → {{ JSON.stringify(val.new) }}
        </div>
        <div v-for="(val, key) in diff.removed || {}" :key="'r-'+key" class="text-red-400">
          - {{ key }}: {{ JSON.stringify(val) }}
        </div>
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// RouterNodeView
// ---------------------------------------------------------------------------

const RouterNodeView = {
  name: 'RouterNodeView',
  props: { node: { type: Object, required: true }, depth: { type: Number, default: 0 } },
  setup(props) {
    const open = ref(true);
    const HEX = /^0x[0-9a-f]+$/i;
    const displayName = computed(() => {
      const n = props.node.name;
      if (!n || HEX.test(n)) return props.depth === 0 ? 'Dispatcher' : '(router)';
      return n;
    });
    // hide aiogram's internal plumbing handlers (e.g. Dispatcher._listen_update).
    const visibleHandlers = computed(() =>
      (props.node.handlers || []).filter(h => !isInternalHandler(h))
    );
    return { open, displayName, visibleHandlers };
  },
  template: `
    <div class="select-none">
      <div
        class="flex items-center gap-2 py-0.5 cursor-pointer hover:bg-gray-900 rounded px-1"
        @click="open = !open"
      >
        <span class="text-gray-500 w-3 text-center">
          {{ (node.children && node.children.length) ? (open ? '▾' : '▸') : '·' }}
        </span>
        <span class="text-blue-300 font-semibold">{{ displayName }}</span>
        <span v-if="node.observers && node.observers.length" class="text-xs text-gray-500">
          [{{ node.observers.join(', ') }}]
        </span>
        <span v-if="visibleHandlers.length" class="text-xs text-gray-600">
          {{ visibleHandlers.length }} handler(s)
        </span>
      </div>
      <div v-if="open" class="pl-4 border-l border-gray-800 ml-2">
        <div
          v-for="h in visibleHandlers"
          :key="h.id"
          class="flex items-center gap-2 py-0.5 text-xs"
        >
          <span class="text-gray-600">↳</span>
          <span class="text-cyan-300">{{ h.name }}</span>
          <span class="text-gray-600 truncate">{{ h.module }}</span>
        </div>
        <router-node-view
          v-for="(child, i) in node.children"
          :key="i"
          :node="child"
          :depth="depth + 1"
        />
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// RoutePath
// ---------------------------------------------------------------------------

const RoutePath = {
  name: 'RoutePath',
  props: { path: { type: Array, default: () => [] }, matched: { type: Boolean, default: false } },
  template: `
    <div class="flex items-center flex-wrap gap-1">
      <template v-for="(node, i) in path" :key="i">
        <span
          class="px-2 py-0.5 rounded text-xs"
          :class="i === path.length - 1
            ? (matched ? 'bg-green-800 text-green-100' : 'bg-gray-700 text-gray-300')
            : 'bg-gray-800 text-gray-300'"
        >{{ node }}</span>
        <span v-if="i < path.length - 1" class="text-gray-600">→</span>
      </template>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// FsmTimeline
// ---------------------------------------------------------------------------

const FsmTimeline = {
  name: 'FsmTimeline',
  props: { records: { type: Array, default: () => [] } },
  setup(props) {
    const lanes = computed(() => {
      const stateRecs = props.records
        .filter(r => r.kind_of_change === 'state')
        .slice()
        .sort((a, b) => (a.seq || 0) - (b.seq || 0));

      const byUser = {};
      for (const r of stateRecs) {
        const key = r.user_id == null ? 'ungrouped' : String(r.user_id);
        (byUser[key] = byUser[key] || []).push(r);
      }

      return Object.entries(byUser).map(([user, recs]) => {
        const nodes = [shortState(recs[0].old_state)];
        recs.forEach(r => nodes.push(shortState(r.new_state)));
        return { user, nodes };
      });
    });
    return { lanes };
  },
  template: `
    <div class="space-y-3">
      <div v-if="!lanes.length" class="text-gray-500 text-xs">No state transitions yet.</div>
      <div v-for="lane in lanes" :key="lane.user" class="text-xs">
        <div class="text-gray-500 mb-1">user {{ lane.user }}</div>
        <div class="flex items-center flex-wrap gap-1">
          <template v-for="(node, i) in lane.nodes" :key="i">
            <span
              class="px-2 py-1 rounded border"
              :class="node === '∅'
                ? 'border-gray-700 text-gray-500'
                : 'border-purple-700 bg-purple-900/40 text-purple-200'"
            >{{ node }}</span>
            <span v-if="i < lane.nodes.length - 1" class="text-purple-500">→</span>
          </template>
        </div>
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// Record-list tab components
// ---------------------------------------------------------------------------

const UpdatesTab = {
  name: 'UpdatesTab',
  components: { KeyboardPreview },
  props: { records: Array },
  setup(props) {
    const expanded = ref(null);
    const toggle = id => { expanded.value = expanded.value === id ? null : id; };

    // each update emits an initial record (summary/raw, no outcome) and a
    // finalize record (outcome/duration).  Merge them by trace_id so the tab
    // shows one row per update instead of two.
    const merged = computed(() => {
      const byTrace = new Map();
      for (const r of props.records) {
        let m = byTrace.get(r.trace_id);
        if (!m) { m = { trace_id: r.trace_id, seq: r.seq, ts: r.ts }; byTrace.set(r.trace_id, m); }
        m.seq = Math.min(m.seq, r.seq);
        if (r.ts) m.ts = Math.max(m.ts || 0, r.ts);
        if (r.summary) m.summary = r.summary;
        if (r.update_id) m.update_id = r.update_id;
        if (r.event_type) m.event_type = r.event_type;
        if (r.user_id != null) m.user_id = r.user_id;
        if (r.chat_id != null) m.chat_id = r.chat_id;
        if (r.raw) m.raw = r.raw;
        if (r.outcome != null) m.outcome = r.outcome;
        if (r.duration_ms != null) m.duration_ms = r.duration_ms;
      }
      return [...byTrace.values()].sort((a, b) => b.seq - a.seq);
    });

    return { merged, expanded, toggle, fmtMs, fmtTs };
  },
  template: `
    <div class="space-y-1">
      <div v-if="!merged.length" class="text-gray-500 text-xs p-2">No updates yet.</div>
      <div
        v-for="r in merged"
        :key="r.trace_id"
        class="border border-gray-800 rounded p-2 hover:border-gray-600 cursor-pointer"
        @click="toggle(r.trace_id)"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="text-gray-400 text-xs">{{ fmtTs(r.ts) }}</span>
          <span
            class="text-xs px-1 rounded"
            :class="{
              'bg-green-800 text-green-200': r.outcome === 'handled',
              'bg-red-800 text-red-200': r.outcome === 'error',
              'bg-gray-700 text-gray-300': !r.outcome || r.outcome === 'unhandled',
            }"
          >{{ r.outcome || '…' }}</span>
          <span class="flex-1 truncate">{{ r.summary || ('update ' + (r.update_id || '')) }}</span>
          <span class="text-gray-500">{{ fmtMs(r.duration_ms) }}</span>
        </div>
        <div v-if="expanded === r.trace_id" class="mt-2 text-xs space-y-1">
          <div class="text-gray-400">update_id: {{ r.update_id }} | event: {{ r.event_type }}</div>
          <div v-if="r.user_id" class="text-gray-400">user: {{ r.user_id }} | chat: {{ r.chat_id }}</div>
          <keyboard-preview
            v-if="r.raw && r.raw.message && r.raw.message.reply_markup"
            :markup="r.raw.message.reply_markup"
          />
          <keyboard-preview
            v-else-if="r.raw && r.raw.callback_query && r.raw.callback_query.message && r.raw.callback_query.message.reply_markup"
            :markup="r.raw.callback_query.message.reply_markup"
          />
          <pre v-if="r.raw" class="mt-1 overflow-auto max-h-48 bg-gray-900 p-2 rounded text-xs leading-relaxed">{{ JSON.stringify(r.raw, null, 2) }}</pre>
        </div>
      </div>
    </div>
  `,
};

const RoutingTab = {
  name: 'RoutingTab',
  components: { RoutePath },
  props: { records: Array },
  setup(props) {
    const onlyMatched = ref(false);
    const visible = computed(() =>
      [...props.records].reverse()
        .filter(r => !isInternalHandler(r.handler))
        .filter(r => !onlyMatched.value || r.matched)
    );
    return { visible, onlyMatched, fmtTs };
  },
  template: `
    <div>
      <div class="text-xs text-gray-500 mb-2">
        For each update aiogram tries handlers top-to-bottom until one matches.
        <span class="text-gray-400">matched</span> = this handler fired;
        <span class="text-gray-400">skipped</span> = checked but its filters didn't pass (normal).
      </div>
      <label class="flex items-center gap-1 text-xs text-gray-400 mb-2 cursor-pointer">
        <input type="checkbox" v-model="onlyMatched" /> show only matched
      </label>
      <div class="space-y-1">
        <div v-if="!visible.length" class="text-gray-500 text-xs p-2">No routing records yet.</div>
        <div v-for="r in visible" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
          <div class="flex items-center gap-2 mb-1">
            <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
            <span
              class="px-1 rounded"
              :class="r.matched ? 'bg-green-800 text-green-200' : 'bg-gray-800 text-gray-500'"
            >{{ r.matched ? 'matched' : 'skipped' }}</span>
          </div>
          <route-path :path="r.router_path || []" :matched="r.matched" />
        </div>
      </div>
    </div>
  `,
};

const FiltersTab = {
  name: 'FiltersTab',
  props: { records: Array },
  setup(props) {
    const hideSkips = ref(false);
    const visible = computed(() =>
      [...props.records].reverse().filter(r => !hideSkips.value || r.result)
    );
    return { visible, hideSkips, fmtTs };
  },
  template: `
    <div>
      <div class="text-xs text-gray-500 mb-2">
        Each row is one filter check. <span class="text-green-400">match</span> = filter passed;
        <span class="text-gray-400">skip</span> = filter returned false, so the handler is skipped (normal, not an error).
      </div>
      <label class="flex items-center gap-1 text-xs text-gray-400 mb-2 cursor-pointer">
        <input type="checkbox" v-model="hideSkips" /> hide skipped
      </label>
      <div class="space-y-1">
        <div v-if="!visible.length" class="text-gray-500 text-xs p-2">No filter checks yet.</div>
        <div v-for="r in visible" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
          <div class="flex items-center gap-2">
            <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
            <span class="px-1 rounded" :class="r.result ? 'bg-green-800 text-green-200' : 'bg-gray-800 text-gray-500'">
              {{ r.result ? 'match' : 'skip' }}
            </span>
            <span class="flex-1 text-gray-200 truncate">{{ r.filter_repr }}</span>
          </div>
          <div v-if="r.handler" class="text-gray-500 mt-0.5">{{ r.handler.name }}</div>
          <div v-if="r.resolved" class="text-gray-400 mt-0.5">resolved: {{ JSON.stringify(r.resolved) }}</div>
        </div>
      </div>
    </div>
  `,
};

const MiddlewareTab = {
  name: 'MiddlewareTab',
  props: { records: Array },
  setup() { return { fmtTs, fmtMs }; },
  template: `
    <div class="space-y-1">
      <div v-for="r in [...records].reverse()" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
        <div class="flex items-center gap-2">
          <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
          <span class="text-gray-500 text-xs">#{{ r.order }}</span>
          <span class="px-1 rounded bg-gray-700 text-gray-300">{{ r.scope }}</span>
          <span class="flex-1 text-gray-200">{{ r.name }}</span>
          <span class="text-gray-500">{{ fmtMs(r.duration_ms) }}</span>
        </div>
        <div v-if="r.data_changes && r.data_changes.length" class="mt-1 text-gray-400">
          data changes: {{ r.data_changes.join(', ') }}
        </div>
      </div>
    </div>
  `,
};

const FsmTab = {
  name: 'FsmTab',
  components: { FsmDiffGroup, FsmTimeline },
  props: { records: Array },
  setup() {
    const view = ref('diagram');   // 'diagram' | 'list'
    return { view, fmtTs };
  },
  template: `
    <div>
      <div class="text-xs text-gray-500 mb-2">
        FSM state per user over time. Each node is a state, arrows are transitions;
        <span class="text-gray-400">∅</span> means "no state" (cleared). The List view also shows data changes.
      </div>
      <div class="flex gap-1 mb-3">
        <button
          class="px-2 py-1 text-xs rounded"
          :class="view === 'diagram' ? 'bg-blue-700 text-white' : 'bg-gray-800 text-gray-400'"
          @click="view = 'diagram'"
        >Diagram</button>
        <button
          class="px-2 py-1 text-xs rounded"
          :class="view === 'list' ? 'bg-blue-700 text-white' : 'bg-gray-800 text-gray-400'"
          @click="view = 'list'"
        >List</button>
      </div>

      <fsm-timeline v-if="view === 'diagram'" :records="records" />

      <div v-else class="space-y-1">
        <div v-for="r in [...records].reverse()" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
          <div class="flex items-center gap-2">
            <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
            <span class="px-1 rounded bg-purple-900 text-purple-200">{{ r.kind_of_change }}</span>
            <span v-if="r.user_id" class="text-gray-500">user:{{ r.user_id }}</span>
          </div>
          <div v-if="r.kind_of_change === 'state'" class="mt-1 text-gray-300">
            {{ r.old_state || 'null' }} → {{ r.new_state || 'null' }}
          </div>
          <fsm-diff-group v-if="r.kind_of_change === 'data' && r.data_diff" :diff="r.data_diff" />
        </div>
      </div>
    </div>
  `,
};

const DiTab = {
  name: 'DiTab',
  props: { records: Array },
  setup(props) {
    const visible = computed(() =>
      [...props.records].reverse().filter(r => !isInternalHandler(r.handler))
    );
    return { visible, fmtTs };
  },
  template: `
    <div class="space-y-1">
      <div v-if="!visible.length" class="text-gray-500 text-xs p-2">No DI records yet.</div>
      <div v-for="r in visible" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
        <div class="flex items-center gap-2">
          <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
          <span v-if="r.handler" class="text-gray-300">{{ r.handler.name }}</span>
        </div>
        <div class="mt-1 space-y-0.5">
          <div v-for="(source, param) in (r.injected || {})" :key="param" class="text-gray-400">
            <span class="text-cyan-400">{{ param }}</span>: {{ source }}
          </div>
          <div v-if="!Object.keys(r.injected || {}).length" class="text-gray-600">no injected params</div>
        </div>
      </div>
    </div>
  `,
};

const SqlTab = {
  name: 'SqlTab',
  props: { records: Array },
  setup() {
    const expanded = ref(null);
    const toggle = seq => { expanded.value = expanded.value === seq ? null : seq; };
    return { expanded, toggle, fmtTs, fmtMs };
  },
  template: `
    <div class="space-y-1">
      <div
        v-for="r in [...records].reverse()"
        :key="r.seq"
        class="border border-gray-800 rounded p-2 text-xs cursor-pointer"
        @click="toggle(r.seq)"
      >
        <div class="flex items-center gap-2">
          <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
          <span class="text-gray-500">{{ fmtMs(r.duration_ms) }}</span>
          <span v-if="r.rowcount != null" class="text-gray-500">{{ r.rowcount }} rows</span>
          <span class="flex-1 truncate text-gray-200">{{ r.statement }}</span>
        </div>
        <div v-if="expanded === r.seq" class="mt-1">
          <pre class="bg-gray-900 p-2 rounded overflow-auto max-h-32 leading-relaxed">{{ r.statement }}</pre>
          <div v-if="r.params_repr" class="mt-1 text-gray-500">params: {{ r.params_repr }}</div>
        </div>
      </div>
    </div>
  `,
};

const HttpTab = {
  name: 'HttpTab',
  props: { records: Array },
  setup() { return { fmtTs, fmtMs }; },
  template: `
    <div class="space-y-1">
      <div v-for="r in [...records].reverse()" :key="r.seq" class="border border-gray-800 rounded p-2 text-xs">
        <div class="flex items-center gap-2">
          <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
          <span
            class="px-1 rounded font-bold"
            :class="{
              'bg-blue-900 text-blue-200':  r.method === 'GET',
              'bg-green-900 text-green-200': r.method === 'POST',
              'bg-yellow-900 text-yellow-200': r.method === 'PUT' || r.method === 'PATCH',
              'bg-red-900 text-red-200': r.method === 'DELETE',
              'bg-gray-700 text-gray-300': !['GET','POST','PUT','PATCH','DELETE'].includes(r.method),
            }"
          >{{ r.method }}</span>
          <span v-if="r.status" class="px-1 rounded" :class="r.status < 400 ? 'text-green-400' : 'text-red-400'">
            {{ r.status }}
          </span>
          <span v-else class="text-red-400">err</span>
          <span class="flex-1 truncate text-gray-200">{{ r.url }}</span>
          <span class="text-gray-500">{{ fmtMs(r.duration_ms) }}</span>
          <span class="text-gray-600">{{ r.client }}</span>
        </div>
      </div>
    </div>
  `,
};

const ErrorsTab = {
  name: 'ErrorsTab',
  props: { records: Array },
  setup() {
    const expanded = ref(null);
    const toggle = seq => { expanded.value = expanded.value === seq ? null : seq; };
    return { expanded, toggle, fmtTs };
  },
  template: `
    <div class="space-y-1">
      <div
        v-for="r in [...records].reverse()"
        :key="r.seq"
        class="border border-red-900 rounded p-2 text-xs cursor-pointer hover:border-red-700"
        @click="toggle(r.seq)"
      >
        <div class="flex items-center gap-2">
          <span class="text-gray-400">{{ fmtTs(r.ts) }}</span>
          <span class="text-red-300 font-semibold">{{ r.exc_type }}</span>
          <span class="flex-1 truncate text-gray-300">{{ r.message }}</span>
          <span v-if="r.user_id" class="text-gray-500">user:{{ r.user_id }}</span>
        </div>
        <div v-if="expanded === r.seq" class="mt-2">
          <div v-if="r.handler" class="text-gray-500 mb-1">handler: {{ r.handler.id }}</div>
          <pre class="bg-gray-900 p-2 rounded overflow-auto max-h-48 text-red-300 leading-relaxed whitespace-pre-wrap">{{ r.traceback }}</pre>
        </div>
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// Diagram / aggregate tab components
// ---------------------------------------------------------------------------

const RouterTreeTab = {
  name: 'RouterTreeTab',
  components: { RouterNodeView },
  setup() {
    const tree = ref(null);
    const error = ref(null);
    async function load() {
      try {
        const res = await fetch('/api/router-tree');
        if (!res.ok) { error.value = `HTTP ${res.status}`; return; }
        tree.value = await res.json();
        error.value = null;
      } catch (e) {
        error.value = String(e);
      }
    }
    onMounted(load);
    return { tree, error, load };
  },
  template: `
    <div class="text-sm">
      <div class="flex items-center gap-2 mb-3">
        <button class="px-2 py-1 text-xs rounded bg-gray-800 text-gray-300 hover:bg-gray-700" @click="load">
          ⟳ refresh
        </button>
        <span class="text-xs text-gray-500">interactive: click a router to collapse/expand</span>
      </div>
      <div v-if="error" class="text-red-400 text-xs">Failed to load router tree: {{ error }}</div>
      <router-node-view v-else-if="tree" :node="tree" />
      <div v-else class="text-gray-500 text-xs">Loading…</div>
    </div>
  `,
};

const HeatmapTab = {
  name: 'HeatmapTab',
  props: { records: Array },
  setup(props) {
    const counts = computed(() => {
      const map = {};
      for (const r of props.records) {
        if (r.handler && r.matched && !isInternalHandler(r.handler)) {
          map[r.handler.id] = (map[r.handler.id] || 0) + 1;
        }
      }
      return Object.entries(map).sort((a, b) => b[1] - a[1]);
    });
    const max = computed(() => counts.value.reduce((m, [, c]) => Math.max(m, c), 0) || 1);
    return { counts, max };
  },
  template: `
    <div>
      <div v-if="!counts.length" class="text-gray-500 text-xs p-4">No routing data yet.</div>
      <div v-for="[id, count] in counts" :key="id" class="flex items-center gap-2 py-1 text-xs">
        <span class="text-gray-300 w-1/3 truncate">{{ id }}</span>
        <div class="flex-1 bg-gray-900 rounded h-4 overflow-hidden">
          <div
            class="h-4 rounded"
            :style="{
              width: (count / max * 100) + '%',
              background: 'hsl(' + Math.max(0, 120 - count * 6) + ', 70%, 40%)'
            }"
          ></div>
        </div>
        <span class="text-gray-400 w-8 text-right">{{ count }}</span>
      </div>
    </div>
  `,
};

const ProfilerTab = {
  name: 'ProfilerTab',
  setup() {
    const slow = ref([]);
    const heatmap = ref({});
    let timer = null;
    async function load() {
      try {
        const res = await fetch('/api/stats');
        if (!res.ok) return;
        const data = await res.json();
        slow.value = data.slow_handlers || [];
        heatmap.value = data.heatmap || {};
      } catch (_) { /* ignore */ }
    }
    onMounted(() => { load(); timer = setInterval(load, 3000); });
    onUnmounted(() => { if (timer) clearInterval(timer); });
    const max = computed(() => slow.value.reduce((m, [, p]) => Math.max(m, p), 0) || 1);
    return { slow, max, load };
  },
  template: `
    <div>
      <div class="text-xs text-gray-500 mb-2">
        Which handlers / middleware are slowest. Bars show p95 duration in ms
        (95% of calls were faster than this). Longer bar = slower.
      </div>
      <div class="flex items-center gap-2 mb-3">
        <button class="px-2 py-1 text-xs rounded bg-gray-800 text-gray-300 hover:bg-gray-700" @click="load">
          ⟳ refresh
        </button>
        <span class="text-xs text-gray-500">auto-refresh every 3s</span>
      </div>
      <div v-if="!slow.length" class="text-gray-500 text-xs p-2">No timing samples yet.</div>
      <div v-for="[name, p95] in slow" :key="name" class="flex items-center gap-2 py-1 text-xs">
        <span class="text-gray-300 w-1/3 truncate" :title="name">{{ name }}</span>
        <div class="flex-1 bg-gray-900 rounded h-4 overflow-hidden">
          <div class="h-4 rounded bg-orange-700" :style="{ width: (p95 / max * 100) + '%' }"></div>
        </div>
        <span class="text-gray-400 w-20 text-right">{{ p95.toFixed(1) }} ms</span>
      </div>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// Root App component
// ---------------------------------------------------------------------------

const App = {
  name: 'App',
  components: {
    UpdatesTab, RoutingTab, FiltersTab, MiddlewareTab, FsmTab, DiTab,
    SqlTab, HttpTab, ErrorsTab, RouterTreeTab, HeatmapTab, ProfilerTab,
  },
  setup() {
    const { records, connected } = useRecords(1000);
    const activeTab = ref('update');

    const tabComponents = {
      update:     'UpdatesTab',
      routertree: 'RouterTreeTab',
      routing:    'RoutingTab',
      filter:     'FiltersTab',
      middleware: 'MiddlewareTab',
      fsm:        'FsmTab',
      di:         'DiTab',
      sql:        'SqlTab',
      http:       'HttpTab',
      error:      'ErrorsTab',
      heatmap:    'HeatmapTab',
      profiler:   'ProfilerTab',
    };

    function tabRecords(id) {
      if (id === 'heatmap') return records['routing'] || [];
      return records[id] || [];
    }

    const isDiagram = id => DIAGRAM_IDS.has(id);

    return { records, connected, activeTab, TABS, tabComponents, tabRecords, isDiagram };
  },
  template: `
    <div class="flex flex-col min-h-screen">
      <header class="sticky top-0 z-10 bg-gray-900 border-b border-gray-800 px-3 py-2 flex items-center gap-2 overflow-x-auto">
        <span class="text-blue-400 font-bold shrink-0 mr-2">aiogram devtools</span>
        <span v-if="!connected" class="ml-auto shrink-0 flex items-center gap-1 text-xs text-yellow-400 animate-pulse">
          <span class="inline-block w-2 h-2 rounded-full bg-yellow-400"></span> disconnected
        </span>
        <span v-else class="ml-auto shrink-0 flex items-center gap-1 text-xs text-green-400">
          <span class="inline-block w-2 h-2 rounded-full bg-green-400"></span> live
        </span>
      </header>

      <nav class="bg-gray-900 border-b border-gray-800 px-3 flex gap-1 overflow-x-auto">
        <button
          v-for="tab in TABS"
          :key="tab.id"
          class="px-3 py-1.5 text-xs rounded-t transition-colors"
          :class="activeTab === tab.id ? 'text-white border-b-2 border-blue-400' : 'text-gray-400 hover:text-gray-200'"
          @click="activeTab = tab.id"
        >
          {{ tab.label }}
          <span v-if="!isDiagram(tab.id) && records[tab.id] && records[tab.id].length" class="ml-1 text-gray-500">
            {{ records[tab.id].length }}
          </span>
        </button>
      </nav>

      <main class="flex-1 overflow-y-auto p-3">
        <component :is="tabComponents[activeTab]" :records="tabRecords(activeTab)" />
      </main>
    </div>
  `,
};

// ---------------------------------------------------------------------------
// Mount
// ---------------------------------------------------------------------------

const app = createApp(App);
app.component('RouterNodeView', RouterNodeView);
app.mount('#app');
