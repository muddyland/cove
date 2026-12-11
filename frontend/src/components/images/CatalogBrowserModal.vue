<template>
  <BaseModal :modelValue="modelValue" title="Browse catalog" width="1000px" @update:modelValue="emit('update:modelValue', $event)">
    <div class="catalog-browser">
      <div class="b-head">
        <span class="b-sync" :class="{ running: status?.running }">
          <Loader v-if="status?.running" :size="12" class="spin" />
          {{ syncSummary(status, now) }}
          <template v-if="status && entries.length"> · {{ entries.length }} images upstream</template>
        </span>
        <span v-if="lastError" class="b-error" :title="lastError">Last sync failed: {{ lastError }}</span>
        <span class="spacer" />
        <NeonButton
          variant="secondary"
          :loading="syncing || !!status?.running"
          title="Re-read the LinuxServer catalog now"
          @click="syncNow"
        ><RefreshCw :size="13" /> Sync now</NeonButton>
      </div>

      <div class="b-controls">
        <input v-model="search" type="search" class="b-search" placeholder="Search name, description, category…" aria-label="Search the catalog" />
        <div class="tabs" role="tablist" aria-label="Type">
          <button
            v-for="t in TYPES"
            :key="t.value"
            type="button"
            role="tab"
            class="tab"
            :class="{ on: type === t.value }"
            :aria-selected="type === t.value"
            :title="t.title"
            @click="type = t.value"
          >{{ t.label }} <span class="count">{{ typeCounts[t.value] }}</span></button>
        </div>
        <label class="check" title="Include entries you hid or deleted; unhide them to add them again">
          <input v-model="showHidden" type="checkbox" /> Show hidden ({{ hiddenCount }})
        </label>
        <label class="check" title="Only images that aren't in Admin → Images yet">
          <input v-model="notAddedOnly" type="checkbox" /> Not added only
        </label>
      </div>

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
        >{{ c }}</button>
      </div>

      <LoadingSpinner v-if="loading && !entries.length" block />
      <div v-else-if="loadError && !entries.length" class="b-empty">
        Could not load the catalog: {{ loadError }}
        <NeonButton variant="secondary" @click="load">Retry</NeonButton>
      </div>
      <div v-else-if="!entries.length" class="b-empty">The catalog is empty. Run <em>Sync now</em> to discover images from LinuxServer.io.</div>
      <div v-else-if="!cards.length" class="b-empty">No images match these filters.</div>
      <div v-else class="b-grid" role="list" aria-label="Catalog images">
        <div
          v-for="card in cards"
          :key="card.id"
          class="c-card"
          role="listitem"
          :data-key="card.id"
          :class="{ selected: cardSelectedCount(card) > 0, hidden: card.variants.every(e => e.hidden), added: !card.grouped && card.lead.image_id !== null }"
        >
          <input
            type="checkbox"
            class="c-check"
            :checked="cardAllSelected(card)"
            :indeterminate.prop="cardSelectedCount(card) > 0 && !cardAllSelected(card)"
            :disabled="!addable(card).length"
            :aria-label="card.grouped ? `Select all ${card.name} variants` : `Select ${card.name}`"
            :title="addable(card).length ? (card.grouped ? 'Select every variant not added yet' : 'Select for Add selected') : 'Already in Admin → Images'"
            @change="toggleCard(card)"
          />
          <div class="c-top">
            <span class="c-logo"><AppIcon :src="card.lead.logo_url" :size="36" /></span>
            <span class="c-id">
              <span class="c-name" :title="card.name">{{ card.name }}</span>
              <span class="c-sub">
                <span class="c-type" :class="card.lead.image_type"><component :is="typeIcon(card.lead.image_type)" :size="11" />{{ card.lead.image_type }}</span>
                <span v-if="card.lead.category.length" class="c-cat" :title="card.lead.category.join(', ')">{{ card.lead.category.join(' · ') }}</span>
              </span>
            </span>
          </div>
          <div class="c-badges">
            <span v-if="card.variants.some(e => e.is_new)" class="badge new" title="First seen upstream since the last baseline sync">New</span>
            <span v-if="card.variants.some(e => e.featured)" class="badge featured" title="Part of Cove's curated default set"><Star :size="10" /> Featured</span>
            <span v-if="card.lead.status === 'deprecated'" class="badge warn" title="LinuxServer.io deprecated this image; it gets no more updates">Deprecated</span>
            <span v-if="card.lead.status === 'removed'" class="badge danger" title="No longer in the LinuxServer.io catalog">Removed</span>
            <template v-if="card.grouped">
              <span v-if="addedCount(card)" class="badge in" :title="`${addedCount(card)} of these variants are in Admin → Images`">{{ addedCount(card) }} in catalog</span>
              <span v-if="hiddenIn(card)" class="badge muted" :title="`${hiddenIn(card)} variants are hidden`"><EyeOff :size="10" /> {{ hiddenIn(card) }} hidden</span>
            </template>
            <template v-else>
              <span v-if="card.lead.image_id !== null" class="badge in" :class="{ off: !card.lead.image_enabled }" :title="card.lead.image_enabled ? 'In Admin → Images, enabled' : 'In Admin → Images, disabled'">
                In catalog · {{ card.lead.image_enabled ? 'enabled' : 'disabled' }}
              </span>
              <span v-if="card.lead.hidden" class="badge muted" title="Hidden: sync won't add it; unhide or add it to bring it back"><EyeOff :size="10" /> Hidden</span>
            </template>
          </div>
          <p v-if="card.lead.description" class="c-desc" :title="card.lead.description">{{ card.lead.description }}</p>

          <div v-if="card.grouped" class="variants" role="group" :aria-label="`${card.name} variants`">
            <button
              v-for="v in card.variants"
              :key="v.key"
              type="button"
              class="variant"
              :class="{ on: selected.has(v.key), added: v.image_id !== null, off: v.image_id !== null && !v.image_enabled, hid: v.hidden, new: v.is_new }"
              :aria-pressed="selected.has(v.key)"
              :disabled="v.image_id !== null"
              :title="variantTitle(v)"
              @click="toggleKey(v.key)"
            >{{ v.tag_desc || v.tag }}</button>
          </div>

          <div class="c-meta">
            <span v-for="a in card.lead.architectures" :key="a" class="arch">{{ a }}</span>
            <span class="spacer" />
            <a
              v-if="card.lead.project_url"
              class="c-link"
              :href="card.lead.project_url"
              target="_blank"
              rel="noopener noreferrer"
              :title="`Open the ${card.name} project site`"
            ><ExternalLink :size="11" /> Project</a>
            <a
              v-if="card.lead.github_url"
              class="c-link"
              :href="card.lead.github_url"
              target="_blank"
              rel="noopener noreferrer"
              :title="`Open ${repoPath(card.lead.github_url)} on GitHub`"
            ><Github :size="11" /> {{ repoPath(card.lead.github_url) }}</a>
          </div>

          <div v-if="!card.grouped && card.lead.image_id !== null" class="c-added" :title="addTitle(card, true)">
            <Check :size="13" /> Added · {{ card.lead.image_enabled ? 'enabled' : 'disabled' }}
          </div>
          <div v-else class="c-actions">
            <NeonButton
              variant="primary"
              :disabled="!actionKeys(card).add.length || busy"
              :title="addTitle(card, true)"
              @click="add(actionKeys(card).add, true)"
            ><Plus :size="12" /> {{ card.grouped ? `Add (${actionKeys(card).add.length})` : 'Add' }}</NeonButton>
            <NeonButton
              variant="secondary"
              :disabled="!actionKeys(card).add.length || busy"
              :title="addTitle(card, false)"
              @click="add(actionKeys(card).add, false)"
            >Add disabled</NeonButton>
            <NeonButton
              variant="ghost"
              :disabled="!actionKeys(card).hide.length || busy"
              :aria-label="hideLabel(card)"
              :title="hideTitle(card)"
              @click="setHidden(actionKeys(card).hide, !allHidden(actionKeys(card).hide))"
            ><component :is="allHidden(actionKeys(card).hide) ? Eye : EyeOff" :size="13" /></NeonButton>
          </div>
        </div>
      </div>

      <div class="b-foot">
        <span class="b-count">{{ selected.size ? `${selected.size} selected` : 'Tick images to add several at once' }}</span>
        <button v-if="selected.size" type="button" class="link-btn" title="Clear the selection" @click="selected = new Set()">Clear</button>
        <span class="spacer" />
        <NeonButton variant="secondary" :disabled="!selected.size || busy" title="Add the selected images, disabled (users don't see them yet)" @click="add([...selected], false)">Add selected disabled</NeonButton>
        <NeonButton variant="primary" :disabled="!selected.size || busy" :loading="busy" title="Add the selected images, enabled" @click="add([...selected], true)">
          <Plus :size="13" /> Add selected ({{ selected.size }})
        </NeonButton>
      </div>
    </div>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Check, ExternalLink, Eye, EyeOff, Github, Loader, Plus, RefreshCw, Star } from 'lucide-vue-next'
