import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { Workspace } from '@/types'

vi.mock('@/api/proot', () => ({
  prootApi: { list: vi.fn() },
}))

vi.mock('@/api/users', () => ({
  usersApi: {
    listVpnProfiles: vi.fn().mockResolvedValue([]),
    listTailscaleProfiles: vi.fn().mockResolvedValue([]),
  },
}))

vi.mock('@/api/workspaces', () => ({
  workspacesApi: { lanPolicy: vi.fn(), gpuPolicy: vi.fn(), dockerPolicy: vi.fn() },
}))

const updateMock = vi.fn()
vi.mock('@/stores/workspaces', () => ({
  useWorkspacesStore: () => ({ update: updateMock }),
}))

const toastMock = vi.fn()
vi.mock('@/stores/ui', () => ({
  useUiStore: () => ({ toast: toastMock }),
}))

// BaseModal just renders its default slot.
vi.mock('@/components/BaseModal.vue', () => ({
  default: { template: '<div><slot /></div>' },
}))

import { prootApi } from '@/api/proot'
import { workspacesApi } from '@/api/workspaces'
import EditWorkspaceModal from '@/components/EditWorkspaceModal.vue'
import { browserOf, capsFor } from '@/test-utils/capabilities'

const desktopWs: Workspace = {
  id: 42,
  public_id: 'abc',
  user_id: 1,
  name: 'My Desktop',
  status: 'stopped',
  workspace_type: 'desktop',
  container_id: null,
  container_name: null,
  zone_id: 0,
  zone_name: 'Local',
  image_id: 7,
  image_name: 'Ubuntu Desktop',
  image_logo: null,
  target_url: null,
  kiosk: false,
  kiosk_dark: false,
  kiosk_menu: false,
  stream_url: null,
  created_at: '2026-01-01T00:00:00Z',
  started_at: null,
  stopped_at: null,
  error_message: null,
  preview_at: null,
  connectable: false,
  browser: { kiosk: false, fullscreen: false, dark: false },
  capabilities: capsFor('desktop'),
  favicon_at: null,
  use_tailscale: false,
  use_gluetun: false,
  tailscale_profile_id: null,
  gluetun_profile_id: null,
  routing_profile_name: null,
  ephemeral: false,
  auto_remove: false,
  lan_access: false,
  ts_exit_node: null,
  ts_accept_routes: true,
  ts_accept_dns: true,
  custom_dns: false,
  dns_servers: null,
  install_packages: null,
  proot_apps: null,
  appimages: null,
  allow_sudo: true,
  inject_ssh_key: true,
  pixelflux_wayland: true,
  clear_browser_lock: false,
  gpu_accel: false,
  use_docker: false,
  shared_profile: false,
  pull_progress: null,
  runtime_extended_at: null,
}

describe('EditWorkspaceModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    vi.mocked(prootApi.list).mockResolvedValue({ apps: ['firefox'] })
    vi.mocked(workspacesApi.lanPolicy).mockResolvedValue({ enabled: false, subnets: [] })
    vi.mocked(workspacesApi.gpuPolicy).mockResolvedValue({ enabled: false })
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: false })
    updateMock.mockResolvedValue({ ...desktopWs })
  })

  it('pre-fills from the workspace and sends changed fields on save', async () => {
    const wrapper = mount(EditWorkspaceModal, {
      props: { modelValue: true, ws: desktopWs },
    })
    await flushPromises()

    const nameInput = wrapper.find('input').element as HTMLInputElement
    expect(nameInput.value).toBe('My Desktop')

    await wrapper.find('input').setValue('Renamed')
    await wrapper.find('form').trigger('submit.prevent')
    await flushPromises()

    expect(updateMock).toHaveBeenCalledOnce()
    const [id, payload] = updateMock.mock.calls[0]
    expect(id).toBe(42)
    expect(payload.name).toBe('Renamed')
    expect(payload.use_tailscale).toBe(false)
    expect(payload).not.toHaveProperty('ts_exit_node')
    expect(toastMock).toHaveBeenCalledWith('Workspace updated', 'success')
  })
})

