import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { makeImage, makeStatus } from '@/components/images/__tests__/fixtures'

vi.mock('@/api/images', () => ({
  imagesApi: {
    list: vi.fn(), manage: vi.fn(), syncStatus: vi.fn(), capabilities: vi.fn(), details: vi.fn(),
    updates: vi.fn(), sync: vi.fn(), bulk: vi.fn(), pull: vi.fn(), checkUpdates: vi.fn(),
    updateOutdated: vi.fn(), update: vi.fn(), remove: vi.fn(), removeImageOnly: vi.fn(), resolve: vi.fn(),
    checkUpdate: vi.fn(), create: vi.fn(),
  },
}))
vi.mock('@/api/zones', () => ({ zonesApi: { userList: vi.fn() } }))
const toastMock = vi.fn()
vi.mock('@/stores/ui', () => ({ useUiStore: () => ({ toast: toastMock }) }))
vi.mock('@/components/AppShell.vue', () => ({ default: { template: '<div><slot /></div>' } }))
vi.mock('@/components/BaseModal.vue', () => ({
  default: { props: ['modelValue', 'title'], template: '<div v-if="modelValue" class="modal-stub"><slot /></div>' },
}))
vi.mock('@/components/images/CatalogBrowserModal.vue', () => ({
  default: { name: 'CatalogBrowserModal', props: ['modelValue'], template: '<div class="browser-stub" />' },
}))
vi.mock('@/components/images/ImageConflictModal.vue', () => ({
  default: { name: 'ImageConflictModal', props: ['modelValue', 'image'], template: '<div />' },
}))

import { imagesApi } from '@/api/images'
import { zonesApi } from '@/api/zones'
import AdminImagesView from '@/views/AdminImagesView.vue'

const webtop = (id: number, tag: string, enabled = true) => makeImage({
  id, name: `Webtop — ${tag}`, docker_image: `lscr.io/linuxserver/webtop:${tag}`, image_type: 'desktop',
  category: 'Desktop', catalog_key: `lscr.io/linuxserver/webtop:${tag}`, base_name: 'webtop', tag, enabled,
})

let wrapper: VueWrapper | null = null
async function mountView() {
  wrapper = mount(AdminImagesView)
  await flushPromises()
  return wrapper
}
function btn(w: VueWrapper, text: string, within = '') {
  const b = w.findAll(`${within} button`.trim()).find(x => x.text().trim().startsWith(text))
  if (!b) throw new Error(`button "${text}" not found`)
  return b
}
const rowIds = (w: VueWrapper) => w.findAll('tr[data-image]').map(r => Number(r.attributes('data-image')))

