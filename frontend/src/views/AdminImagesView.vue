<template>
  <AppShell>
    <div class="page-header">
      <h2>// IMAGE REGISTRY</h2>
      <div class="header-actions">
        <select
          v-if="zones.hasRemote"
          v-model.number="zoneId"
          class="zone-select"
          aria-label="Zone"
          title="Download state, update checks and pulls apply to this zone"
          @change="onZoneChange"
        >
          <option v-for="z in zones.items" :key="z.id" :value="z.id">{{ z.name }}</option>
        </select>
        <NeonButton variant="secondary" class="browse-btn" title="Browse the LinuxServer.io catalog and add images" @click="openBrowse">
          <Library :size="14" /> Browse catalog
          <span v-if="syncStatus?.new_count" class="new-badge" :title="`${syncStatus.new_count} new upstream images not added yet`">{{ syncStatus.new_count }}</span>
        </NeonButton>
        <NeonButton
          variant="secondary"
          :loading="syncing || !!syncStatus?.running"
          title="Re-read the LinuxServer catalog now and refresh the images you have"
          @click="handleSync"
        ><RefreshCw :size="14" /> Sync now</NeonButton>
        <NeonButton variant="secondary" class="icon-btn" aria-label="Catalog settings" title="Catalog settings: sync schedule, auto-add, reset to upstream" @click="showSettings = true">
          <Settings :size="14" />
        </NeonButton>
        <NeonButton variant="primary" title="Add an image that isn't in the catalog" @click="openAdd"><Plus :size="14" /> Add custom image</NeonButton>
      </div>
    </div>

    <div v-if="syncStatus" class="status-line" data-test="sync-status">
      <span :class="{ running: syncStatus.running }" :title="syncStatus.last_finished_at ? `Last sync finished ${absoluteTime(syncStatus.last_finished_at)}` : ''">
        <Loader v-if="syncStatus.running" :size="12" class="spin" />
        {{ syncSummary(syncStatus, now) }}
      </span>
      <span v-if="syncError" class="sl-error" :title="syncError">Last sync failed: {{ syncError }}</span>
      <span v-if="probeFailed.length" class="sl-muted" :title="`Couldn't read upstream for: ${probeFailed.join(', ')}`">
        {{ probeFailed.length }} upstream image{{ probeFailed.length === 1 ? '' : 's' }} couldn't be checked
      </span>
      <span v-if="syncWarnings.length" class="sl-muted" :title="syncWarnings.join('\n')">{{ syncWarnings.length }} warning{{ syncWarnings.length === 1 ? '' : 's' }}</span>
      <button
        v-if="attentionCount"
        type="button"
        class="sl-attention"
        title="Show images with conflicts, or removed or deprecated upstream"
        @click="statusFilter = 'attention'"
      ><TriangleAlert :size="12" /> {{ attentionCount }} need{{ attentionCount === 1 ? 's' : '' }} attention</button>
    </div>

    <LoadingSpinner v-if="loading" block />
    <div v-else-if="loadError" class="empty">
      Could not load images: {{ loadError }}
      <div class="retry"><NeonButton variant="secondary" @click="reload">Retry</NeonButton></div>
    </div>
    <div v-else-if="!images.length" class="empty">
      No images yet — open “Browse catalog” to add images from LinuxServer.io, or “Add custom image”.
    </div>
    <template v-else>
      <div class="toolbar">
        <input v-model="search" type="search" class="tb-search" placeholder="Search name, image, category…" aria-label="Search images" />
        <div class="chips" role="group" aria-label="Type">
          <button
            v-for="t in TYPE_FILTERS"
            :key="t.value"
            type="button"
            class="chip"
            :class="{ on: typeFilter === t.value }"
            :aria-pressed="typeFilter === t.value"
            :title="t.title"
            @click="typeFilter = t.value"
          >{{ t.label }} <span class="chip-n">{{ typeCounts[t.value] }}</span></button>
        </div>
        <select v-model="statusFilter" class="tb-select" aria-label="Status filter" title="Filter by status">
          <option value="all">All statuses</option>
          <option value="enabled">Enabled</option>
          <option value="disabled">Disabled</option>
          <option value="update">Update available</option>
          <option value="attention">Needs attention</option>
        </select>
        <select v-if="categories.length" v-model="categoryFilter" class="tb-select" aria-label="Category filter" title="Filter by upstream category">
          <option value="">All categories</option>
          <option v-for="c in categories" :key="c" :value="c">{{ c }}</option>
        </select>
        <span class="spacer" />
        <NeonButton
          variant="secondary"
          :loading="checkingAll"
          :title="`Ask the registry whether each image downloaded on ${zoneLabel} has a newer version`"
          @click="checkAllUpdates"
        ><SearchCheck :size="13" /> Check for updates</NeonButton>
        <NeonButton
          variant="warn"
          :loading="updatingAll"
          :disabled="!outdatedIds.length"
          :title="outdatedIds.length ? `Pull the newer version of every outdated image on ${zoneLabel}, one at a time` : `No image on ${zoneLabel} is known to be outdated (run Check for updates)`"
          @click="updateAllOutdated"
        ><CircleArrowUp :size="13" /> Update all outdated ({{ outdatedIds.length }})</NeonButton>
      </div>

      <div v-if="selected.size" class="bulk-bar" role="toolbar" aria-label="Bulk actions">
        <span class="bulk-count">{{ selected.size }} selected</span>
        <NeonButton variant="secondary" :disabled="bulkBusy" title="Enable the selected images (users can launch them)" @click="bulk('enable')"><ToggleRight :size="13" /> Enable</NeonButton>
        <NeonButton variant="secondary" :disabled="bulkBusy" title="Disable the selected images (hidden from users, kept here)" @click="bulk('disable')"><ToggleLeft :size="13" /> Disable</NeonButton>
        <NeonButton variant="secondary" :disabled="bulkBusy" :title="`Pull the latest version of the selected images on ${zoneLabel}`" @click="bulkPull"><Download :size="13" /> Update</NeonButton>
        <NeonButton variant="danger" :disabled="bulkBusy" title="Remove the selected images…" @click="showBulkDelete = true"><Trash2 :size="13" /> Delete…</NeonButton>
        <span class="spacer" />
        <button type="button" class="link-btn" title="Clear the selection" @click="selected = new Set()">Clear</button>
      </div>

      <div v-if="!visibleRows.length" class="empty">No images match these filters.</div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th class="col-check">
                <input
                  type="checkbox"
                  class="row-check"
                  :checked="allVisibleSelected"
                  :indeterminate.prop="someVisibleSelected && !allVisibleSelected"
                  aria-label="Select all shown images"
                  title="Select all shown images"
                  @change="toggleAllVisible"
                />
              </th>
              <th>Name / image</th>
              <th>Type</th>
              <th>On {{ zoneLabel }}</th>
              <th>Used by</th>
              <th>Status</th>
              <th><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="item in viewItems" :key="item.key">
              <tr v-if="item.kind === 'group'" class="group-row" :data-group="item.key">
                <td class="col-check">
                  <input
                    type="checkbox"
                    class="row-check"
                    :checked="item.rows.every(r => selected.has(r.id))"
                    :indeterminate.prop="item.rows.some(r => selected.has(r.id)) && !item.rows.every(r => selected.has(r.id))"
                    :aria-label="`Select all shown ${item.name} variants`"
                    :title="`Select all shown ${item.name} variants`"
                    @change="toggleRows(item.rows)"
                  />
                </td>
                <td colspan="6">
                  <button
                    type="button"
                    class="group-toggle"
                    :aria-expanded="isExpanded(item.key)"
                    :title="isExpanded(item.key) ? 'Collapse the variants' : 'Show the variants'"
                    @click="toggleGroup(item.key)"
                  >
                    <component :is="isExpanded(item.key) ? ChevronDown : ChevronRight" :size="14" />
                    <AppIcon :src="item.logo" :size="20" />
                    <span class="group-name">{{ item.name }}</span>
                    <span class="group-meta">
                      · {{ item.total }} variants · {{ item.enabled }} enabled<template v-if="item.rows.length < item.total"> · {{ item.rows.length }} shown</template>
                    </span>
                    <span v-if="item.outdated" class="badge warn" :title="`${item.outdated} variants have a newer version on ${zoneLabel}`">{{ item.outdated }} update{{ item.outdated === 1 ? '' : 's' }}</span>
                    <span v-if="item.attention" class="badge danger" :title="`${item.attention} variants need attention`">{{ item.attention }} need{{ item.attention === 1 ? 's' : '' }} attention</span>
                  </button>
                </td>
              </tr>
              <tr
                v-else
                :class="{ 'row-disabled': !item.img.enabled, 'in-group': item.inGroup, selected: selected.has(item.img.id) }"
                :data-image="item.img.id"
                @contextmenu="rowMenus.get(item.img.id)?.openAt($event)"
              >
                <td class="col-check">
                  <input
                    type="checkbox"
                    class="row-check"
                    :checked="selected.has(item.img.id)"
                    :aria-label="`Select ${item.img.name}`"
                    :title="`Select ${item.img.name}`"
                    @change="toggleRow(item.img.id)"
                  />
                </td>
                <td>
                  <span class="name-cell">
                    <AppIcon :src="item.img.logo_url" :size="20" />
                    <span class="name-stack">
                      <span>{{ item.img.name }}</span>
                      <code class="ref">{{ item.img.docker_image }}</code>
                      <span class="badges">
                        <span v-for="c in splitCategories(item.img.category)" :key="c" class="badge cat" :title="`Category: ${c}`">{{ c }}</span>
                        <span v-if="!item.img.catalog_key" class="badge muted" title="Custom image: not linked to the LinuxServer catalog, so sync never changes it">custom</span>
                        <span v-if="updates[item.img.id]?.up_to_date === false" class="badge warn" :title="updates[item.img.id]?.detail || `A newer version is available on ${zoneLabel}`">update available</span>
                        <button
                          v-if="conflictCount(item.img)"
                          type="button"
                          class="badge danger badge-btn"
                          :title="`Upstream changed ${conflictFields(item.img)} that you edited: click to resolve`"
                          @click="openConflicts(item.img)"
                        ><GitMerge :size="10" /> {{ conflictCount(item.img) }} conflict{{ conflictCount(item.img) === 1 ? '' : 's' }}</button>
                        <span v-if="item.img.upstream?.status === 'removed'" class="badge danger" title="No longer in the LinuxServer.io catalog; it keeps working but gets no updates">removed upstream</span>
                        <span v-else-if="item.img.upstream?.status === 'deprecated'" class="badge warn" title="Deprecated by LinuxServer.io: no more updates; consider a replacement">deprecated upstream</span>
                        <span v-if="editedFields(item.img).length" class="badge muted" :title="`You changed: ${editedFields(item.img).join(', ')}. Sync leaves these alone.`">edited</span>
                      </span>
                    </span>
                  </span>
                </td>
                <td>
                  <span class="type-cell" :class="item.img.image_type"><component :is="typeIcon(item.img.image_type)" :size="12" /> {{ item.img.image_type }}</span>
                </td>
                <td>
                  <span class="pull-state" :class="stateOf(item.img.id)">
                    <component :is="pullIcon(item.img.id)" :size="13" :class="{ spin: stateOf(item.img.id) === 'pulling' }" />
                    {{ pullLabel(item.img.id) }}
                  </span>
                  <span v-if="details[item.img.id]?.updated_at && stateOf(item.img.id) === 'present'" class="sub" :title="`Last pulled ${absoluteTime(details[item.img.id]?.updated_at)}`">
                    pulled {{ relativeTime(details[item.img.id]?.updated_at) }}
                  </span>
                  <span v-if="updates[item.img.id]" class="sub" :class="updateClass(item.img.id)" :title="updateTitle(item.img.id)">
                    {{ updateLabel(item.img.id) }}
                  </span>
                </td>
                <td :title="usedByTitle(item.img.id)">{{ details[item.img.id]?.workspace_count ?? '—' }}</td>
                <td>
                  <span class="status-dot" :class="item.img.enabled ? 'enabled' : 'disabled'">
                    {{ item.img.enabled ? 'Enabled' : 'Disabled' }}
                  </span>
                </td>
                <td class="actions">
                  <NeonButton
                    variant="ghost"
                    :loading="stateOf(item.img.id) === 'pulling'"
                    :title="stateOf(item.img.id) === 'present' ? 'Pull the latest version of this tag' : 'Download now so the first launch is fast'"
                    @click="handlePull(item.img)"
                  >
                    <Download :size="13" /> {{ stateOf(item.img.id) === 'present' ? 'Update' : 'Pull' }}
                  </NeonButton>
                  <RowMenu
                    :ref="el => setRowMenu(item.img.id, el)"
                    :items="imageMenu(item.img)"
                    :label="`More actions for ${item.img.name}`"
                  />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </template>

    <ImageEditModal v-model="showEdit" :image="editTarget" :descriptions="capDescriptions" @saved="onSaved" />
    <ImageConflictModal v-model="showConflicts" :image="conflictTarget" @resolved="onResolved" />
    <CatalogSettingsModal v-model="showSettings" :status="syncStatus" @saved="s => (syncStatus = s)" @reset="onReset" />
    <CatalogBrowserModal
      v-if="browseMounted"
      v-model="showBrowse"
      @added="reload"
      @changed="reload"
      @status="s => (syncStatus = s)"
    />

    <BaseModal v-model="showConfirm" title="Delete Image">
      <div class="delete-modal">
        <p class="delete-q">
          What should happen to <strong>{{ deleteTarget?.name }}</strong>?
        </p>
        <p class="delete-sub">
          <code>{{ deleteTarget?.docker_image }}</code>
        </p>
        <p v-if="deleteTarget?.catalog_key" class="delete-note" data-test="hidden-note">
          <EyeOff :size="13" />
          <span>
            This is a catalog image. Removing the entry <strong>hides</strong> it in the catalog, so a
            sync won't add it back. To restore it later: <em>Browse catalog → Show hidden</em>, then Add.
          </span>
        </p>

        <button
          class="delete-opt"
          :disabled="deleting !== null"
          @click="handleDeleteImageOnly"
        >
          <span class="opt-head">
            <HardDriveDownload :size="15" />
            Delete downloaded image only
            <Loader v-if="deleting === 'image'" :size="14" class="spin opt-load" />
          </span>
          <span class="opt-desc">
            Frees disk space on {{ zoneLabel }} (<code>docker image rm</code>) but keeps this
            entry so you can re-pull it later.
          </span>
        </button>

        <button
          class="delete-opt danger"
          :disabled="deleting !== null"
          @click="handleRemoveEntry"
        >
          <span class="opt-head">
            <Trash2 :size="15" />
            Remove entry &amp; delete image
            <Loader v-if="deleting === 'entry'" :size="14" class="spin opt-load" />
          </span>
          <span class="opt-desc">
            Removes the entry from this list and deletes the downloaded image on {{ zoneLabel }}.
            <template v-if="deleteTarget?.catalog_key"> The catalog entry is hidden.</template>
          </span>
        </button>

        <div class="delete-actions">
          <NeonButton variant="secondary" :disabled="deleting !== null" @click="showConfirm = false">Cancel</NeonButton>
        </div>
      </div>
    </BaseModal>

    <BaseModal v-model="showBulkDelete" title="Delete Images">
      <form class="delete-modal" @submit.prevent="bulkDelete">
        <p class="delete-q">Remove <strong>{{ selected.size }}</strong> image{{ selected.size === 1 ? '' : 's' }} from this list?</p>
        <p v-if="selectedCatalogCount" class="delete-note" data-test="bulk-hidden-note">
          <EyeOff :size="13" />
          <span>
            {{ selectedCatalogCount }} of them {{ selectedCatalogCount === 1 ? 'is a catalog image' : 'are catalog images' }}:
            {{ selectedCatalogCount === 1 ? 'its entry is' : 'their entries are' }} <strong>hidden</strong>, so sync won't add
            {{ selectedCatalogCount === 1 ? 'it' : 'them' }} back. Restore via <em>Browse catalog → Show hidden</em>.
          </span>
        </p>
        <label class="check-line">
          <input v-model="bulkRemoveImage" type="checkbox" />
          Also delete the downloaded images on {{ zoneLabel }}
        </label>
        <div class="form-actions">
          <NeonButton type="button" variant="secondary" :disabled="bulkBusy" @click="showBulkDelete = false">Cancel</NeonButton>
          <NeonButton type="submit" variant="danger" :loading="bulkBusy" data-autofocus>Delete {{ selected.size }}</NeonButton>
        </div>
      </form>
    </BaseModal>
  </AppShell>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import AppShell from '@/components/AppShell.vue'