import BaseModal from '@/components/BaseModal.vue'
import NeonButton from '@/components/NeonButton.vue'
import LoadingSpinner from '@/components/LoadingSpinner.vue'
import AppIcon from '@/components/AppIcon.vue'
import { imagesApi } from '@/api/images'
import { useUiStore } from '@/stores/ui'
import { groupName, isConflict, repoPath, syncResultText, syncSummary, typeIcon } from './catalog'
import type { CatalogAddResult, CatalogEntry, SyncStatus } from '@/types'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  /** Images were added: the parent refreshes its table. */
  (e: 'added', result: CatalogAddResult): void
  /** A sync ran from here, or entries were hidden/unhidden. */
  (e: 'changed'): void
  (e: 'status', status: SyncStatus): void
}>()

type TypeFilter = 'all' | 'desktop' | 'app' | 'browser'
const TYPES: { value: TypeFilter; label: string; title: string }[] = [
  { value: 'all', label: 'All', title: 'Every type' },
  { value: 'desktop', label: 'Desktop', title: 'Whole desktops (each tag is a variant)' },
  { value: 'app', label: 'App', title: 'Single GUI apps' },
  { value: 'browser', label: 'Browser', title: 'Web browsers' },
]

interface Card {
  id: string
  name: string
  grouped: boolean
  lead: CatalogEntry
  /** The variants that pass the filters (one for an ungrouped card). */
  variants: CatalogEntry[]
}

