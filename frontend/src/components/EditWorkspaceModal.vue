<template>
  <BaseModal v-model="open" title="Edit Workspace">
    <form @submit.prevent="handleSubmit" class="form">
      <div class="form-group">
        <label>Name</label>
        <input v-model="form.name" placeholder="My Desktop" required />
      </div>

      <div v-if="urlCapable" class="form-group">
        <label>Target URL(s)</label>
        <textarea v-model="form.target_url" rows="2" placeholder="https://example.com" />
        <p class="hint">One URL per line — each opens in its own tab (up to 6).</p>
      </div>
      <ToggleRow v-if="urlCapable && ws.browser.dark" v-model="form.kiosk_dark">Dark mode</ToggleRow>
      <ToggleRow v-if="showKiosk" v-model="form.kiosk">
        {{ ws.browser.kiosk ? 'Kiosk mode (full-screen, no browser chrome)' : 'Start full-screen' }}
      </ToggleRow>
      <p v-if="urlCapable && urlCount > 1" class="hint">
        Multiple tabs open full-screen with a tab bar — kiosk lock is unavailable.
      </p>
      <template v-if="showKiosk && form.kiosk && ws.browser.kiosk && ws.browser.fullscreen">
        <div class="ts-field toggles">
          <ToggleRow v-model="form.kiosk_menu">Allow right-click / refresh menu</ToggleRow>
        </div>
      </template>
      <ToggleRow v-if="urlCapable" v-model="form.ephemeral">Ephemeral (no saved data — wiped when stopped)</ToggleRow>
      <div v-if="urlCapable && form.ephemeral" class="ts-field toggles">
        <ToggleRow v-model="form.auto_remove">Discard when stopped (like <code>docker run --rm</code>)</ToggleRow>
      </div>

      <div class="section-head">Network</div>
      <NetworkFields
        :form="form"
        :lan-policy="lanPolicy"
        :tailscale-profiles="tsProfiles"
        :vpn-profiles="vpnProfiles"
        :self-name="ws.name"
        :dns-error="dnsErr"
      />

      <div class="section-head">Access</div>
      <AccessFields
        :form="form"
        :gpu-enabled="gpuPolicy.enabled || ws.gpu_accel"
        :show-browser-lock="urlCapable"
        :permissions="!urlCapable"
      />

      <template v-if="appsAvailable">
        <div class="section-head">Apps</div>
        <AppsFields
          :form="form"
          :docker-enabled="dockerPolicy.enabled || ws.use_docker"
          :pkg-error="pkgErr"
          :launchers="false"
        />
        <!-- proot-apps and AppImages are managed live from the card's Actions →
             Apps (ProotAppsModal), which keeps the saved lists in step. -->
        <p v-if="launchersAvailable" class="hint" data-test="apps-pointer">
          proot-apps and AppImages are managed from <strong>Actions → Apps</strong>
          while the workspace is running.
        </p>
        <p v-if="form.use_docker && !dockerPolicy.enabled" class="apply-note warn">
          Docker-in-Docker isn't enabled on this workspace's zone, so the nested
          daemon won't start here. Turn it off, or ask an administrator to enable it
          for the zone.
        </p>
      </template>

      <p class="apply-note">Changes apply the next time the workspace boots.</p>

      <div v-if="error" class="form-error">{{ error }}</div>
      <div class="form-actions">
        <NeonButton type="button" variant="secondary" @click="open = false">Cancel</NeonButton>
        <NeonButton type="submit" variant="primary" :loading="loading">Save</NeonButton>
      </div>
    </form>
  </BaseModal>
</template>

<script setup lang="ts">
import { reactive, computed, ref, watch, onMounted } from 'vue'
import BaseModal from './BaseModal.vue'
import ToggleRow from './ToggleRow.vue'
import NeonButton from './NeonButton.vue'
import NetworkFields from './NetworkFields.vue'
import AccessFields from './AccessFields.vue'
import AppsFields from './AppsFields.vue'
import { dnsError, packagesError } from '@/utils/workspaceForm'
import { workspacesApi } from '@/api/workspaces'
import { usersApi } from '@/api/users'
import { useWorkspacesStore } from '@/stores/workspaces'
import { useUiStore } from '@/stores/ui'
import type { DockerPolicy, GpuPolicy, LanPolicy, TailscaleProfile, VpnProfile, Workspace } from '@/types'

const props = defineProps<{ ws: Workspace }>()
const open = defineModel<boolean>({ default: false })