import AppIcon from '@/components/AppIcon.vue'
import LoadingSpinner from '@/components/LoadingSpinner.vue'
import NeonButton from '@/components/NeonButton.vue'
import BaseModal from '@/components/BaseModal.vue'
import RowMenu, { type RowMenuItem } from '@/components/RowMenu.vue'
import ImageEditModal from '@/components/images/ImageEditModal.vue'
import ImageConflictModal from '@/components/images/ImageConflictModal.vue'
import CatalogSettingsModal from '@/components/images/CatalogSettingsModal.vue'
import CatalogBrowserModal from '@/components/images/CatalogBrowserModal.vue'
import {
  fieldLabel, groupName, isConflict, needsAttention, splitCategories, syncResultText, syncSummary, typeIcon,
} from '@/components/images/catalog'
import {
  RefreshCw, Plus, Pencil, Trash2, ToggleLeft, ToggleRight, Download, CheckCircle2, CircleDashed, Loader,
  HardDriveDownload, SearchCheck, Library, Settings, TriangleAlert, ChevronDown, ChevronRight, GitMerge,
  CircleArrowUp, EyeOff,
} from 'lucide-vue-next'
import { imagesApi, type ImagePullStatus } from '@/api/images'
import { absoluteTime, fmtBytes, parseTs, relativeTime } from '@/utils/workspaceStatus'
import { useUiStore } from '@/stores/ui'
import { useZonesStore } from '@/stores/zones'
import type { ImageAdmin, ImageBulkAction, ImageDetail, SyncResult, SyncStatus } from '@/types'