describe('AdminImagesView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    vi.mocked(zonesApi.userList).mockResolvedValue([{ id: 0, name: 'Local' }])
    vi.mocked(imagesApi.manage).mockResolvedValue([
      makeImage({ id: 1 }),
      makeImage({
        id: 2, name: 'GIMP', docker_image: 'lscr.io/linuxserver/gimp:latest', image_type: 'app',
        category: 'Image Editor', enabled: false, catalog_key: 'lscr.io/linuxserver/gimp:latest', base_name: 'gimp',
      }),
      makeImage({ id: 3, name: 'My Tool', docker_image: 'ghcr.io/me/tool:1', image_type: 'app', category: null, catalog_key: null, base_name: null, upstream: null }),
    ])
    vi.mocked(imagesApi.syncStatus).mockResolvedValue(makeStatus())
    vi.mocked(imagesApi.capabilities).mockResolvedValue({ gpu: 'GPU acceleration' })
    vi.mocked(imagesApi.details).mockResolvedValue({})
    vi.mocked(imagesApi.updates).mockResolvedValue({})
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('lists every image from /images/manage, disabled ones included', async () => {
    const w = await mountView()
    expect(imagesApi.manage).toHaveBeenCalled()
    expect(imagesApi.list).not.toHaveBeenCalled()
    expect(rowIds(w)).toEqual([1, 2, 3])
    expect(w.find('tr[data-image="2"]').text()).toContain('Disabled')
    expect(w.find('tr[data-image="3"]').text()).toContain('custom')
    expect(w.find('tr[data-image="1"]').text()).not.toContain('custom')
  })

  it('shows the sync status line, the error in red, and the new-images badge', async () => {
    vi.mocked(imagesApi.syncStatus).mockResolvedValue(makeStatus({
      new_count: 4,
      last_result: { ...makeStatus().last_result!, ok: false, error: 'LSIO API timed out' },
    }))
    const w = await mountView()
    const line = w.find('[data-test="sync-status"]')
    expect(line.text()).toContain('Synced 2 h ago · next in 22 h')
    expect(line.find('.sl-error').text()).toContain('LSIO API timed out')
    expect(btn(w, 'Browse catalog').find('.new-badge').text()).toBe('4')
  })

  it('says when the schedule is off', async () => {
    vi.mocked(imagesApi.syncStatus).mockResolvedValue(makeStatus({ interval_hours: 0, next_run_at: null }))
    const w = await mountView()
    expect(w.find('[data-test="sync-status"]').text()).toContain('scheduled sync off')
  })

  it('counts images that need attention and filters to them', async () => {
    vi.mocked(imagesApi.manage).mockResolvedValue([
      makeImage({ id: 1 }),
      makeImage({ id: 2, name: 'Old', base_name: 'old', upstream: { ...makeImage().upstream!, status: 'removed' } }),
      makeImage({ id: 4, name: 'Clash', base_name: 'clash', conflicts: { name: { mine: 'Mine', upstream: 'Theirs' } } }),
    ])
    const w = await mountView()
    const attn = w.find('.sl-attention')
    expect(attn.text()).toContain('2 need attention')
    expect(w.find('tr[data-image="2"]').text()).toContain('removed upstream')
    await attn.trigger('click')
    expect(rowIds(w)).toEqual([4, 2])
  })

  it('groups variants that share a base image under a collapsible header', async () => {
    vi.mocked(imagesApi.manage).mockResolvedValue([
      webtop(10, 'ubuntu-kde'), webtop(11, 'debian-xfce', false), webtop(12, 'alpine-mate'), makeImage({ id: 1 }),
    ])
    const w = await mountView()
    const header = w.find('tr[data-group="g:webtop"]')
    expect(header.text()).toContain('Webtop')
    expect(header.text()).toContain('· 3 variants · 2 enabled')
    // Collapsed by default.
    expect(rowIds(w)).toEqual([1])
    await header.find('.group-toggle').trigger('click')
    expect(rowIds(w)).toEqual([1, 12, 11, 10])
    // The group checkbox selects every variant shown.
    await header.find('input[type="checkbox"]').setValue(true)
    expect(w.find('.bulk-bar').text()).toContain('3 selected')
  })

  it('expands groups while searching and matches name, ref and category', async () => {
    vi.mocked(imagesApi.manage).mockResolvedValue([
      webtop(10, 'ubuntu-kde'), webtop(11, 'debian-xfce'), makeImage({ id: 1 }),
      makeImage({ id: 2, name: 'GIMP', docker_image: 'lscr.io/linuxserver/gimp:latest', image_type: 'app', category: 'Image Editor', base_name: 'gimp' }),
    ])
    const w = await mountView()
    await w.find('input[type="search"]').setValue('xfce')
    expect(rowIds(w)).toEqual([11])
    expect(w.find('tr[data-group="g:webtop"]').text()).toContain('1 shown')
    await w.find('input[type="search"]').setValue('image editor')
    expect(rowIds(w)).toEqual([2])
    await w.find('input[type="search"]').setValue('linuxserver/firefox')
    expect(rowIds(w)).toEqual([1])
  })

  it('filters by type chip, status and category', async () => {
    const w = await mountView()
    await btn(w, 'App').trigger('click')
    expect(rowIds(w)).toEqual([2, 3])
    await btn(w, 'All').trigger('click')
    await w.find('select[aria-label="Status filter"]').setValue('disabled')
    expect(rowIds(w)).toEqual([2])
    await w.find('select[aria-label="Status filter"]').setValue('enabled')
    expect(rowIds(w)).toEqual([1, 3])
    await w.find('select[aria-label="Status filter"]').setValue('all')
    await w.find('select[aria-label="Category filter"]').setValue('Web Browser')
    expect(rowIds(w)).toEqual([1])
  })

  it('bulk-enables and bulk-disables the selected rows', async () => {
    vi.mocked(imagesApi.bulk).mockResolvedValue({ done: [1, 2], failed: [] })
    const w = await mountView()
    await w.find('tr[data-image="1"] input[type="checkbox"]').setValue(true)
    await w.find('tr[data-image="2"] input[type="checkbox"]').setValue(true)
    await btn(w, 'Enable', '.bulk-bar').trigger('click')
    await flushPromises()
    expect(imagesApi.bulk).toHaveBeenCalledWith([1, 2], 'enable', {})
    expect(toastMock).toHaveBeenCalledWith('Enabled 2 images', 'success')
    expect(imagesApi.manage).toHaveBeenCalledTimes(2)
  })

  it('reports per-image failures from a bulk action', async () => {
    vi.mocked(imagesApi.bulk).mockResolvedValue({ done: [1], failed: [{ id: 2, detail: 'in use' }] })
    const w = await mountView()
    await w.find('thead input[type="checkbox"]').setValue(true)
    expect(w.find('.bulk-bar').text()).toContain('3 selected')
    await btn(w, 'Disable', '.bulk-bar').trigger('click')
    await flushPromises()
    expect(imagesApi.bulk).toHaveBeenCalledWith([1, 2, 3], 'disable', {})
    expect(toastMock).toHaveBeenCalledWith('1 failed — GIMP: in use', 'error')
  })

  it('confirms a bulk delete, explains hiding, and can delete the downloads too', async () => {
    vi.mocked(imagesApi.bulk).mockResolvedValue({ done: [1, 3], failed: [] })
    const w = await mountView()
    await w.find('tr[data-image="1"] input[type="checkbox"]').setValue(true)
    await w.find('tr[data-image="3"] input[type="checkbox"]').setValue(true)
    await btn(w, 'Delete…', '.bulk-bar').trigger('click')
    expect(imagesApi.bulk).not.toHaveBeenCalled()
    const note = w.find('[data-test="bulk-hidden-note"]')
    expect(note.text()).toContain('1 of them is a catalog image')
    expect(note.text()).toContain('Browse catalog → Show hidden')
    await w.find('.check-line input').setValue(true)
    await w.find('form.delete-modal').trigger('submit')
    await flushPromises()
    expect(imagesApi.bulk).toHaveBeenCalledWith([1, 3], 'delete', { removeImage: true, zoneId: 0 })
  })

  it('bulk Update pulls each selected image', async () => {
    vi.mocked(imagesApi.pull).mockResolvedValue({ status: 'pulling' })
    const w = await mountView()
    await w.find('tr[data-image="1"] input[type="checkbox"]').setValue(true)
    await w.find('tr[data-image="2"] input[type="checkbox"]').setValue(true)
    await btn(w, 'Update', '.bulk-bar').trigger('click')
    await flushPromises()
    expect(imagesApi.pull).toHaveBeenCalledWith(1, 0)
    expect(imagesApi.pull).toHaveBeenCalledWith(2, 0)
    expect(toastMock).toHaveBeenCalledWith('Pulling 2 images on Local…', 'info')
  })

  it('shows update badges and updates all outdated images on the zone', async () => {
    vi.mocked(imagesApi.updates).mockResolvedValue({
      1: { up_to_date: false, checked_at: null, local_digest: 'a', remote_digest: 'b', detail: null },
      2: { up_to_date: true, checked_at: null, local_digest: 'a', remote_digest: 'a', detail: null },
    })
    vi.mocked(imagesApi.updateOutdated).mockResolvedValue({ queued: 1 })
    const w = await mountView()
    expect(imagesApi.updates).toHaveBeenCalledWith(0)
    expect(w.find('tr[data-image="1"] .badges').text()).toContain('update available')
    expect(w.find('tr[data-image="2"] .badges').text()).not.toContain('update available')
    await w.find('select[aria-label="Status filter"]').setValue('update')
    expect(rowIds(w)).toEqual([1])
    await w.find('select[aria-label="Status filter"]').setValue('all')
    const all = btn(w, 'Update all outdated')
    expect(all.text()).toContain('(1)')
    await all.trigger('click')
    await flushPromises()
    expect(imagesApi.updateOutdated).toHaveBeenCalledWith(0)
    expect(w.find('tr[data-image="1"]').text()).toContain('Pulling')
  })

  it('disables Update all outdated when nothing is outdated', async () => {
    const w = await mountView()
    expect(btn(w, 'Update all outdated').attributes('disabled')).toBeDefined()
  })

  it('starts a zone-wide update check', async () => {
    vi.mocked(imagesApi.checkUpdates).mockResolvedValue({ queued: 0 })
    const w = await mountView()
    await btn(w, 'Check for updates').trigger('click')
    await flushPromises()
    expect(imagesApi.checkUpdates).toHaveBeenCalledWith(0)
    expect(toastMock).toHaveBeenCalledWith('Checking 0 images on Local for updates…', 'info')
  })

  it('syncs now and reloads the table', async () => {
    vi.mocked(imagesApi.sync).mockResolvedValue({
      ...makeStatus().last_result!, added: 2, updated: 5, new_upstream: 3, total_entries: 120,
    })
    const w = await mountView()
    await btn(w, 'Sync now').trigger('click')
    await flushPromises()
    expect(imagesApi.sync).toHaveBeenCalledWith()
    expect(toastMock).toHaveBeenCalledWith('Synced — 2 added, 5 updated, 3 new upstream (120 in catalog)', 'success')
    expect(imagesApi.manage).toHaveBeenCalledTimes(2)
  })

  it('says a sync is already running on 409', async () => {
    vi.mocked(imagesApi.sync).mockRejectedValue(Object.assign(new Error('Sync already running'), { status: 409 }))
    const w = await mountView()
    await btn(w, 'Sync now').trigger('click')
    await flushPromises()
    expect(toastMock).toHaveBeenCalledWith(expect.stringContaining('already running'), 'info')
    expect(w.find('[data-test="sync-status"]').text()).toContain('Syncing')
  })

  it('explains hiding when deleting a catalog image, and keeps the download-only option', async () => {
    vi.mocked(imagesApi.removeImageOnly).mockResolvedValue(undefined)
    const w = await mountView()
    // Open the delete dialog through the view's own handler (the row menu teleports).
    ;(w.vm as any).confirmDelete(makeImage({ id: 1 }))
    await flushPromises()
    const note = w.find('[data-test="hidden-note"]')
    expect(note.text()).toContain('hides')
    expect(note.text()).toContain('Browse catalog → Show hidden')
    await btn(w, 'Delete downloaded image only').trigger('click')
    await flushPromises()
    expect(imagesApi.removeImageOnly).toHaveBeenCalledWith(1, 0)
  })

  it('does not mention hiding for a custom image and removes it with its download', async () => {
    vi.mocked(imagesApi.remove).mockResolvedValue(undefined)
    const w = await mountView()
    ;(w.vm as any).confirmDelete(makeImage({ id: 3, catalog_key: null }))
    await flushPromises()
    expect(w.find('[data-test="hidden-note"]').exists()).toBe(false)
    await btn(w, 'Remove entry').trigger('click')
    await flushPromises()
    expect(imagesApi.remove).toHaveBeenCalledWith(3, true, 0)
    expect(rowIds(w)).toEqual([1, 2])
  })

  it('opens the resolve dialog from a conflict badge', async () => {
    const clash = makeImage({ id: 1, conflicts: { name: { mine: 'Mine', upstream: 'Theirs' } } })
    vi.mocked(imagesApi.manage).mockResolvedValue([clash])
    const w = await mountView()
    await w.find('tr[data-image="1"] .badge-btn').trigger('click')
    const modal = w.findComponent({ name: 'ImageConflictModal' })
    expect(modal.props('modelValue')).toBe(true)
    expect(modal.props('image')).toMatchObject({ id: 1 })
  })

  it('mounts Browse catalog lazily on first open', async () => {
    const w = await mountView()
    expect(w.find('.browser-stub').exists()).toBe(false)
    await btn(w, 'Browse catalog').trigger('click')
    expect(w.find('.browser-stub').exists()).toBe(true)
  })

  it('edits an image with only the changed fields and capability overrides', async () => {
    const img = makeImage({ id: 1 })
    vi.mocked(imagesApi.manage).mockResolvedValue([img])
    vi.mocked(imagesApi.update).mockResolvedValue({ ...img, name: 'Firefox ESR' })
    const w = await mountView()
    ;(w.vm as any).openEdit(img)
    await flushPromises()
    await w.find('#img-name').setValue('Firefox ESR')
    const gpu = w.find('[role="radiogroup"][aria-label="GPU"]')
    await gpu.findAll('button')[1].trigger('click')
    await w.find('form.form').trigger('submit')
    await flushPromises()
    expect(imagesApi.update).toHaveBeenCalledWith(1, { name: 'Firefox ESR', capabilities: { gpu: true } })
    expect(w.find('tr[data-image="1"]').text()).toContain('Firefox ESR')
  })
})