const ui = useUiStore()
const entries = ref<CatalogEntry[]>([])
const status = ref<SyncStatus | null>(null)
const loading = ref(false)
const loadError = ref('')
const syncing = ref(false)
const busy = ref(false)
const search = ref('')
const type = ref<TypeFilter>('all')
const category = ref('')
const showHidden = ref(false)
const notAddedOnly = ref(false)
const selected = ref<Set<string>>(new Set())
const now = ref(Date.now())
let statusTimer: ReturnType<typeof setInterval> | null = null

const lastError = computed(() => {
  const r = status.value?.last_result
  return r && !r.ok ? (r.error || 'unknown error') : ''
})
const hiddenCount = computed(() => entries.value.filter(e => e.hidden).length)

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await imagesApi.catalog()
    entries.value = res.entries
    status.value = res.sync
    now.value = Date.now()
    emit('status', res.sync)
    // Drop selections that can't be added any more.
    const addableKeys = new Set(res.entries.filter(e => e.image_id === null).map(e => e.key))
    selected.value = new Set([...selected.value].filter(k => addableKeys.has(k)))
    watchRunning()
  } catch (e: any) {
    loadError.value = e?.message || 'Request failed'
  } finally {
    loading.value = false
  }
}

watch(() => props.modelValue, open => {
  if (open) load()
  else stopStatusPoll()
}, { immediate: true })
onUnmounted(stopStatusPoll)

// While a sync runs (started here, by the schedule, or elsewhere), poll its
// status and reload the catalog when it's done.
function watchRunning() {
  if (status.value?.running && !statusTimer) {
    statusTimer = setInterval(async () => {
      try {
        const s = await imagesApi.syncStatus()
        status.value = s
        emit('status', s)
        if (!s.running) {
          stopStatusPoll()
          await load()
          emit('changed')
        }
      } catch { /* keep polling */ }
    }, 3000)
  }
}
function stopStatusPoll() {
  if (statusTimer) { clearInterval(statusTimer); statusTimer = null }
}

async function syncNow() {
  syncing.value = true
  try {
    const result = await imagesApi.sync()
    ui.toast(syncResultText(result), result.ok ? 'success' : 'error')
    await load()
    emit('changed')
  } catch (e: any) {
    if (isConflict(e)) {
      ui.toast('A sync is already running', 'info')
      if (status.value) status.value = { ...status.value, running: true }
      watchRunning()
    } else {
      ui.toast(e?.message || 'Sync failed', 'error')
    }
  } finally {
    syncing.value = false
  }
}