type TypeFilter = 'all' | 'desktop' | 'app' | 'browser'
type StatusFilter = 'all' | 'enabled' | 'disabled' | 'update' | 'attention'
/** A cached or fresh registry check for one image on the selected zone. */
interface UpdateInfo { up_to_date: boolean | null; detail: string | null; checked_at?: string | null }
interface GroupItem {
  kind: 'group'; key: string; name: string; logo: string | null
  rows: ImageAdmin[]; total: number; enabled: number; outdated: number; attention: number
}
interface RowItem { kind: 'row'; key: string; img: ImageAdmin; inGroup: boolean }

const TYPE_FILTERS: { value: TypeFilter; label: string; title: string }[] = [
  { value: 'all', label: 'All', title: 'Every type' },
  { value: 'desktop', label: 'Desktop', title: 'Whole desktops' },
  { value: 'app', label: 'App', title: 'Single GUI apps' },
  { value: 'browser', label: 'Browser', title: 'Web browsers' },
]

const ui = useUiStore()
const zones = useZonesStore()

const images = ref<ImageAdmin[]>([])
const loading = ref(true)
const loadError = ref('')
const syncStatus = ref<SyncStatus | null>(null)
const capDescriptions = ref<Record<string, string>>({})
// Per-image state on the selected zone: pulled?, size, last pulled, usage,
// live download progress (from /images/details).
const details = ref<Record<number, ImageDetail>>({})
// Optimistic overrides between clicking Pull and the next details poll.
const pending = ref<Record<number, ImagePullStatus>>({})
const updates = ref<Record<number, UpdateInfo>>({})
// The catalog is global; download state and pull/remove actions target this zone
// (0 = local control plane). The selector shows only when remote zones exist.
const zoneId = ref(0)
const zoneLabel = computed(() => zones.items.find(z => z.id === zoneId.value)?.name ?? 'Local')
const now = ref(Date.now())

