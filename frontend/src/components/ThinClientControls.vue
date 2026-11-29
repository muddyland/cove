<template>
  <!-- Controls for the thin client this page is running ON (only rendered on a
       kiosk). Everyone signed in gets Restart browser; admins also get a
       dropdown with the device's update and reboot. -->
  <div class="tc-controls">
    <button
      type="button"
      class="bar-btn tc-restart"
      :disabled="restartBusy"
      :title="restartBusy ? 'Restarting this screen\'s browser…' : 'Restart this screen\'s browser (signs you out of this screen; the workspace keeps running)'"
      aria-label="Restart this screen's browser"
      @click="askRestart"
    ><RotateCcw :size="16" /></button>

    <div v-if="isAdmin" class="tc-admin-dd" :class="{ open }">
      <button
        type="button"
        class="bar-btn menu-trigger"
        :title="`Thin client '${deviceName}' (admin)`"
        aria-label="Thin client admin actions"
        aria-haspopup="menu"
        :aria-expanded="open"
        @click.stop="toggle"
      >
        <MonitorCog :size="16" />
        <span v-if="attention" class="tc-dot" aria-hidden="true" />
      </button>
      <div v-if="open" class="actions-menu" role="menu" :aria-label="`Thin client ${deviceName}`" @click.stop>
        <div class="menu-head">
          <span class="head-name"><MonitorSmartphone :size="13" /> {{ deviceName }}</span>
          <span v-if="status" class="head-state" :class="status.online ? 'ok' : 'warn'">{{ status.online ? 'online' : 'agent offline' }}</span>
          <span v-if="systemLine" class="head-sys">{{ systemLine }}</span>
        </div>
        <button
          type="button"
          role="menuitem"
          class="menu-item"
          :disabled="updating"
          :title="updating ? 'An update is running on this thin client' : 'apt-get full-upgrade on this thin client; the screen stays usable'"
          @click="runUpdate"
        >
          <Download :size="15" /> {{ updating ? 'Updating…' : 'Update system' }}
          <span v-if="!updating && status?.upgradable" class="menu-state">{{ status.upgradable }}</span>
        </button>
        <button
          type="button"
          role="menuitem"
          class="menu-item danger"
          :disabled="updating || rebooting"
          :title="updating ? 'Wait for the update to finish' : rebooting ? 'Rebooting…' : 'Reboot this thin client (signs you out; the workspace keeps running)'"
          @click="askReboot"
        >
          <RefreshCw :size="15" /> {{ rebooting ? 'Rebooting…' : 'Reboot' }}
          <span v-if="!rebooting && status?.reboot_required" class="menu-state">needed</span>
        </button>
      </div>
    </div>

    <ConfirmModal
      v-model="showConfirm"
      :title="confirm?.title ?? ''"
      :message="confirm?.message ?? ''"
      :confirm-label="confirm?.label"
      :loading="confirmBusy"
      @confirm="onConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Download, MonitorCog, MonitorSmartphone, RefreshCw, RotateCcw } from 'lucide-vue-next'
import ConfirmModal from '@/components/ConfirmModal.vue'
import { thinClientsApi } from '@/api/thinClients'
import { useAuthStore } from '@/stores/auth'
import { useThinClientStore } from '@/stores/thinClient'
import { useUiStore } from '@/stores/ui'
import type { ThinClientCommand, ThinClientKioskCommandKind, ThinClientKioskStatus } from '@/types'

const props = defineProps<{ wsName?: string | null }>()
// Tells the page this dropdown opened, so it can close its own menus.
const emit = defineEmits<{ (e: 'menu-open'): void }>()

const auth = useAuthStore()
const thinClient = useThinClientStore()
const ui = useUiStore()

