<template>
  <div class="proot-select">
    <input
      v-model="search"
      type="search"
      class="proot-search"
      placeholder="Search proot-apps…"
      aria-label="Search proot-apps"
    />
    <div v-if="categories.length > 1" class="cats" role="group" aria-label="Category">
      <button type="button" class="cat" :class="{ on: !category }" :aria-pressed="!category" @click="category = ''">All</button>
      <button
        v-for="c in categories"
        :key="c"
        type="button"
        class="cat"
        :class="{ on: category === c }"
        :aria-pressed="category === c"
        @click="category = category === c ? '' : c"
      >{{ categoryLabel(c) }}</button>
    </div>
    <!-- Cards like the launch wizard's image gallery: icon, name, category,
         what the app is, and its GitHub repo when upstream builds it from one. -->
    <div class="proot-list" role="group" aria-label="proot-apps">
      <label
        v-for="app in filtered"
        :key="app"
        class="proot-item"
        :class="{ selected: selectedSet.has(app), installed: installedSet.has(app) }"
      >
        <input
          type="checkbox"
          :checked="selectedSet.has(app) || installedSet.has(app)"
          :disabled="installedSet.has(app)"
          :aria-label="nameOf(app)"
          @change="toggle(app)"
        />
        <span class="card-logo"><AppIcon :src="meta[app]?.icon_url" :size="30" /></span>
        <span class="card-body">
          <span class="card-name">{{ nameOf(app) }}</span>
          <span class="card-sub">
            <span class="card-id">{{ app }}</span>
            <span v-if="meta[app]?.category" class="card-cat">{{ categoryLabel(meta[app]?.category ?? '') }}</span>
            <span v-if="installedSet.has(app)" class="card-installed">installed</span>
          </span>
          <span v-if="meta[app]?.description" class="card-desc" :title="meta[app]?.description ?? ''">{{ meta[app]?.description }}</span>
          <a
            v-if="meta[app]?.repo_url"
            class="card-repo"
            :href="meta[app]?.repo_url ?? ''"
            target="_blank"
            rel="noopener noreferrer"
            :title="`Open ${repoPath(meta[app]?.repo_url ?? '')} on GitHub`"
            @click.stop
          ><Github :size="11" />{{ repoPath(meta[app]?.repo_url ?? '') }}</a>
        </span>
      </label>
      <p v-if="!apps.length && loadError" class="proot-note">Catalog unavailable — proot-apps cannot be selected.</p>
      <LoadingSpinner v-else-if="!apps.length" block :size="16" />
      <p v-else-if="!filtered.length" class="proot-note">No apps match “{{ search }}”.</p>
    </div>
    <p v-if="selected.length" class="proot-count">
      {{ selected.length }} selected: {{ selected.map(nameOf).join(', ') }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { Github } from 'lucide-vue-next'
import { prootApi } from '@/api/proot'
import AppIcon from './AppIcon.vue'
import LoadingSpinner from './LoadingSpinner.vue'
import type { ProotAppMeta } from '@/types'

// Selected app names. Bound with v-model from the parent form.
const selected = defineModel<string[]>({ default: () => [] })
// Apps already in the workspace: shown ticked and not selectable again.
const props = withDefaults(defineProps<{ installed?: string[] }>(), { installed: () => [] })

const apps = ref<string[]>([])
const meta = ref<Record<string, ProotAppMeta>>({})
const search = ref('')
const category = ref('')
const loadError = ref(false)

const selectedSet = computed(() => new Set(selected.value))
const installedSet = computed(() => new Set(props.installed))

const categories = computed(() =>
  [...new Set(apps.value.map(a => meta.value[a]?.category).filter((c): c is string => !!c))].sort(),
)

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return apps.value.filter(a => {
    const m = meta.value[a]
    if (category.value && m?.category !== category.value) return false
    if (!q) return true
    return [a, m?.full_name, m?.description, m?.category].some(s => (s ?? '').toLowerCase().includes(q))
  })
})

