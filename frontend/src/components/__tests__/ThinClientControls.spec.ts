import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ThinClientKioskStatus } from '@/types'

vi.mock('@/api/thinClients', () => ({
  thinClientsApi: { kioskStatus: vi.fn(), kioskCommand: vi.fn(), kioskCommandStatus: vi.fn() },
}))
const toast = vi.fn(() => 1)
vi.mock('@/stores/ui', () => ({ useUiStore: () => ({ toast, dismiss: vi.fn() }) }))

import { thinClientsApi } from '@/api/thinClients'
import { useAuthStore } from '@/stores/auth'
import ThinClientControls from '@/components/ThinClientControls.vue'

const ConfirmStub = { name: 'ConfirmModal', props: ['modelValue', 'title', 'message', 'confirmLabel'], template: '<div />' }

function status(over: Partial<ThinClientKioskStatus> = {}): ThinClientKioskStatus {
  return {
    name: 'Workbench', online: true, admin: false, restart_pending: false, updating: false, rebooting: false,
    os: null, upgradable: null, reboot_required: null, ...over,
  }
}

function mountAs(isAdmin: boolean) {
  const auth = useAuthStore()
  auth.user = { id: 1, username: 'alice', is_admin: isAdmin } as unknown as typeof auth.user
  return mount(ThinClientControls, { props: { wsName: 'Desk' }, global: { stubs: { ConfirmModal: ConfirmStub } } })
}

const confirmModal = (w: ReturnType<typeof mountAs>) => w.findComponent({ name: 'ConfirmModal' })

describe('ThinClientControls', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
  })

  it('gives a regular user Restart browser only, behind a warning that the session ends', async () => {
    vi.mocked(thinClientsApi.kioskStatus).mockResolvedValue(status())
    vi.mocked(thinClientsApi.kioskCommand).mockResolvedValue({ id: 5 } as never)
    const w = mountAs(false)
    await flushPromises()
    expect(w.find('[aria-label="Thin client admin actions"]').exists()).toBe(false)
    const btn = w.find('[aria-label="Restart this screen\'s browser"]')
    expect(btn.attributes('title')).toMatch(/signs you out/)

    await btn.trigger('click')
    await flushPromises()
    // Nothing is sent before the user confirms.
    expect(thinClientsApi.kioskCommand).not.toHaveBeenCalled()
    const modal = confirmModal(w)
    expect(modal.props('modelValue')).toBe(true)
    expect(modal.props('message')).toMatch(/stream disconnects/)
    expect(modal.props('message')).toMatch(/signed out of this screen/)
    expect(modal.props('message')).toMatch(/“Desk” keeps running/)

    modal.vm.$emit('confirm')
    await flushPromises()
    expect(thinClientsApi.kioskCommand).toHaveBeenCalledWith('restart_browser')
    expect(btn.attributes('disabled')).toBeDefined()
  })

  it('says when the agent is offline', async () => {
    vi.mocked(thinClientsApi.kioskStatus).mockResolvedValue(status({ online: false }))
    const w = mountAs(false)
    await flushPromises()
    await w.find('[aria-label="Restart this screen\'s browser"]').trigger('click')
    await flushPromises()
    expect(confirmModal(w).props('message')).toMatch(/agent is offline/)
  })

  it('gives an admin a dropdown with update and a confirmed reboot', async () => {
    vi.mocked(thinClientsApi.kioskStatus).mockResolvedValue(
      status({ admin: true, os: 'Debian GNU/Linux 13', upgradable: 3, reboot_required: true }),
    )
    vi.mocked(thinClientsApi.kioskCommand).mockResolvedValue({ id: 9, status: 'queued' } as never)
    const w = mountAs(true)
    await flushPromises()
    // Restart browser stays a button of its own, for everyone.
    expect(w.find('[aria-label="Restart this screen\'s browser"]').exists()).toBe(true)
    const trigger = w.find('[aria-label="Thin client admin actions"]')
    expect(trigger.find('.tc-dot').exists()).toBe(true)
    await trigger.trigger('click')
    await flushPromises()
    expect(w.emitted('menu-open')).toHaveLength(1)
    expect(w.find('.menu-head').text()).toContain('3 updates · reboot needed')
    const items = w.findAll('[role="menuitem"]')
    expect(items.map(i => i.text())).toEqual(['Update system 3', 'Reboot needed'])

    await items[1].trigger('click')
    await flushPromises()
    expect(thinClientsApi.kioskCommand).not.toHaveBeenCalled()
    expect(confirmModal(w).props('message')).toMatch(/Reboot 'Workbench'\? An update is waiting/)
    confirmModal(w).vm.$emit('confirm')
    await flushPromises()
    expect(thinClientsApi.kioskCommand).toHaveBeenCalledWith('reboot')
  })

  it('runs an update without a confirmation and follows it to the end', async () => {
    vi.useFakeTimers()
    vi.mocked(thinClientsApi.kioskStatus).mockResolvedValue(status({ admin: true, upgradable: 2 }))
    vi.mocked(thinClientsApi.kioskCommand).mockResolvedValue({ id: 9, status: 'queued' } as never)
    vi.mocked(thinClientsApi.kioskCommandStatus)
      .mockResolvedValueOnce({ id: 9, status: 'sent' } as never)
      .mockResolvedValueOnce({ id: 9, status: 'done', result: 'ok' } as never)
    const w = mountAs(true)
    await flushPromises()
    await w.find('[aria-label="Thin client admin actions"]').trigger('click')
    await flushPromises()
    await w.findAll('[role="menuitem"]')[0].trigger('click')
    await flushPromises()
    expect(thinClientsApi.kioskCommand).toHaveBeenCalledWith('apt_upgrade')
    expect(confirmModal(w).props('modelValue')).toBe(false)
    await vi.advanceTimersByTimeAsync(3000)
    await vi.advanceTimersByTimeAsync(3000)
    await flushPromises()
    expect(thinClientsApi.kioskCommandStatus).toHaveBeenCalledTimes(2)
    expect(toast).toHaveBeenCalledWith('Workbench updated', 'success', 4000)
    vi.useRealTimers()
    w.unmount()
  })

  it('disables Reboot while an update runs', async () => {
    vi.mocked(thinClientsApi.kioskStatus).mockResolvedValue(status({ admin: true, updating: true }))
    const w = mountAs(true)
    await flushPromises()
    await w.find('[aria-label="Thin client admin actions"]').trigger('click')
    await flushPromises()
    const [update, reboot] = w.findAll('[role="menuitem"]')
    expect(update.attributes('disabled')).toBeDefined()
    expect(reboot.attributes('disabled')).toBeDefined()
    expect(reboot.attributes('title')).toBe('Wait for the update to finish')
  })
})