const isAdmin = computed(() => !!auth.user?.is_admin)
const status = ref<ThinClientKioskStatus | null>(null)
const deviceName = computed(() => status.value?.name ?? thinClient.info?.name ?? 'this screen')
const sent = ref<Partial<Record<ThinClientKioskCommandKind, boolean>>>({})
const restartBusy = computed(() => !!sent.value.restart_browser || !!status.value?.restart_pending)
const updating = computed(() => !!sent.value.apt_upgrade || !!status.value?.updating)
const rebooting = computed(() => !!sent.value.reboot || !!status.value?.rebooting)
// The ⚙ trigger gets a dot when the device wants attention.
const attention = computed(() => !!status.value?.reboot_required || !!status.value?.upgradable)
const systemLine = computed(() => {
  const s = status.value
  if (!s) return ''
  const n = s.upgradable
  return [s.os, n ? `${n} update${n === 1 ? '' : 's'}` : '', s.reboot_required ? 'reboot needed' : '']
    .filter(Boolean).join(' · ')
})

async function refresh() {
  try {
    status.value = await thinClientsApi.kioskStatus()
  } catch {
    // Not this kiosk's session (or a blip): the buttons still work, the
    // server decides.
  }
}

const open = ref(false)
function close() { open.value = false }
function toggle() {
  open.value = !open.value
  if (open.value) {
    emit('menu-open')
    refresh()
  }
}
watch(open, o => {
  if (o) document.addEventListener('click', close)
  else document.removeEventListener('click', close)
})

const wsLabel = computed(() => (props.wsName ? `“${props.wsName}”` : 'Your workspace'))
const offlineNote = computed(() =>
  status.value && !status.value.online
    ? ` The thin client's agent is offline right now, so this happens when it's back.`
    : '',
)

// ── Confirm ──
const showConfirm = ref(false)
const confirmBusy = ref(false)
const confirm = ref<{ title: string; message: string; label: string; run: () => Promise<unknown> } | null>(null)
function ask(title: string, message: string, label: string, run: () => Promise<unknown>) {
  confirm.value = { title, message, label, run }
  showConfirm.value = true
}
async function onConfirm() {
  if (!confirm.value) return
  confirmBusy.value = true
  try {
    await confirm.value.run()
    showConfirm.value = false
  } finally {
    confirmBusy.value = false
  }
}

async function send(kind: ThinClientKioskCommandKind): Promise<ThinClientCommand | null> {
  try {
    const cmd = await thinClientsApi.kioskCommand(kind)
    sent.value = { ...sent.value, [kind]: true }
    return cmd
  } catch (e: any) {
    ui.toast(e.message || 'The thin client refused that', 'error')
    return null
  }
}

function askRestart() {
  refresh()
  ask(
    'Restart browser',
    `Restart this screen's browser? The stream disconnects and you're signed out of this screen, `
      + `and its browser data is wiped. ${wsLabel.value} keeps running: sign in again to carry on.${offlineNote.value}`,
    'Restart browser',
    async () => {
      if (await send('restart_browser')) ui.toast('Restarting this screen\'s browser…', 'info', 0)
    },
  )
}

function askReboot() {
  close()
  const needed = status.value?.reboot_required ? ' An update is waiting for it.' : ''
  ask(
    'Reboot thin client',
    `Reboot '${deviceName.value}'?${needed} The stream disconnects and you're signed out of this screen; `
      + `it's back in about a minute. ${wsLabel.value} keeps running.${offlineNote.value}`,
    'Reboot',
    async () => {
      if (await send('reboot')) ui.toast(`Rebooting ${deviceName.value}…`, 'info', 0)
    },
  )
}