// ── Filtering and grouping ────────────────────────────────────────────────
function passes(e: CatalogEntry, ignoreType = false): boolean {
  if (e.hidden && !showHidden.value) return false
  if (notAddedOnly.value && e.image_id !== null) return false
  if (!ignoreType && type.value !== 'all' && e.image_type !== type.value) return false
  if (category.value && !e.category.includes(category.value)) return false
  const q = search.value.trim().toLowerCase()
  if (!q) return true
  return [e.name, e.base_name, e.tag, e.tag_desc, e.description, e.key, ...e.category]
    .some(s => (s ?? '').toLowerCase().includes(q))
}

// Entries sharing a base image (webtop, kali-linux: one entry per tag) become
// one card whose tags are selectable variants.
const groups = computed(() => {
  const by = new Map<string, CatalogEntry[]>()
  for (const e of entries.value) {
    const list = by.get(e.base_name) ?? []
    list.push(e)
    by.set(e.base_name, list)
  }
  return by
})

function buildCards(ignoreType: boolean): Card[] {
  const out: Card[] = []
  for (const [base, all] of groups.value) {
    const variants = all.filter(e => passes(e, ignoreType))
    if (!variants.length) continue
    if (all.length > 1) {
      out.push({ id: base, name: groupName(base, all.map(e => e.name)), grouped: true, lead: variants[0], variants })
    } else {
      out.push({ id: all[0].key, name: all[0].name, grouped: false, lead: all[0], variants })
    }
  }
  const rank = (c: Card) => (c.variants.some(e => e.is_new) ? 0 : c.variants.some(e => e.featured) ? 1 : 2)
  return out.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
}

const cards = computed(() => buildCards(false))
const typeCounts = computed<Record<TypeFilter, number>>(() => {
  const all = buildCards(true)
  return {
    all: all.length,
    desktop: all.filter(c => c.lead.image_type === 'desktop').length,
    app: all.filter(c => c.lead.image_type === 'app').length,
    browser: all.filter(c => c.lead.image_type === 'browser').length,
  }
})
const categories = computed(() => {
  const set = new Set<string>()
  for (const e of entries.value) {
    if (e.hidden && !showHidden.value) continue
    e.category.forEach(c => set.add(c))
  }
  return [...set].sort((a, b) => a.localeCompare(b))
})