const search = ref('')
const typeFilter = ref<TypeFilter>('all')
const statusFilter = ref<StatusFilter>('all')
const categoryFilter = ref('')
const selected = ref<Set<number>>(new Set())
// Groups whose expanded state differs from the default (collapsed unless a filter is on).
const toggledGroups = ref<Set<string>>(new Set())

const togglingId = ref<number | null>(null)
const checkingId = ref<number | null>(null)
const syncing = ref(false)
const checkingAll = ref(false)
const updatingAll = ref(false)
const bulkBusy = ref(false)
const bulkRemoveImage = ref(false)

const showEdit = ref(false)
const editTarget = ref<ImageAdmin | null>(null)
const showConflicts = ref(false)
const conflictTarget = ref<ImageAdmin | null>(null)
const showSettings = ref(false)
const showBrowse = ref(false)
const browseMounted = ref(false)
const showConfirm = ref(false)
const showBulkDelete = ref(false)
const deleteTarget = ref<ImageAdmin | null>(null)
// null = idle; 'image' / 'entry' marks which delete action is in flight.
const deleting = ref<null | 'image' | 'entry'>(null)

let pullTimer: ReturnType<typeof setInterval> | null = null
let statusTimer: ReturnType<typeof setInterval> | null = null
let updatesTimer: ReturnType<typeof setInterval> | null = null
let clockTimer: ReturnType<typeof setInterval> | null = null
// Keep polling download state until then even when nothing shows as pulling:
// "Update all outdated" pulls one image after another in the background.
let pollUntil = 0
let refreshUpdatesAfterPulls = false

// ── Loading ───────────────────────────────────────────────────────────────
async function load() {
  images.value = await imagesApi.manage()
  const ids = new Set(images.value.map(i => i.id))
  selected.value = new Set([...selected.value].filter(id => ids.has(id)))
}

async function reload() {
  loadError.value = ''
  try {
    await load()
  } catch (e: any) {
    loadError.value = e?.message || 'Request failed'
  }
  await Promise.all([loadStatus(), loadPullStatus(), loadUpdates()])
}

async function loadStatus() {
  try {
    syncStatus.value = await imagesApi.syncStatus()
    now.value = Date.now()
    watchSyncRunning()
  } catch {
    // Best-effort: the table works without the status line.
  }
}

async function loadPullStatus() {
  try {
    details.value = await imagesApi.details(zoneId.value)
    pending.value = {}
  } catch {
    // Best-effort; the daemon may be briefly unreachable.
  }
  schedulePullPoll()
}

async function loadUpdates() {
  try {
    const res = await imagesApi.updates(zoneId.value)
    updates.value = { ...res }
  } catch {
    // Best-effort: badges just stay empty.
  }
}

// Re-query download state and update checks against the newly selected zone.
async function onZoneChange() {
  if (pullTimer) { clearInterval(pullTimer); pullTimer = null }
  stopUpdatesPoll()
  details.value = {}
  updates.value = {}
  await Promise.all([loadPullStatus(), loadUpdates()])
}

function stateOf(id: number): ImagePullStatus | 'unknown' {
  return pending.value[id] ?? details.value[id]?.status ?? 'unknown'
}

// Poll only while something is downloading (or a background update job runs).
function schedulePullPoll() {
  const anyPulling = Object.keys(details.value).some(id => stateOf(Number(id)) === 'pulling') ||
    Object.values(pending.value).includes('pulling')
  const keep = anyPulling || Date.now() < pollUntil
  if (keep && !pullTimer) {
    pullTimer = setInterval(loadPullStatus, 3000)
  } else if (!keep && pullTimer) {
    clearInterval(pullTimer)
    pullTimer = null
    if (refreshUpdatesAfterPulls) {
      refreshUpdatesAfterPulls = false
      loadUpdates()
    }
  }
}

onMounted(async () => {
  await zones.fetch()
  try {
    await load()
  } catch (e: any) {
    loadError.value = e?.message || 'Request failed'
  } finally {
    loading.value = false
  }
  imagesApi.capabilities().then(d => { capDescriptions.value = d }).catch(() => {})
  await Promise.all([loadStatus(), loadPullStatus(), loadUpdates()])
  clockTimer = setInterval(() => { now.value = Date.now() }, 60_000)
})
onUnmounted(() => {
  if (pullTimer) clearInterval(pullTimer)
  if (clockTimer) clearInterval(clockTimer)
  stopStatusPoll()
  stopUpdatesPoll()
})

// ── Sync ──────────────────────────────────────────────────────────────────
const syncError = computed(() => {
  const r = syncStatus.value?.last_result
  return r && !r.ok ? (r.error || 'unknown error') : ''
})
const probeFailed = computed(() => syncStatus.value?.last_result?.probe_failed ?? [])
const syncWarnings = computed(() => syncStatus.value?.last_result?.warnings ?? [])

