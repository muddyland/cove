import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import type { Workspace } from '@/types'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

import WorkspaceCard from '@/components/WorkspaceCard.vue'
import { useWorkspacesStore } from '@/stores/workspaces'
import { capsFor } from '@/test-utils/capabilities'

function ws(over: Partial<Workspace> = {}): Workspace {
  return {
    id: 1, public_id: 'p1', user_id: 1, name: 'Desk', status: 'running', workspace_type: 'desktop',
    zone_id: 0, zone_name: 'Local', image_id: 1, image_name: 'Ubuntu', image_logo: null,
    connectable: true, ephemeral: false, auto_remove: false, use_gluetun: false, use_tailscale: false,
    created_at: '2026-11-23T10:00:00', started_at: '2026-11-23T10:00:00', stopped_at: null,
    error_message: null, preview_at: null, favicon_at: null, pull_progress: null, runtime_extended_at: null,
    capabilities: capsFor('desktop'),
    ...over,
  } as unknown as Workspace
}

const STUBS = {
  EditWorkspaceModal: true, CloneModal: true, MigrateModal: true, DiagnosticsModal: true,
  ProotAppsModal: true,
  ConfirmModal: { name: 'ConfirmModal', props: ['modelValue', 'title', 'message'], template: '<div />' },
}

function mountCard(w: Workspace) {
  return mount(WorkspaceCard, { props: { ws: w }, global: { stubs: STUBS } })
}

describe('WorkspaceCard actions row', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('shows icon-only Connect, Stop and Actions on a running workspace', () => {
    const card = mountCard(ws())
    const buttons = card.findAll('.card-actions > .btn, .card-actions .actions-trigger')
    expect(buttons.map(b => b.attributes('aria-label'))).toEqual(['Connect', 'Stop', 'Actions'])
    // Their tooltips (titles, drawn by TooltipLayer).
    expect(buttons.map(b => b.attributes('title'))).toEqual(['Connect', 'Stop', 'Actions'])
    for (const b of buttons) expect(b.text().trim()).toBe('')
    expect(buttons[0].classes()).toContain('connect-action')
    // Stop is amber (warn), not the grey of Actions.
    expect(buttons[1].classes()).toEqual(expect.arrayContaining(['stop-action', 'warn']))
    // Stop isn't offered twice.
    expect(card.findAll('.action-item').map(b => b.text())).not.toContain('Stop')
  })

  it('stops a plain workspace at once, and asks first when that would lose something', async () => {
    const plain = mountCard(ws())
    const stop = vi.spyOn(useWorkspacesStore(), 'stop').mockResolvedValue(undefined as never)
    await plain.find('.stop-action').trigger('click')
    expect(stop).toHaveBeenCalledWith(1)

    stop.mockClear()
    const busy = mountCard(ws({ in_use_by: 'Desk (thin client)', ephemeral: true }))
    await busy.find('.stop-action').trigger('click')
    expect(stop).not.toHaveBeenCalled()
    const confirm = busy.findAllComponents({ name: 'ConfirmModal' }).find(m => m.props('title') === 'Stop workspace')!
    expect(confirm.props('modelValue')).toBe(true)
    expect(confirm.props('message')).toContain('open on Desk (thin client)')
    expect(confirm.props('message')).toContain('ephemeral')
    confirm.vm.$emit('confirm')
    await Promise.resolve()
    expect(stop).toHaveBeenCalledWith(1)
  })

  it('names Start and Restart the same way', () => {
    const stopped = mountCard(ws({ status: 'stopped', connectable: false }))
    expect(stopped.find('.primary-action').attributes('aria-label')).toBe('Start')
    expect(stopped.find('.stop-action').exists()).toBe(false)
    expect(mountCard(ws({ status: 'error', connectable: false })).find('.primary-action').attributes('title')).toBe('Restart')
  })

  it('says where a running workspace is in use, and nothing otherwise', () => {
    const inUse = mountCard(ws({ in_use_by: 'Desk (thin client)', in_use_since: '2026-11-23T10:05:00' }))
    expect(inUse.find('.in-use').text()).toBe('In use by Desk (thin client)')
    expect(mountCard(ws()).find('.in-use').exists()).toBe(false)
    expect(mountCard(ws({ status: 'stopped', in_use_by: 'stale' })).find('.in-use').exists()).toBe(false)
  })
})

