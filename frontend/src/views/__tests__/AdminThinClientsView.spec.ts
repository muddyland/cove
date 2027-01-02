import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ThinClient, ThinClientCommand } from '@/types'

vi.mock('@/api/thinClients', () => ({
  thinClientsApi: {
    list: vi.fn(), screenshot: vi.fn(), workspaceOptions: vi.fn(), update: vi.fn(),
    command: vi.fn(), commands: vi.fn(),
  },
}))
const { toast } = vi.hoisted(() => ({ toast: vi.fn() }))
vi.mock('@/stores/ui', () => ({ useUiStore: () => ({ toast }) }))
vi.mock('@/components/AppShell.vue', () => ({ default: { template: '<div><slot /></div>' } }))
vi.mock('@/components/BaseModal.vue', () => ({
  default: { props: ['modelValue'], template: '<div v-if="modelValue"><slot /></div>' },
}))
// Encoding is deferred and released by the test, so two encodes can overlap the
// way two real FileReader reads do.
const encodes: Record<string, () => void> = {}
vi.mock('@/utils/dataUrl', () => ({
  toDataUrl: (b: { tag: string }) =>
    new Promise<string>(resolve => { encodes[b.tag] = () => resolve(`data:image/png;base64,${b.tag}`) }),
}))

import { thinClientsApi } from '@/api/thinClients'
import AdminThinClientsView from '@/views/AdminThinClientsView.vue'

function device(id: number, name: string, state: Record<string, unknown> = {}): ThinClient {
  return {
    id, public_id: `p${id}`, name, location: null, status: 'enrolled', online: true,
    enrolled_at: null, last_seen_at: null, created_at: '2026-10-01T00:00:00Z',
    policy: {} as ThinClient['policy'], policy_version: 1, applied_policy_version: 1,
    state: { os: 'Debian GNU/Linux 13 (trixie)', ...state } as ThinClient['state'],
    session_username: null, session_started_at: null, keep_awake_until: null, bound_at: null,
    screenshot_at: '2026-10-30T00:00:00Z', pending_commands: 0, latest_agent_version: null,
  }
}

describe('AdminThinClientsView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
  })

  it('shows every screenshot when they finish loading out of order', async () => {
    vi.mocked(thinClientsApi.list).mockResolvedValue([device(1, 'Lounge'), device(2, 'Desk')])
    // The first device's screenshot arrives last: before the fix, the second
    // load's write was overwritten by a stale copy of the map.
    const pending: Record<number, (b: unknown) => void> = {}
    vi.mocked(thinClientsApi.screenshot).mockImplementation(
      (id: number) => new Promise(resolve => { pending[id] = resolve as (b: unknown) => void }) as Promise<Blob>,
    )
    const wrapper = mount(AdminThinClientsView)
    await flushPromises()
    // Both downloads land, both encodes are in flight, and they finish in
    // reverse order.
    pending[1]({ tag: 'one' })
    pending[2]({ tag: 'two' })
    await flushPromises()
    encodes.two()
    await flushPromises()
    encodes.one()
    await flushPromises()
    const srcs = wrapper.findAll('article .shot img').map(i => i.attributes('src'))
    expect(srcs.sort()).toEqual(['data:image/png;base64,one', 'data:image/png;base64,two'])
    wrapper.unmount()
  })

  it('spaces the system facts and keeps the full line in a tooltip', async () => {
    vi.mocked(thinClientsApi.list).mockResolvedValue([device(1, 'Desk', { upgradable: 7, reboot_required: true })])
    vi.mocked(thinClientsApi.screenshot).mockResolvedValue(null as unknown as Blob)
    const wrapper = mount(AdminThinClientsView)
    await flushPromises()
    const dd = wrapper.findAll('dd').find(d => d.text().includes('updates'))!
    expect(dd.text().replace(/\s+/g, ' ')).toContain('(trixie) · 7 updates · reboot needed')
    expect(dd.attributes('title')).toBe('Debian GNU/Linux 13 (trixie) · 7 updates · reboot needed')
    wrapper.unmount()
  })

  it.each([
    ['Wake', 'screen_on', false],
    ['Sleep', 'screen_off', true],
  ] as const)('reports %s as requested even when readback has not changed', async (action, kind, observed) => {
    vi.useFakeTimers()
    const c = { ...device(1, 'Desk', { display_on: observed }), screenshot_at: null }
    vi.mocked(thinClientsApi.list).mockResolvedValue([c])
    const queued: ThinClientCommand = {
      id: 7, kind, args: {}, status: 'queued', result: null, created_by: null,
      created_at: c.created_at, sent_at: null, finished_at: null,
    }
    vi.mocked(thinClientsApi.command).mockResolvedValue(queued)
    vi.mocked(thinClientsApi.commands).mockResolvedValue([{ ...queued, status: 'done' }])
    const wrapper = mount(AdminThinClientsView)
    try {
      await flushPromises()
      const button = () => wrapper.findAll('button').find(b => b.text() === action)
      await button()!.trigger('click')
      await vi.advanceTimersByTimeAsync(1500)
      expect(thinClientsApi.command).toHaveBeenCalledWith(c.id, kind, {})
      expect(thinClientsApi.list).toHaveBeenCalledTimes(2)
      expect(button()).toBeDefined() // the device still reports the opposite power state
      expect(toast.mock.calls).toEqual([[`Desk: ${action} requested`, 'success']])
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('sets both idle times and says when screen off beats the screensaver', async () => {
    const c = device(1, 'Desk')
    c.policy = { screensaver_minutes: 5, screen_off_minutes: 15, signout_minutes: 30, extra_allowed_hosts: [] } as unknown as ThinClient['policy']
    vi.mocked(thinClientsApi.list).mockResolvedValue([c])
    vi.mocked(thinClientsApi.screenshot).mockResolvedValue(null as unknown as Blob)
    vi.mocked(thinClientsApi.workspaceOptions).mockResolvedValue([])
    vi.mocked(thinClientsApi.update).mockResolvedValue(c)
    const wrapper = mount(AdminThinClientsView)
    await flushPromises()
    await wrapper.findAll('button').find(b => /settings/i.test(`${b.text()} ${b.attributes('title')}`))!.trigger('click')
    await flushPromises()
    const saver = wrapper.find<HTMLSelectElement>('.screensaver-after')
    const off = wrapper.find<HTMLSelectElement>('.screen-off-after')
    expect([saver.element.value, off.element.value]).toEqual(['5', '15'])
    const note = () => wrapper.find('.screensaver-note').exists()
    // [screensaver, screen off] → is the screensaver ever shown?
    for (const [s, o, never] of [[5, 15, false], [15, 15, true], [30, 15, true], [30, 0, false], [0, 15, false]] as const) {
      await saver.setValue(s)
      await off.setValue(o)
      expect([s, o, note()]).toEqual([s, o, never])
    }
    wrapper.unmount()
  })
})