async function handleSync() {
  syncing.value = true
  try {
    const res = await imagesApi.sync()
    ui.toast(syncResultText(res), res.ok ? 'success' : 'error')
    await reload()
  } catch (e: any) {
    if (isConflict(e)) {
      ui.toast('A sync is already running — the list refreshes when it finishes', 'info')
      if (syncStatus.value) syncStatus.value = { ...syncStatus.value, running: true }
      watchSyncRunning(true)
    } else {
      ui.toast(e?.message || 'Sync failed', 'error')
    }
  } finally {
    syncing.value = false
  }
}

// While a sync runs, poll its status; refresh the table when it finishes.
function watchSyncRunning(force = false) {
  if ((force || syncStatus.value?.running) && !statusTimer) {
    statusTimer = setInterval(async () => {
      try {
        const s = await imagesApi.syncStatus()
        syncStatus.value = s
        now.value = Date.now()
        if (!s.running) {
          stopStatusPoll()
          await load().catch(() => {})
        }
      } catch { /* keep polling */ }
    }, 3000)
  }
}
function stopStatusPoll() {
  if (statusTimer) { clearInterval(statusTimer); statusTimer = null }
}

async function onReset(res: SyncResult) {
  ui.toast(res.ok ? `Reset to upstream — ${syncResultText(res).replace(/^Synced — /, '')}` : syncResultText(res), res.ok ? 'success' : 'error')
  await reload()
}

function openBrowse() {
  browseMounted.value = true
  showBrowse.value = true
}

// ── Filtering and grouping ────────────────────────────────────────────────
const filtersActive = computed(() =>
  !!search.value.trim() || typeFilter.value !== 'all' || statusFilter.value !== 'all' || !!categoryFilter.value,
)

function matches(img: ImageAdmin, ignoreType = false): boolean {
  if (!ignoreType && typeFilter.value !== 'all' && img.image_type !== typeFilter.value) return false
  if (categoryFilter.value && !splitCategories(img.category).includes(categoryFilter.value)) return false
  switch (statusFilter.value) {
    case 'enabled': if (!img.enabled) return false; break
    case 'disabled': if (img.enabled) return false; break
    case 'update': if (updates.value[img.id]?.up_to_date !== false) return false; break
    case 'attention': if (!needsAttention(img)) return false; break
  }
  const q = search.value.trim().toLowerCase()
  if (!q) return true
  return [img.name, img.docker_image, img.category, img.base_name, img.description]
    .some(s => (s ?? '').toLowerCase().includes(q))
}

const visibleRows = computed(() => images.value.filter(i => matches(i)))
const typeCounts = computed<Record<TypeFilter, number>>(() => {
  const rows = images.value.filter(i => matches(i, true))
  return {
    all: rows.length,
    desktop: rows.filter(i => i.image_type === 'desktop').length,
    app: rows.filter(i => i.image_type === 'app').length,
    browser: rows.filter(i => i.image_type === 'browser').length,
  }
})
const categories = computed(() =>
  [...new Set(images.value.flatMap(i => splitCategories(i.category)))].sort((a, b) => a.localeCompare(b)),
)
const attentionCount = computed(() => images.value.filter(needsAttention).length)
const outdatedIds = computed(() => images.value.filter(i => updates.value[i.id]?.up_to_date === false).map(i => i.id))

// All rows per base image; two or more make a group (webtop's variants).
const groupsByBase = computed(() => {
  const by = new Map<string, ImageAdmin[]>()
  for (const img of images.value) {
    if (!img.base_name) continue
    const list = by.get(img.base_name) ?? []
    list.push(img)
    by.set(img.base_name, list)
  }
  return new Map([...by].filter(([, list]) => list.length > 1))
})

const viewItems = computed<(GroupItem | RowItem)[]>(() => {
  const byName = (a: ImageAdmin, b: ImageAdmin) => a.name.localeCompare(b.name)
  const top: { name: string; items: (GroupItem | RowItem)[] }[] = []
  const seen = new Set<string>()
  for (const img of [...visibleRows.value].sort(byName)) {
    const base = img.base_name
    const all = base ? groupsByBase.value.get(base) : undefined
    if (!base || !all) {
      top.push({ name: img.name, items: [{ kind: 'row', key: `i${img.id}`, img, inGroup: false }] })
      continue
    }
    if (seen.has(base)) continue
    seen.add(base)
    const rows = visibleRows.value.filter(r => r.base_name === base).sort(byName)
    const name = groupName(base, all.map(r => r.name))
    const group: GroupItem = {
      kind: 'group',
      key: `g:${base}`,
      name,
      logo: all.find(r => r.logo_url)?.logo_url ?? null,
      rows,
      total: all.length,
      enabled: all.filter(r => r.enabled).length,
      outdated: all.filter(r => updates.value[r.id]?.up_to_date === false).length,
      attention: all.filter(needsAttention).length,
    }
    const items: (GroupItem | RowItem)[] = [group]
    if (isExpanded(group.key)) {
      for (const r of rows) items.push({ kind: 'row', key: `i${r.id}`, img: r, inGroup: true })
    }
    top.push({ name, items })
  }
  return top.sort((a, b) => a.name.localeCompare(b.name)).flatMap(t => t.items)
})