const loading = ref(false)
const error = ref('')
const lanPolicy = ref<LanPolicy>({ enabled: false, subnets: [] })
const gpuPolicy = ref<GpuPolicy>({ enabled: false })
const dockerPolicy = ref<DockerPolicy>({ enabled: false })
const tsProfiles = ref<TailscaleProfile[]>([])
const vpnProfiles = ref<VpnProfile[]>([])
const store = useWorkspacesStore()
const ui = useUiStore()

const urlCapable = computed(
  () => props.ws.workspace_type === 'browser' || props.ws.workspace_type === 'link',
)
const urlCount = computed(() => form.target_url.trim().split(/\s+/).filter(Boolean).length)
// Only offer start-up options this browser honours (see catalog.browser_features).
const showKiosk = computed(
  () => urlCapable.value && urlCount.value <= 1 && (props.ws.browser.kiosk || props.ws.browser.fullscreen),
)
// Packages and Docker work on desktops and single-app images (from the app's own
// terminal); proot-apps and AppImages only add desktop menu launchers.
const appsAvailable = computed(() => props.ws.workspace_type === 'desktop' || props.ws.workspace_type === 'app')
const launchersAvailable = computed(() => props.ws.workspace_type === 'desktop')

const dnsErr = computed(() => dnsError(form.custom_dns, form.dns_servers))
const pkgErr = computed(() => packagesError(form.install_packages))

const form = reactive({
  name: '',
  target_url: '',
  kiosk: false,
  kiosk_dark: false,
  kiosk_menu: false,
  ephemeral: false,
  auto_remove: false,
  use_tailscale: false,
  use_gluetun: false,
  tailscale_profile_id: null as number | null,
  gluetun_profile_id: null as number | null,
  lan_access: false,
  ts_exit_node: '',
  ts_accept_routes: true,
  ts_accept_dns: true,
  custom_dns: false,
  dns_servers: '',
  allow_sudo: false,
  inject_ssh_key: true,
  pixelflux_wayland: true,
  clear_browser_lock: false,
  gpu_accel: false,
  use_docker: false,
  shared_profile: false,
  install_packages: '',
  // Unused here (no launcher fields), but AppsFields' form type requires them.
  proot_apps: [] as string[],
  appimages: '',
})

// Stored proot_apps is a space/comma-separated string; the selector works on an array.
function parseProotApps(value: string | null): string[] {
  return value ? value.split(/[,\s]+/).filter(Boolean) : []
}

function resetFromWs() {
  form.name = props.ws.name
  form.target_url = props.ws.target_url ?? ''
  form.kiosk = props.ws.kiosk
  form.kiosk_dark = props.ws.kiosk_dark
  form.kiosk_menu = props.ws.kiosk_menu
  form.ephemeral = props.ws.ephemeral
  form.auto_remove = props.ws.auto_remove
  form.use_tailscale = props.ws.use_tailscale
  form.use_gluetun = props.ws.use_gluetun
  form.tailscale_profile_id = props.ws.tailscale_profile_id
  form.gluetun_profile_id = props.ws.gluetun_profile_id
  form.lan_access = props.ws.lan_access
  form.ts_exit_node = props.ws.ts_exit_node ?? ''
  form.ts_accept_routes = props.ws.ts_accept_routes
  form.ts_accept_dns = props.ws.ts_accept_dns
  form.custom_dns = props.ws.custom_dns
  form.dns_servers = props.ws.dns_servers ?? ''
  form.allow_sudo = props.ws.allow_sudo
  form.inject_ssh_key = props.ws.inject_ssh_key
  form.pixelflux_wayland = props.ws.pixelflux_wayland
  form.clear_browser_lock = props.ws.clear_browser_lock
  form.gpu_accel = props.ws.gpu_accel
  form.use_docker = props.ws.use_docker
  form.shared_profile = props.ws.shared_profile
  form.install_packages = props.ws.install_packages ?? ''
  form.proot_apps = parseProotApps(props.ws.proot_apps)
  form.appimages = props.ws.appimages ?? ''
}


// "Discard when stopped" only exists for ephemeral nodes — the API refuses the
// pair otherwise, since a persistent home would be destroyed on an ordinary
// halt. The checkbox is hidden when ephemeral is off, so clear the value too:
// a hidden-but-set flag would fail the launch with an error about a control the
// user cannot see.
watch(() => form.ephemeral, (on) => { if (!on) form.auto_remove = false })