describe('Apps fields by workspace kind', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    vi.mocked(prootApi.list).mockResolvedValue({ apps: ['firefox'] })
    vi.mocked(workspacesApi.lanPolicy).mockResolvedValue({ enabled: false, subnets: [] })
    vi.mocked(workspacesApi.gpuPolicy).mockResolvedValue({ enabled: false })
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: false })
    updateMock.mockResolvedValue({ ...desktopWs })
  })

  it('offers packages but not launchers on an app, and clears stale launchers on save', async () => {
    const appWs: Workspace = {
      ...desktopWs,
      workspace_type: 'app',
      capabilities: capsFor('app'),
      install_packages: 'git',
      proot_apps: 'firefox',
      appimages: 'https://x.io/A.AppImage',
    }
    const wrapper = mount(EditWorkspaceModal, { props: { modelValue: true, ws: appWs } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('Install packages')
    expect(text).not.toContain('proot-apps')
    expect(text).not.toContain('AppImage')

    await wrapper.find('form').trigger('submit.prevent')
    await flushPromises()
    const [, payload] = updateMock.mock.calls[0]
    expect(payload.install_packages).toBe('git')
    expect(payload.proot_apps).toBe('')
    expect(payload.appimages).toBe('')
  })

  it('leaves desktop launchers to Actions → Apps and never overwrites them', async () => {
    const wrapper = mount(EditWorkspaceModal, {
      props: { modelValue: true, ws: { ...desktopWs, proot_apps: 'firefox', appimages: 'https://x.io/A.AppImage' } },
    })
    await flushPromises()
    // No picker or URL box, just a pointer to the Apps manager.
    expect(wrapper.find('textarea[placeholder*="AppImage"]').exists()).toBe(false)
    expect(wrapper.find('input[placeholder*="Search proot"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('AppImage apps')
    expect(wrapper.get('[data-test="apps-pointer"]').text()).toContain('Actions → Apps')
    expect(wrapper.text()).toContain('Install packages')
    await wrapper.find('form').trigger('submit.prevent')
    await flushPromises()
    // Not sent at all, so lists changed from the Apps manager survive a save.
    const payload = updateMock.mock.calls[0][1]
    expect('proot_apps' in payload).toBe(false)
    expect('appimages' in payload).toBe(false)
  })
})

describe('auto_remove ("discard when stopped")', () => {
  const browserWs: Workspace = {
    ...desktopWs,
    workspace_type: 'browser',
    capabilities: capsFor('browser', 'CHROME_CLI'),
    browser: browserOf(capsFor('browser', 'CHROME_CLI')),
    target_url: 'https://example.com',
    ephemeral: true,
    auto_remove: true,
  }

  beforeEach(() => {
    vi.mocked(prootApi.list).mockResolvedValue({ apps: [] })
    vi.mocked(workspacesApi.lanPolicy).mockResolvedValue({ enabled: false, subnets: [] } as never)
    vi.mocked(workspacesApi.gpuPolicy).mockResolvedValue({ enabled: false, available: false } as never)
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: false } as never)
  })

  it('is cleared when ephemeral is switched off', async () => {
    // The checkbox is hidden once ephemeral is off, so a value left set would
    // fail the save with an error about a control the user cannot see.
    const wrapper = mount(EditWorkspaceModal, {
      props: { modelValue: true, ws: browserWs },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as { form: { ephemeral: boolean; auto_remove: boolean } }
    expect(vm.form.auto_remove).toBe(true)

    vm.form.ephemeral = false
    await flushPromises()

    expect(vm.form.auto_remove).toBe(false)
  })
})

describe('Docker-in-Docker on a remote zone', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    vi.mocked(prootApi.list).mockResolvedValue({ apps: [] })
    vi.mocked(workspacesApi.lanPolicy).mockResolvedValue({ enabled: false, subnets: [] })
    vi.mocked(workspacesApi.gpuPolicy).mockResolvedValue({ enabled: false })
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: false })
    updateMock.mockResolvedValue({ ...desktopWs })
  })

  it('asks for the policies of the workspace\'s own zone', async () => {
    mount(EditWorkspaceModal, { props: { modelValue: true, ws: { ...desktopWs, zone_id: 3 } } })
    await flushPromises()
    expect(workspacesApi.gpuPolicy).toHaveBeenCalledWith(3)
    expect(workspacesApi.dockerPolicy).toHaveBeenCalledWith(3)
  })

  it('shows the Docker toggle on a DinD workspace whose zone lacks DinD, so it can be turned off', async () => {
    // A workspace migrated with DinD on used to hide the toggle (zone != 0) yet
    // still send use_docker: true, so every save failed.
    const ws = { ...desktopWs, zone_id: 3, zone_name: 'Z', use_docker: true }
    const wrapper = mount(EditWorkspaceModal, { props: { modelValue: true, ws } })
    await flushPromises()
    expect(wrapper.text()).toContain("isn't enabled on this workspace's zone")

    const vm = wrapper.vm as unknown as { form: { use_docker: boolean } }
    vm.form.use_docker = false
    await wrapper.find('form').trigger('submit.prevent')
    await flushPromises()
    expect(updateMock.mock.calls[0][1].use_docker).toBe(false)
  })

  it('offers Docker on a remote zone that allows it', async () => {
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: true })
    const wrapper = mount(EditWorkspaceModal, {
      props: { modelValue: true, ws: { ...desktopWs, zone_id: 3 } },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('nested daemon')
    expect(wrapper.text()).not.toContain("isn't enabled on this workspace's zone")
  })
})

// A toggle's own label (its hint sits outside the switch and may mention others).
function hasToggle(wrapper: { findAll: (s: string) => { text: () => string }[] }, label: string) {
  return wrapper.findAll('[role="switch"]').some(t => t.text().trim().startsWith(label))
}