function isExpanded(key: string) {
  // Collapsed by default; expanded by default while a filter narrows the list.
  return filtersActive.value ? !toggledGroups.value.has(key) : toggledGroups.value.has(key)
}
function toggleGroup(key: string) {
  const next = new Set(toggledGroups.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  toggledGroups.value = next
}
watch(filtersActive, () => { toggledGroups.value = new Set() })

// ── Selection ─────────────────────────────────────────────────────────────
// A filter change drops selected rows it hides, so a bulk action never hits
// rows the admin can't see.
watch(visibleRows, rows => {
  const ids = new Set(rows.map(r => r.id))
  const kept = [...selected.value].filter(id => ids.has(id))
  if (kept.length !== selected.value.size) selected.value = new Set(kept)
})
const allVisibleSelected = computed(() => visibleRows.value.length > 0 && visibleRows.value.every(r => selected.value.has(r.id)))
const someVisibleSelected = computed(() => visibleRows.value.some(r => selected.value.has(r.id)))
const selectedCatalogCount = computed(() => images.value.filter(i => selected.value.has(i.id) && i.catalog_key).length)

function toggleRow(id: number) {
  const next = new Set(selected.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}
function toggleRows(rows: ImageAdmin[]) {
  const next = new Set(selected.value)
  const all = rows.every(r => next.has(r.id))
  for (const r of rows) {
    if (all) next.delete(r.id)
    else next.add(r.id)
  }
  selected.value = next
}
function toggleAllVisible() {
  toggleRows(visibleRows.value)
}

// ── Bulk actions ──────────────────────────────────────────────────────────
const BULK_DONE: Record<ImageBulkAction, string> = { enable: 'Enabled', disable: 'Disabled', delete: 'Deleted' }

async function bulk(action: ImageBulkAction, opts: { removeImage?: boolean } = {}) {
  const ids = [...selected.value]
  if (!ids.length) return
  bulkBusy.value = true
  try {
    const res = await imagesApi.bulk(ids, action, action === 'delete' ? { removeImage: opts.removeImage, zoneId: zoneId.value } : {})
    if (res.done.length) ui.toast(`${BULK_DONE[action]} ${res.done.length} image${res.done.length === 1 ? '' : 's'}`, 'success')
    if (res.failed.length) {
      const names = res.failed.map(f => `${images.value.find(i => i.id === f.id)?.name ?? f.id}: ${f.detail}`)
      ui.toast(`${res.failed.length} failed — ${names.join('; ')}`, 'error')
    }
    selected.value = new Set(res.failed.map(f => f.id))
    await load()
    if (action === 'delete') await loadPullStatus()
  } catch (e: any) {
    ui.toast(e?.message || 'Bulk action failed', 'error')
  } finally {
    bulkBusy.value = false
  }
}

async function bulkDelete() {
  await bulk('delete', { removeImage: bulkRemoveImage.value })
  showBulkDelete.value = false
  bulkRemoveImage.value = false
}

async function bulkPull() {
  const targets = images.value.filter(i => selected.value.has(i.id))
  bulkBusy.value = true
  let started = 0
  const errors: string[] = []
  for (const img of targets) {
    try {
      await imagesApi.pull(img.id, zoneId.value)
      pending.value = { ...pending.value, [img.id]: 'pulling' }
      dropUpdate(img.id)
      started++
    } catch (e: any) {
      errors.push(`${img.name}: ${e?.message || 'failed'}`)
    }
  }
  bulkBusy.value = false
  if (started) ui.toast(`Pulling ${started} image${started === 1 ? '' : 's'} on ${zoneLabel.value}…`, 'info')
  if (errors.length) ui.toast(errors.join('; '), 'error')
  schedulePullPoll()
}

// ── Update checks ─────────────────────────────────────────────────────────
function dropUpdate(id: number) {
  const { [id]: _drop, ...rest } = updates.value
  updates.value = rest
}

async function checkAllUpdates() {
  checkingAll.value = true
  const started = Date.now()
  try {
    const res = await imagesApi.checkUpdates(zoneId.value)
    ui.toast(`Checking ${res.queued} image${res.queued === 1 ? '' : 's'} on ${zoneLabel.value} for updates…`, 'info')
    if (!res.queued) {
      checkingAll.value = false
      return
    }
    // The check runs in the background: poll the cache until every present
    // image has a fresh result (or give up after ~90 s).
    let rounds = 0
    stopUpdatesPoll()
    updatesTimer = setInterval(async () => {
      rounds++
      await loadUpdates()
      const present = Object.keys(details.value).map(Number).filter(id => stateOf(id) === 'present')
      const fresh = present.every(id => (parseTs(updates.value[id]?.checked_at) ?? 0) >= started - 5000)
      if (fresh || rounds >= 30) {
        stopUpdatesPoll()
        const n = outdatedIds.value.length
        ui.toast(n ? `${n} image${n === 1 ? '' : 's'} on ${zoneLabel.value} can be updated` : `Everything on ${zoneLabel.value} is up to date`, 'success')
      }
    }, 3000)
  } catch (e: any) {
    ui.toast(e?.message || 'Update check failed', 'error')
    checkingAll.value = false
  }
}
function stopUpdatesPoll() {
  if (updatesTimer) { clearInterval(updatesTimer); updatesTimer = null }
  checkingAll.value = false
}

async function updateAllOutdated() {
  const ids = outdatedIds.value
  if (!ids.length) return
  updatingAll.value = true
  try {
    const res = await imagesApi.updateOutdated(zoneId.value)
    ui.toast(`Updating ${res.queued} image${res.queued === 1 ? '' : 's'} on ${zoneLabel.value}, one at a time…`, 'info')
    const next = { ...pending.value }
    for (const id of ids) { next[id] = 'pulling'; dropUpdate(id) }
    pending.value = next
    pollUntil = Date.now() + 20_000
    refreshUpdatesAfterPulls = true
    schedulePullPoll()
  } catch (e: any) {
    ui.toast(e?.message || 'Could not start the updates', 'error')
  } finally {
    updatingAll.value = false
  }
}

// ── Row helpers ───────────────────────────────────────────────────────────
function conflictCount(img: ImageAdmin) {
  return Object.keys(img.conflicts ?? {}).length
}
function conflictFields(img: ImageAdmin) {
  return Object.keys(img.conflicts ?? {}).map(f => fieldLabel(f).toLowerCase()).join(', ')
}
function editedFields(img: ImageAdmin) {
  return (img.overrides ?? []).map(fieldLabel)
}

function pullIcon(id: number) {
  const s = stateOf(id)
  if (s === 'present') return CheckCircle2
  if (s === 'pulling') return Loader
  return CircleDashed
}
function pullLabel(id: number): string {
  const s = stateOf(id)
  const d = details.value[id]
  if (s === 'present') return d?.size ? `Downloaded · ${fmtBytes(d.size)}` : 'Downloaded'
  if (s === 'pulling') {
    const p = d?.pull_progress
    return p && p.total ? `Pulling ${fmtBytes(p.current)} / ${fmtBytes(p.total)}` : 'Pulling…'
  }
  if (s === 'absent') return 'Not downloaded'
  return '—'
}
function usedByTitle(id: number): string {
  const n = details.value[id]?.workspace_count
  if (n === undefined) return ''
  return n ? `${n} workspace${n === 1 ? '' : 's'} (all users) use this image` : 'No workspace uses this image'
}
function updateLabel(id: number): string {
  const u = updates.value[id]
  if (!u) return ''
  if (u.up_to_date === true) return 'up to date'
  if (u.up_to_date === false) return 'update available'
  return 'could not check'
}
function updateTitle(id: number): string {
  const u = updates.value[id]
  if (!u) return ''
  const when = u.checked_at ? `Checked ${relativeTime(u.checked_at, now.value)}` : ''
  return [u.detail, when].filter(Boolean).join(' · ')
}
function updateClass(id: number) {
  const u = updates.value[id]?.up_to_date
  return u === false ? 'warn' : u === true ? 'ok' : ''
}

// ⋯ menu per row (also opened by right-clicking the row).
type RowMenuHandle = { openAt: (e: MouseEvent) => void }
const rowMenus = new Map<number, RowMenuHandle>()
function setRowMenu(id: number, el: unknown) {
  if (el) rowMenus.set(id, el as RowMenuHandle)
  else rowMenus.delete(id)
}
function imageMenu(img: ImageAdmin): RowMenuItem[] {
  const items: RowMenuItem[] = [
    {
      key: 'check',
      label: checkingId.value === img.id ? 'Checking…' : 'Check for update',
      icon: SearchCheck,
      disabled: stateOf(img.id) !== 'present' || checkingId.value === img.id,
      title: stateOf(img.id) !== 'present' ? 'Download the image first' : undefined,
      action: () => checkUpdate(img),
    },
    {
      key: 'toggle',
      label: img.enabled ? 'Disable' : 'Enable',
      icon: img.enabled ? ToggleRight : ToggleLeft,
      disabled: togglingId.value === img.id,
      action: () => toggleEnabled(img),
    },
    { key: 'edit', label: 'Edit', icon: Pencil, action: () => openEdit(img) },
  ]
  if (conflictCount(img)) {
    items.push({ key: 'resolve', label: 'Resolve conflicts…', icon: GitMerge, action: () => openConflicts(img) })
  }
  items.push({ key: 'delete', label: 'Delete…', icon: Trash2, danger: true, separator: true, action: () => confirmDelete(img) })
  return items
}

async function checkUpdate(img: ImageAdmin) {
  checkingId.value = img.id
  try {
    // Await first: spreading before the await would drop a check that
    // finished meanwhile for another image.
    const result = await imagesApi.checkUpdate(img.id, zoneId.value)
    updates.value = { ...updates.value, [img.id]: { ...result, checked_at: new Date().toISOString() } }
  } catch (e: any) {
    ui.toast(e.message || 'Update check failed', 'error')
  } finally {
    checkingId.value = null
  }
}

async function handlePull(img: ImageAdmin) {
  try {
    await imagesApi.pull(img.id, zoneId.value)
    pending.value = { ...pending.value, [img.id]: 'pulling' }
    dropUpdate(img.id)
    ui.toast(`Pulling ${img.name}…`, 'info')
    schedulePullPoll()
  } catch (e: any) { ui.toast(e.message, 'error') }
}

function replaceRow(img: ImageAdmin) {
  const idx = images.value.findIndex(i => i.id === img.id)
  if (idx === -1) images.value.push(img)
  else images.value[idx] = img
}

// ── Add / edit ────────────────────────────────────────────────────────────
function openAdd() {
  editTarget.value = null
  showEdit.value = true
}
function openEdit(img: ImageAdmin) {
  editTarget.value = img
  showEdit.value = true
}
async function onSaved(img: ImageAdmin, mode: 'add' | 'edit' | 'reset') {
  replaceRow(img)
  if (mode === 'reset') {
    editTarget.value = img
    ui.toast('Reset to upstream', 'success')
    return
  }
  ui.toast(mode === 'add' ? 'Image added' : 'Image updated', 'success')
  await loadPullStatus()
}

// ── Conflicts ─────────────────────────────────────────────────────────────
function openConflicts(img: ImageAdmin) {
  conflictTarget.value = img
  showConflicts.value = true
}
function onResolved(img: ImageAdmin) {
  replaceRow(img)
  conflictTarget.value = img
  loadStatus()
}

async function toggleEnabled(img: ImageAdmin) {
  togglingId.value = img.id
  try {
    replaceRow(await imagesApi.update(img.id, { enabled: !img.enabled }))
  } catch (e: any) { ui.toast(e.message, 'error') }
  finally { togglingId.value = null }
}

// ── Delete ────────────────────────────────────────────────────────────────
function confirmDelete(img: ImageAdmin) { deleteTarget.value = img; showConfirm.value = true }

// Delete the downloaded image only; keep the entry (now "Not downloaded").
async function handleDeleteImageOnly() {
  if (!deleteTarget.value) return
  const id = deleteTarget.value.id
  deleting.value = 'image'
  try {
    await imagesApi.removeImageOnly(id, zoneId.value)
    pending.value = { ...pending.value, [id]: 'absent' }
    dropUpdate(id)
    showConfirm.value = false
    ui.toast('Downloaded image deleted', 'success')
  } catch (e: any) { ui.toast(e.message, 'error') }
  finally { deleting.value = null }
}

// Remove the entry (a catalog entry becomes hidden) and delete the download.
async function handleRemoveEntry() {
  if (!deleteTarget.value) return
  const target = deleteTarget.value
  deleting.value = 'entry'
  try {
    await imagesApi.remove(target.id, true, zoneId.value)
    images.value = images.value.filter(i => i.id !== target.id)
    showConfirm.value = false
    ui.toast(target.catalog_key ? 'Image removed — hidden in the catalog' : 'Image entry removed', 'success')
    loadStatus()
  } catch (e: any) { ui.toast(e.message, 'error') }
  finally { deleting.value = null }
}
</script>

<style scoped>
@import '@/styles/tables.css';
.page-header { margin-bottom: 10px; gap: 12px; flex-wrap: wrap; }
.header-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.zone-select {
  width: auto;
  background: var(--bg); border: 1px solid var(--border); border-radius: var(--radius-sm);
  color: var(--text); font-family: var(--font-mono); font-size: 12px; padding: 6px 8px;
}
.icon-btn { padding: 7px 9px; }
.new-badge {
  min-width: 18px; height: 16px; padding: 0 5px; border-radius: 999px;
  background: var(--accent); color: var(--bg); font-size: 10px; letter-spacing: 0; line-height: 16px; text-align: center;
}

.status-line {
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px 14px; margin-bottom: 18px;
  font-family: var(--font-mono); font-size: 12px; color: var(--text-muted);
}
.status-line > span { display: inline-flex; align-items: center; gap: 5px; }
.status-line .running { color: var(--accent); }
.sl-error { color: var(--red); max-width: 520px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: inline-block !important; }
.sl-muted { color: var(--text-muted); }
.sl-attention {
  display: inline-flex; align-items: center; gap: 5px; background: none; border: none; padding: 0; cursor: pointer;
  font-family: var(--font-mono); font-size: 12px; color: var(--amber);
}
.sl-attention:hover { text-decoration: underline; }

.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; margin-bottom: 12px; }
.tb-search { flex: 1 1 220px; width: auto; min-width: 180px; max-width: 360px; padding: 6px 10px; font-size: 13px; }
.tb-select { width: auto; padding: 6px 8px; font-size: 12px; font-family: var(--font-mono); }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chip {
  background: none; border: 1px solid var(--border); color: var(--text-muted);
  border-radius: 999px; padding: 3px 12px; font-size: 11px; cursor: pointer; transition: all 0.15s;
}
.chip:hover { color: var(--text); }
.chip.on { border-color: var(--accent); color: var(--accent); }
.chip-n { color: var(--text-faint); margin-left: 2px; }
.chip.on .chip-n { color: var(--accent); }
.spacer { flex: 1; }

.bulk-bar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px;
  padding: 8px 10px; border: 1px solid var(--accent); border-radius: var(--radius); background: var(--accent-dim);
}
.bulk-count { font-family: var(--font-mono); font-size: 12px; color: var(--accent); margin-right: 6px; }
.link-btn { background: none; border: none; color: var(--accent); font-size: 12px; cursor: pointer; padding: 0; }
.retry { margin-top: 12px; }