async function loadLanPolicy() {
  try {
    lanPolicy.value = await workspacesApi.lanPolicy()
  } catch {
    // Non-fatal: the LAN checkbox just stays hidden if the policy can't load.
  }
  try {
    gpuPolicy.value = await workspacesApi.gpuPolicy(props.ws.zone_id)
  } catch {
    // Non-fatal: the GPU checkbox just stays hidden if the policy can't load.
  }
  try {
    dockerPolicy.value = await workspacesApi.dockerPolicy(props.ws.zone_id)
  } catch {
    // Non-fatal: the Docker checkbox just stays hidden if the policy can't load.
  }
  // Non-fatal: without profiles the Tailscale / VPN segments stay disabled.
  await Promise.all([
    usersApi.listVpnProfiles().then(v => { vpnProfiles.value = v }).catch(() => {}),
    usersApi.listTailscaleProfiles().then(t => { tsProfiles.value = t }).catch(() => {}),
  ])
}

// Re-seed the form from the workspace whenever the modal is opened.
watch(open, value => {
  if (value) {
    error.value = ''
    resetFromWs()
    loadLanPolicy()
  }
})

onMounted(() => {
  resetFromWs()
  loadLanPolicy()
})

async function handleSubmit() {
  error.value = ''
  const invalid = dnsErr.value || (appsAvailable.value && pkgErr.value)
  if (invalid) {
    error.value = invalid
    return
  }
  loading.value = true
  try {
    await store.update(props.ws.id, {
      name: form.name,
      target_url: urlCapable.value ? form.target_url : undefined,
      kiosk: urlCapable.value ? (urlCount.value <= 1 ? form.kiosk : false) : undefined,
      // Dark rendering is independent of the kiosk window (and of tab count).
      kiosk_dark: urlCapable.value ? (props.ws.browser.dark && form.kiosk_dark) : undefined,
      kiosk_menu: urlCapable.value ? (urlCount.value <= 1 ? form.kiosk_menu : false) : undefined,
      ephemeral: urlCapable.value ? form.ephemeral : undefined,
      use_tailscale: form.use_tailscale,
      use_gluetun: form.use_gluetun,
      ...(form.use_tailscale && form.tailscale_profile_id != null ? { tailscale_profile_id: form.tailscale_profile_id } : {}),
      ...(form.use_gluetun && form.gluetun_profile_id != null ? { gluetun_profile_id: form.gluetun_profile_id } : {}),
      lan_access: form.lan_access,
      ...(form.use_tailscale
        ? {
            ts_exit_node: form.ts_exit_node || undefined,
            ts_accept_routes: form.ts_accept_routes,
            ts_accept_dns: form.ts_accept_dns,
            custom_dns: false,
          }
        : {
            custom_dns: form.custom_dns,
            dns_servers: form.custom_dns ? form.dns_servers.trim() : '',
          }),
      allow_sudo: urlCapable.value ? undefined : form.allow_sudo,
      inject_ssh_key: urlCapable.value ? undefined : form.inject_ssh_key,
      pixelflux_wayland: form.pixelflux_wayland,
      clear_browser_lock: form.clear_browser_lock,
      gpu_accel: form.gpu_accel,
      use_docker: form.use_docker,
      shared_profile: form.shared_profile,
      install_packages: form.install_packages.trim(),
      // Desktops: never sent, so a save can't undo what Actions → Apps changed.
      // Other kinds: cleared, since the server refuses them there and older
      // rows may still carry them from before that rule.
      ...(launchersAvailable.value ? {} : { proot_apps: '', appimages: '' }),
    })
    open.value = false
    ui.toast('Workspace updated', 'success')
  } catch (e: any) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.form { display: flex; flex-direction: column; gap: 16px; }
.form-actions { display: flex; gap: 8px; justify-content: flex-end; }
.ts-field { padding-left: 24px; border-left: 1px solid var(--border); }
.toggles { display: flex; flex-direction: column; gap: 8px; }
.section-head {
  font-size: 12px; font-weight: 600; letter-spacing: 0.5px; color: var(--accent);
  padding-bottom: 6px; border-bottom: 1px solid var(--border);
}
.hint { font-size: 11px; line-height: 1.5; color: var(--text-muted); margin: 0; }
.apply-note {
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-muted);
  font-family: var(--font-mono);
  margin: 0;
}
.apply-note.warn { color: var(--amber); }
</style>