// ── Selection ─────────────────────────────────────────────────────────────
function addable(card: Card) {
  return card.variants.filter(e => e.image_id === null)
}
function cardSelectedCount(card: Card) {
  return card.variants.filter(e => selected.value.has(e.key)).length
}
function cardAllSelected(card: Card) {
  const a = addable(card)
  return a.length > 0 && a.every(e => selected.value.has(e.key))
}
function toggleKey(key: string) {
  const next = new Set(selected.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  selected.value = next
}
function toggleCard(card: Card) {
  const next = new Set(selected.value)
  const all = cardAllSelected(card)
  for (const e of addable(card)) {
    if (all) next.delete(e.key)
    else next.add(e.key)
  }
  selected.value = next
}
function addedCount(card: Card) {
  return card.variants.filter(e => e.image_id !== null).length
}
function hiddenIn(card: Card) {
  return card.variants.filter(e => e.hidden).length
}

/** Keys the card's buttons act on: the card's entry, or its selected variants. */
function actionKeys(card: Card): { add: string[]; hide: string[] } {
  const pool = card.grouped ? card.variants.filter(e => selected.value.has(e.key)) : card.variants
  const notAdded = pool.filter(e => e.image_id === null)
  return { add: notAdded.map(e => e.key), hide: notAdded.map(e => e.key) }
}
function allHidden(keys: string[]) {
  return keys.length > 0 && keys.every(k => entries.value.find(e => e.key === k)?.hidden)
}
function addTitle(card: Card, enabled: boolean): string {
  if (!card.grouped && card.lead.image_id !== null) return 'Already in Admin → Images'
  if (card.grouped && !actionKeys(card).add.length) return 'Pick one or more variants first'
  return enabled ? 'Add to Admin → Images, enabled for users' : 'Add to Admin → Images, disabled (users don’t see it yet)'
}
function hideLabel(card: Card): string {
  return `${allHidden(actionKeys(card).hide) ? 'Unhide' : 'Hide'} ${card.name}`
}
function hideTitle(card: Card): string {
  if (!card.grouped && card.lead.image_id !== null) return 'In Admin → Images: delete it there to hide it'
  if (card.grouped && !actionKeys(card).hide.length) return 'Pick one or more variants first'
  return allHidden(actionKeys(card).hide)
    ? 'Unhide: sync may add it again (per the auto-add setting)'
    : 'Hide: sync never adds it, and it is left out of this list unless “Show hidden” is on'
}
function variantTitle(v: CatalogEntry): string {
  const bits = [v.key]
  if (v.image_id !== null) bits.push(v.image_enabled ? 'in Admin → Images (enabled)' : 'in Admin → Images (disabled)')
  if (v.hidden) bits.push('hidden')
  if (v.is_new) bits.push('new')
  if (v.status !== 'available') bits.push(v.status)
  return bits.join(' · ')
}

// ── Actions ───────────────────────────────────────────────────────────────
async function add(keys: string[], enabled: boolean) {
  if (!keys.length) return
  busy.value = true
  try {
    const res = await imagesApi.catalogAdd(keys, enabled)
    const n = res.added.length
    if (n) ui.toast(`Added ${n} image${n === 1 ? '' : 's'}${enabled ? '' : ' (disabled)'}`, 'success')
    if (res.skipped.length) {
      ui.toast(`Skipped ${res.skipped.length}: ${res.skipped.map(s => `${s.key} (${s.reason})`).join(', ')}`, 'error')
    }
    const next = new Set(selected.value)
    keys.forEach(k => next.delete(k))
    selected.value = next
    emit('added', res)
    await load()
  } catch (e: any) {
    ui.toast(e?.message || 'Could not add', 'error')
  } finally {
    busy.value = false
  }
}

async function setHidden(keys: string[], hidden: boolean) {
  if (!keys.length) return
  busy.value = true
  try {
    await imagesApi.catalogHide(keys, hidden)
    ui.toast(hidden ? `Hidden ${keys.length} — sync won't add ${keys.length === 1 ? 'it' : 'them'}` : `Unhidden ${keys.length}`, 'success')
    if (hidden) {
      const next = new Set(selected.value)
      keys.forEach(k => next.delete(k))
      selected.value = next
    }
    await load()
    emit('changed')
  } catch (e: any) {
    ui.toast(e?.message || 'Could not update', 'error')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.catalog-browser { display: flex; flex-direction: column; gap: 12px; min-height: 0; }
.spacer { flex: 1; }
.b-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.b-sync { display: inline-flex; align-items: center; gap: 6px; font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); }
.b-sync.running { color: var(--accent); }
.b-error { font-size: 12px; color: var(--red); max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.b-controls { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.b-search { flex: 1 1 240px; width: auto; min-width: 200px; }
.tabs { display: flex; border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden; }
.tab {
  background: none; border: none; border-left: 1px solid var(--border); color: var(--text-muted);
  font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.8px; text-transform: uppercase;
  padding: 6px 10px; cursor: pointer; transition: all 0.15s;
}
.tab:first-child { border-left: none; }
.tab:hover { color: var(--text); }
.tab.on { color: var(--accent); background: var(--accent-dim); }
.tab .count { color: var(--text-faint); margin-left: 2px; }
.tab.on .count { color: var(--accent); }
/* Checkbox labels: undo the global uppercase mono form-label look. */
.check {
  display: inline-flex; align-items: center; gap: 6px; cursor: pointer; white-space: nowrap;
  margin: 0; font-family: inherit; font-size: 12px; letter-spacing: normal; text-transform: none; color: var(--text-muted);
}
.check input { width: 14px; height: 14px; margin: 0; padding: 0; }

.cats { display: flex; gap: 6px; flex-wrap: wrap; max-height: 64px; overflow-y: auto; }
.cat {
  background: none; border: 1px solid var(--border); color: var(--text-muted);
  border-radius: 999px; padding: 2px 10px; font-size: 11px; cursor: pointer; transition: all 0.15s;
}
.cat:hover { color: var(--text); }
.cat.on { border-color: var(--accent); color: var(--accent); }

.b-empty { display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 40px 12px; color: var(--text-muted); font-size: 13px; text-align: center; }
.b-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
  gap: 10px; max-height: min(56vh, 620px); overflow-y: auto; padding: 2px;
}
.c-card {
  position: relative; display: flex; flex-direction: column; gap: 6px; min-width: 0;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 10px; transition: border-color 0.15s, box-shadow 0.15s;
}
.c-card:hover { border-color: var(--accent); }
.c-card.selected { border-color: var(--accent); box-shadow: var(--glow-sm); }
.c-card.hidden { opacity: 0.6; }
.c-check {
  position: absolute; top: 8px; right: 8px; width: 15px; height: 15px; margin: 0; padding: 0;
  cursor: pointer; accent-color: var(--accent);
}
.c-check:disabled { cursor: default; opacity: 0.4; }
.c-top { display: flex; gap: 10px; align-items: flex-start; padding-right: 22px; min-width: 0; }
.c-logo {
  width: 36px; height: 36px; flex: none; border-radius: 8px; overflow: hidden;
  display: inline-flex; align-items: center; justify-content: center; background: rgba(255, 255, 255, 0.04);
}
.c-id { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.c-name { font-size: 13px; color: var(--text); line-height: 1.3; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.c-sub { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; min-width: 0; }
.c-type {
  display: inline-flex; align-items: center; gap: 4px; flex: none; white-space: nowrap;
  font-size: 11px; letter-spacing: 1px; text-transform: uppercase; color: var(--text-muted);
}
.c-type.desktop { color: var(--accent); }
.c-type.app { color: #7fe081; }
.c-type.browser { color: var(--accent-2); }
.c-cat {
  font-size: 10px; letter-spacing: 1px; text-transform: uppercase; color: var(--text-muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
}
.c-badges { display: flex; flex-wrap: wrap; gap: 4px; min-height: 0; }
.c-badges:empty { display: none; }
.badge {
  display: inline-flex; align-items: center; gap: 3px;
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.8px; text-transform: uppercase;
  border: 1px solid var(--border); border-radius: 999px; padding: 0 7px; color: var(--text-muted);
}
.badge.new { color: var(--accent); border-color: rgba(0, 245, 255, 0.45); }
.badge.featured { color: var(--amber); border-color: rgba(255, 170, 0, 0.4); }
.badge.warn { color: var(--amber); border-color: rgba(255, 170, 0, 0.4); }
.badge.danger { color: var(--red); border-color: rgba(255, 32, 85, 0.45); }
.badge.in { color: var(--green); border-color: rgba(0, 255, 157, 0.4); }
.badge.in.off { color: var(--text-muted); border-color: var(--border); }
.c-desc {
  margin: 0; font-size: 11px; color: var(--text-muted); line-height: 1.4;
  display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.variants { display: flex; flex-wrap: wrap; gap: 4px; max-height: 92px; overflow-y: auto; }
.variant {
  background: none; border: 1px solid var(--border); border-radius: var(--radius-sm);
  color: var(--text-muted); font-size: 11px; padding: 1px 7px; cursor: pointer; transition: all 0.15s;
}
.variant:hover:not(:disabled) { color: var(--text); border-color: var(--accent); }
.variant.on { color: var(--accent); border-color: var(--accent); background: var(--accent-dim); }
.variant.added { color: var(--green); border-color: rgba(0, 255, 157, 0.35); cursor: default; }
.variant.added.off { color: var(--text-muted); border-style: dashed; }
.variant.hid { opacity: 0.55; text-decoration: line-through; }
.variant.new:not(.added)::after { content: '•'; color: var(--accent); margin-left: 3px; }
.c-meta { display: flex; align-items: center; gap: 4px 6px; flex-wrap: wrap; margin-top: auto; min-width: 0; }
.arch {
  font-family: var(--font-mono); font-size: 10px; color: var(--text-muted);
  background: rgba(255, 255, 255, 0.04); border-radius: var(--radius-sm); padding: 0 5px;
}
.c-link {
  display: inline-flex; align-items: center; gap: 3px; max-width: 100%;
  font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.c-link svg { flex-shrink: 0; }
.c-link:hover { color: var(--accent); }
/* Proportional row: Add · Add disabled · hide icon. */
.c-actions { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 36px; gap: 6px; }
/* Already added: a status line in place of the actions (same height as the row). */
.c-added {
  display: flex; align-items: center; justify-content: center; gap: 6px; min-height: 28px;
  font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.6px; text-transform: uppercase;
  color: var(--green); border: 1px dashed color-mix(in srgb, var(--green) 35%, var(--border));
  border-radius: var(--radius-sm);
}
.c-actions :deep(.btn) { padding: 5px 6px; font-size: 11px; letter-spacing: 0.6px; min-width: 0; }
.b-foot {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  border-top: 1px solid var(--border); padding-top: 10px;
}
.b-count { font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); }
.link-btn { background: none; border: none; color: var(--accent); font-size: 12px; cursor: pointer; padding: 0; }
.spin { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