.col-check { width: 1%; padding-right: 0; }
.row-check { width: 15px; height: 15px; margin: 0; padding: 0; cursor: pointer; vertical-align: middle; accent-color: var(--accent); }
tr.selected td { background: var(--accent-dim); }
.group-row td { background: var(--surface-2); }
.group-toggle {
  display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap;
  background: none; border: none; padding: 0; cursor: pointer; color: var(--text); font-size: 13px; text-align: left;
}
.group-toggle:hover .group-name { color: var(--accent); }
.group-name { font-weight: 600; }
.group-meta { color: var(--text-muted); font-family: var(--font-mono); font-size: 12px; }
tr.in-group td:nth-child(2) { padding-left: 34px; }

.name-cell { display: inline-flex; align-items: flex-start; gap: 8px; }
.name-stack { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.ref { align-self: flex-start; font-size: 11px; padding: 0 4px; }
.badges { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; }
.badges:empty { display: none; }
.badge {
  display: inline-flex; align-items: center; gap: 3px; white-space: nowrap;
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.6px; text-transform: uppercase;
  border: 1px solid var(--border); border-radius: 999px; padding: 0 7px; color: var(--text-muted); background: none;
}
.badge.cat { color: var(--accent); border-color: rgba(0, 245, 255, 0.3); text-transform: none; letter-spacing: 0.2px; }
.badge.warn { color: var(--amber); border-color: rgba(255, 170, 0, 0.4); }
.badge.danger { color: var(--red); border-color: rgba(255, 32, 85, 0.45); }
.badge-btn { cursor: pointer; }
.badge-btn:hover { background: rgba(255, 32, 85, 0.1); }
.type-cell { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; text-transform: capitalize; }
.type-cell.desktop { color: var(--accent); }
.type-cell.app { color: #7fe081; }
.type-cell.browser { color: var(--accent-2); }

.status-dot { font-family: var(--font-mono); font-size: 12px; letter-spacing: 1px; }
.enabled { color: var(--green); }
.disabled { color: var(--text-muted); }
.pull-state {
  display: inline-flex; align-items: center; gap: 6px;
  font-family: var(--font-mono); font-size: 12px; letter-spacing: 0.5px; white-space: nowrap;
}
.pull-state.present { color: var(--green); }
.pull-state.pulling { color: var(--accent); }
.pull-state.absent, .pull-state.unknown { color: var(--text-muted); }
.sub { display: block; font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); margin-top: 2px; }
.sub.warn { color: var(--amber); }
.sub.ok { color: var(--green); }
.row-disabled td:not(.actions):not(.col-check) { opacity: 0.55; }
.spin { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.form-actions { display: flex; gap: 8px; justify-content: flex-end; }

/* Delete-image modal: stacked choice cards. */
.delete-modal { display: flex; flex-direction: column; gap: 14px; }
.delete-q { margin: 0; font-size: 14px; color: var(--text); }
.delete-q strong { color: var(--accent); }
.delete-sub { margin: -8px 0 2px; }
.delete-sub code { font-size: 11px; color: var(--text-muted); }
.delete-note {
  display: flex; gap: 8px; align-items: flex-start; margin: 0;
  font-size: 12px; color: var(--text-muted); line-height: 1.5;
  border-left: 2px solid var(--amber); padding: 4px 0 4px 10px;
}
.delete-note svg { flex: none; margin-top: 3px; color: var(--amber); }
.delete-note strong { color: var(--amber); }
.delete-opt {
  display: flex; flex-direction: column; gap: 6px;
  text-align: left; width: 100%;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 14px;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.delete-opt:hover:not(:disabled) { border-color: var(--accent); box-shadow: var(--glow-sm); }
.delete-opt.danger:hover:not(:disabled) { border-color: var(--red); box-shadow: 0 0 8px rgba(255, 32, 85, 0.3); }
.delete-opt:disabled { opacity: 0.5; cursor: default; }
.opt-head {
  display: flex; align-items: center; gap: 8px;
  font-family: var(--font-mono); font-size: 12px; font-weight: 600;
  letter-spacing: 0.5px; color: var(--text);
}
.delete-opt.danger .opt-head { color: var(--red); }
.opt-load { margin-left: auto; }
.opt-desc { font-size: 12px; color: var(--text-muted); line-height: 1.5; }
.opt-desc code { font-size: 11px; }
.delete-actions { display: flex; justify-content: flex-end; }
/* A checkbox line, not a form label: undo the global uppercase mono label look. */
.check-line {
  display: flex; align-items: center; gap: 8px; cursor: pointer;
  margin: 0; font-family: inherit; font-size: 13px; letter-spacing: normal; text-transform: none; color: var(--text);
}
.check-line input { width: 15px; height: 15px; margin: 0; padding: 0; }
</style>