function nameOf(app: string) {
  return meta.value[app]?.full_name || app
}

// Upstream's categories are freedesktop names; spell out the run-together one.
const CATEGORY_LABELS: Record<string, string> = { AudioVideo: 'Audio & video' }
function categoryLabel(c: string) {
  return CATEGORY_LABELS[c] ?? c
}

/** "owner/repo" from a GitHub URL. */
function repoPath(url: string) {
  return url.replace(/^https:\/\/github\.com\//, '')
}

function toggle(app: string) {
  if (installedSet.value.has(app)) return
  selected.value = selectedSet.value.has(app)
    ? selected.value.filter(a => a !== app)
    : [...selected.value, app]
}

onMounted(async () => {
  try {
    const res = await prootApi.list()
    apps.value = res.apps
    meta.value = res.meta ?? {}
  } catch {
    loadError.value = true
  }
})
</script>

<style scoped>
.proot-select { display: flex; flex-direction: column; gap: 8px; }
.proot-search { width: 100%; }

.cats { display: flex; gap: 6px; flex-wrap: wrap; }
.cat {
  background: none; border: 1px solid var(--border); color: var(--text-muted);
  border-radius: 999px; padding: 3px 12px; font-size: 11px; cursor: pointer; transition: all 0.15s;
}
.cat:hover { color: var(--text); }
.cat.on { border-color: var(--accent); color: var(--accent); }

.proot-list {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 10px; max-height: 340px; overflow-y: auto; padding: 2px;
}
.proot-list > .proot-note, .proot-list > :deep([role="status"]) { grid-column: 1 / -1; }

.proot-item {
  position: relative;
  display: flex; gap: 10px; align-items: flex-start; text-align: left;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 10px 30px 10px 10px; cursor: pointer; transition: all 0.15s; min-width: 0;
  /* Undo the global form-label look (uppercase mono): this label is a card. */
  margin: 0; font-family: inherit; font-size: inherit; letter-spacing: normal; text-transform: none;
}
.proot-item:hover { border-color: var(--accent); }
.proot-item.selected { border-color: var(--accent); box-shadow: var(--glow-sm); }
.proot-item.installed { cursor: default; opacity: 0.6; }
.proot-item.installed:hover { border-color: var(--border); }
.proot-item:has(input:focus-visible) { outline: 1px solid var(--accent); outline-offset: 1px; }
/* Reset the global `input { width: 100% }`: a small accent tick in the corner. */
.proot-item input {
  position: absolute; top: 8px; right: 8px;
  width: 15px; height: 15px; margin: 0; padding: 0;
  cursor: pointer; accent-color: var(--accent);
}
.proot-item.installed input { cursor: default; }

.card-logo {
  width: 36px; height: 36px; flex: none; border-radius: 8px; overflow: hidden;
  display: inline-flex; align-items: center; justify-content: center;
  background: rgba(255, 255, 255, 0.04);
}
.card-body { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.card-name {
  font-size: 13px; color: var(--text); line-height: 1.3;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.card-sub { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; }
.card-id { font-family: var(--font-mono); font-size: 11px; color: var(--text-faint); }
.card-cat { font-size: 10px; letter-spacing: 1px; text-transform: uppercase; color: var(--accent); }
.card-installed { font-size: 10px; letter-spacing: 1px; text-transform: uppercase; color: var(--green); }
.card-desc {
  font-size: 11px; color: var(--text-muted); line-height: 1.4;
  display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.card-repo {
  display: inline-flex; align-items: center; gap: 4px; width: fit-content; max-width: 100%;
  font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); text-decoration: none;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.card-repo svg { flex-shrink: 0; }
.card-repo:hover { color: var(--accent); }

.proot-note { font-size: 11px; color: var(--text-muted); margin: 4px 6px; }
.proot-count { font-size: 11px; color: var(--accent); margin: 0; word-break: break-word; }
</style>