// ── Update: no disconnect, so no confirmation; follow it to the end ──
let pollTimer: ReturnType<typeof setTimeout> | null = null
let alive = true
async function runUpdate() {
  close()
  const cmd = await send('apt_upgrade')
  if (!cmd) return
  const progress = ui.toast(`Updating ${deviceName.value}… the screen stays usable meanwhile.`, 'info', 0)
  const until = Date.now() + 30 * 60_000
  const poll = async () => {
    if (!alive) return
    let cur: ThinClientCommand | null = null
    try { cur = await thinClientsApi.kioskCommandStatus(cmd.id) } catch { /* blip: try again */ }
    const done = cur && !['queued', 'sent'].includes(cur.status)
    if (!done && Date.now() < until) {
      pollTimer = setTimeout(poll, 3000)
      return
    }
    ui.dismiss(progress)
    sent.value = { ...sent.value, apt_upgrade: false }
    await refresh()
    if (cur?.status === 'done') {
      ui.toast(
        status.value?.reboot_required
          ? `${deviceName.value} updated. A reboot finishes it (thin client menu → Reboot).`
          : `${deviceName.value} updated`,
        'success',
        status.value?.reboot_required ? 10_000 : 4000,
      )
    } else {
      const tail = cur?.result ? ` — ${cur.result.slice(-160)}` : ''
      ui.toast(`Update on ${deviceName.value} ${cur?.status ?? 'timed out'}${tail}`, 'error')
    }
  }
  pollTimer = setTimeout(poll, 3000)
}

onMounted(() => {
  if (auth.user) refresh()
})
defineExpose({ close })
onUnmounted(() => {
  alive = false
  if (pollTimer) clearTimeout(pollTimer)
  document.removeEventListener('click', close)
})
</script>

<style scoped>
.tc-controls { display: flex; align-items: center; gap: 10px; }

/* Same look as the stream page's other top-bar buttons. */
.bar-btn {
  background: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text-muted);
  font-size: 11px;
  font-family: var(--font-mono);
  letter-spacing: 1px;
  padding: 5px 8px;
  cursor: pointer;
  transition: all 0.15s;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  position: relative;
}
.bar-btn:disabled { opacity: 0.5; cursor: wait; }
/* Restart browser — amber: it signs you out of this screen. */
.tc-restart { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 45%, transparent); }
.tc-restart:hover:not(:disabled) { color: #fff; border-color: var(--amber); box-shadow: 0 0 8px color-mix(in srgb, var(--amber) 50%, transparent); }
.menu-trigger:hover, .tc-admin-dd.open .menu-trigger { color: var(--accent); border-color: var(--accent); }
.tc-dot {
  position: absolute; top: 2px; right: 2px; width: 6px; height: 6px; border-radius: 50%;
  background: var(--amber); box-shadow: 0 0 6px var(--amber);
}

.tc-admin-dd { position: relative; }
.actions-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 230px;
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: var(--radius-sm);
  box-shadow: var(--glow-sm), var(--shadow);
  padding: 4px;
  z-index: 30;
  display: flex;
  flex-direction: column;
}
.menu-head {
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px;
  padding: 7px 10px 8px; margin-bottom: 2px;
  border-bottom: 1px solid var(--border);
  font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.5px;
}
.head-name { display: inline-flex; align-items: center; gap: 6px; color: var(--text); }
.head-state.ok { color: var(--green); }
.head-state.warn { color: var(--amber); }
.head-sys { flex-basis: 100%; color: var(--text-muted); }
.menu-item {
  display: flex; align-items: center; gap: 9px;
  width: 100%;
  padding: 9px 10px;
  border: none; background: none;
  border-radius: var(--radius-sm);
  text-align: left;
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 12px; letter-spacing: 0.5px;
  cursor: pointer;
  transition: all 0.12s;
}
.menu-item:hover:not(:disabled) { color: var(--text); background: var(--accent-dim); }
.menu-item:disabled { opacity: 0.5; cursor: default; }
.menu-item svg { flex-shrink: 0; }
.menu-item.danger { color: var(--amber); }
.menu-item.danger:hover:not(:disabled) { background: color-mix(in srgb, var(--amber) 16%, transparent); }
.menu-state { margin-left: auto; font-size: 11px; color: var(--amber); letter-spacing: 1px; }

@media (max-width: 560px) {
  .tc-controls { gap: 6px; }
  .bar-btn { padding: 6px 8px; }
}
</style>
