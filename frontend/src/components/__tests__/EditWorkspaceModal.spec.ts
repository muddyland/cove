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