describe('options follow the image capabilities', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    vi.mocked(prootApi.list).mockResolvedValue({ apps: [] })
    vi.mocked(workspacesApi.lanPolicy).mockResolvedValue({ enabled: false, subnets: [] })
    vi.mocked(workspacesApi.gpuPolicy).mockResolvedValue({ enabled: true })
    vi.mocked(workspacesApi.dockerPolicy).mockResolvedValue({ enabled: true })
    updateMock.mockResolvedValue({ ...desktopWs })
  })

  async function open(ws: Workspace) {
    const wrapper = mount(EditWorkspaceModal, { props: { modelValue: true, ws } })
    await flushPromises()
    return wrapper
  }
  async function save(wrapper: Awaited<ReturnType<typeof open>>) {
    await wrapper.find('form').trigger('submit.prevent')
    await flushPromises()
    return updateMock.mock.calls[0][1]
  }

  it('offers the URL and the engine\'s window options on a browser with a start-URL hook', async () => {
    const caps = capsFor('browser', 'CHROME_CLI')
    const wrapper = await open({
      ...desktopWs, workspace_type: 'browser', capabilities: caps, browser: browserOf(caps), target_url: 'https://a.io',
    })
    expect(wrapper.find('textarea[placeholder="https://example.com"]').exists()).toBe(true)
    expect(hasToggle(wrapper, 'Kiosk mode')).toBe(true)
    expect(hasToggle(wrapper, 'Dark mode')).toBe(true)
    expect(hasToggle(wrapper, 'Clear stale browser lock')).toBe(true)
    expect(hasToggle(wrapper, 'Allow sudo')).toBe(false)
    const payload = await save(wrapper)
    expect(payload.target_url).toBe('https://a.io')
    expect(payload.allow_sudo).toBeUndefined()
  })

  it('hides the URL and window options on a browser without one (Zen), which stays a browser', async () => {
    const zen: Workspace = { ...desktopWs, workspace_type: 'browser', capabilities: capsFor('browser'), allow_sudo: false }
    const wrapper = await open(zen)
    expect(wrapper.find('textarea[placeholder="https://example.com"]').exists()).toBe(false)
    expect(hasToggle(wrapper, 'Kiosk mode')).toBe(false)
    expect(hasToggle(wrapper, 'Start full-screen')).toBe(false)
    expect(hasToggle(wrapper, 'Dark mode')).toBe(false)
    // Still a browser: ephemeral sessions and the profile lock, no permissions or Apps.
    expect(hasToggle(wrapper, 'Ephemeral')).toBe(true)
    expect(hasToggle(wrapper, 'Clear stale browser lock')).toBe(true)
    expect(hasToggle(wrapper, 'Inject my SSH key')).toBe(false)
    expect(wrapper.text()).not.toContain('Install packages')
    const payload = await save(wrapper)
    expect(payload.target_url).toBeUndefined()
    expect(payload.kiosk).toBeUndefined()
    expect(payload.kiosk_dark).toBeUndefined()
  })

  it('drops the Apps pointer and clears launchers when the image has none', async () => {
    const wrapper = await open({
      ...desktopWs, capabilities: capsFor('desktop', null, { launchers: false }), proot_apps: 'firefox',
    })
    expect(wrapper.find('[data-test="apps-pointer"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Install packages')
    const payload = await save(wrapper)
    expect(payload.proot_apps).toBe('')
    expect(payload.appimages).toBe('')
  })

  it('hides packages, Docker, Wayland, GPU and the shared profile the image lacks', async () => {
    const caps = capsFor('desktop', null, { packages: false, docker: false, wayland: false, shared_profile: false })
    const wrapper = await open({ ...desktopWs, capabilities: caps, install_packages: 'git' })
    const text = wrapper.text()
    expect(text).not.toContain('Install packages')
    expect(hasToggle(wrapper, 'Docker (dev)')).toBe(false)
    expect(hasToggle(wrapper, 'Wayland streaming')).toBe(false)
    expect(hasToggle(wrapper, 'GPU acceleration')).toBe(false)
    expect(hasToggle(wrapper, 'Shared profile')).toBe(false)
    // Launchers stay (Actions → Apps), and so do permissions.
    expect(wrapper.find('[data-test="apps-pointer"]').exists()).toBe(true)
    expect(hasToggle(wrapper, 'Allow sudo')).toBe(true)
    const payload = await save(wrapper)
    expect(payload.install_packages).toBeUndefined()
    expect(payload.use_docker).toBeUndefined()
    expect(payload.pixelflux_wayland).toBeUndefined()
    expect(payload.gpu_accel).toBeUndefined()
    expect(payload.shared_profile).toBeUndefined()
    expect(payload.allow_sudo).toBe(true)
  })

  it('shows them all on a default desktop', async () => {
    const wrapper = await open(desktopWs)
    expect(wrapper.text()).toContain('Install packages')
    for (const label of ['Docker (dev)', 'Wayland streaming', 'GPU acceleration', 'Shared profile', 'Allow sudo']) {
      expect(hasToggle(wrapper, label)).toBe(true)
    }
    expect(hasToggle(wrapper, 'Clear stale browser lock')).toBe(false)
  })
})