describe('WorkspaceCard setting chips', () => {
  beforeEach(() => setActivePinia(createPinia()))

  // What a sighted user reads on the chip: everything but the screen-reader label.
  function visible(chip: ReturnType<ReturnType<typeof mountCard>['find']>) {
    const label = chip.find('.chip-label')
    return chip.text().replace(label.exists() ? label.text() : '', '').trim()
  }

  it('shows icons only, with the feature name in the tooltip and for screen readers', () => {
    const card = mountCard(ws({
      ephemeral: true, lan_access: true, use_docker: true, gpu_accel: true, allow_sudo: true,
    } as Partial<Workspace>))
    const chips = card.findAll('.chips > .chip')
    expect(chips.map(c => c.find('.chip-label').text())).toEqual(['Direct', 'Ephemeral', 'LAN', 'sudo', 'Docker', 'GPU'])
    for (const c of chips) {
      expect(visible(c)).toBe('')
      expect(c.classes()).toContain('icon-only')
      expect(c.attributes('title')!.startsWith(c.find('.chip-label').text() + ' · ')).toBe(true)
    }
    // Ephemeral keeps its amber; LAN and Docker get their own colours.
    expect(chips[1].classes()).toContain('warn')
    expect(chips[2].classes()).toContain('lan')
    expect(chips[4].classes()).toContain('docker')
  })

  it('keeps only the profile name visible on VPN and Tailscale chips', () => {
    const vpn = mountCard(ws({ use_gluetun: true, routing_profile_name: 'Solid Mullet' } as Partial<Workspace>)).find('.chip.vpn')
    expect(visible(vpn)).toBe('Solid Mullet')
    expect(vpn.attributes('title')).toBe('VPN · profile “Solid Mullet”')

    const ts = mountCard(ws({
      use_tailscale: true, routing_profile_name: 'headscale', ts_exit_node: '100.64.0.2',
    } as Partial<Workspace>)).find('.chip.ts')
    // The exit node moves into the tooltip.
    expect(visible(ts)).toBe('headscale')
    expect(ts.attributes('title')).toBe('Tailscale · profile “headscale” · exit node 100.64.0.2')

    // Without a profile they are icon-only too.
    const bare = mountCard(ws({ use_gluetun: true, routing_profile_name: null } as Partial<Workspace>)).find('.chip.vpn')
    expect(visible(bare)).toBe('')
    expect(bare.classes()).toContain('icon-only')
  })
})

describe('WorkspaceCard Apps action', () => {
  beforeEach(() => setActivePinia(createPinia()))
  const items = (w: Workspace) => mountCard(w).findAll('.action-item').map(b => b.text())

  it('follows the image\'s launchers capability, not the workspace type', () => {
    expect(items(ws())).toContain('Apps')
    expect(items(ws({ capabilities: capsFor('desktop', null, { launchers: false }) }))).not.toContain('Apps')
    expect(items(ws({ workspace_type: 'app', capabilities: capsFor('app') }))).not.toContain('Apps')
    expect(items(ws({ workspace_type: 'app', capabilities: capsFor('app', null, { launchers: true }) }))).toContain('Apps')
    // Only while running.
    expect(items(ws({ status: 'stopped' }))).not.toContain('Apps')
  })

  it('mounts the Apps dialog only where launchers exist', () => {
    const has = (w: Workspace) => mountCard(w).findComponent({ name: 'ProotAppsModal' }).exists()
    expect(has(ws())).toBe(true)
    expect(has(ws({ capabilities: capsFor('desktop', null, { launchers: false }) }))).toBe(false)
  })
})
