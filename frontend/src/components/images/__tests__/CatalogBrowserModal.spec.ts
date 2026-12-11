import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { makeEntry, makeStatus } from './fixtures'
import type { CatalogEntry } from '@/types'

vi.mock('@/api/images', () => ({
  imagesApi: { catalog: vi.fn(), catalogAdd: vi.fn(), catalogHide: vi.fn(), sync: vi.fn(), syncStatus: vi.fn() },
}))
const toastMock = vi.fn()
vi.mock('@/stores/ui', () => ({ useUiStore: () => ({ toast: toastMock }) }))
vi.mock('@/components/BaseModal.vue', () => ({
  default: { props: ['modelValue', 'title', 'width'], template: '<div v-if="modelValue" class="modal" :data-width="width"><slot /></div>' },
}))

import { imagesApi } from '@/api/images'
import CatalogBrowserModal from '../CatalogBrowserModal.vue'

const webtop = (tag: string, desc: string, over: Partial<CatalogEntry> = {}) => makeEntry({
  key: `lscr.io/linuxserver/webtop:${tag}`, base_name: 'webtop', tag, tag_desc: desc,
  name: `Webtop — ${desc}`, image_type: 'desktop', category: ['Desktop'], ...over,
})

const ENTRIES: CatalogEntry[] = [
  makeEntry(),
  makeEntry({
    key: 'lscr.io/linuxserver/gimp:latest', base_name: 'gimp', name: 'GIMP', image_type: 'app',
    category: ['Image Editor'], description: 'Image editor', is_new: true, github_url: 'https://github.com/linuxserver/docker-gimp',
  }),
  makeEntry({
    key: 'lscr.io/linuxserver/chromium:latest', base_name: 'chromium', name: 'Chromium',
    image_id: 7, image_enabled: false, featured: true,
  }),
  makeEntry({ key: 'lscr.io/linuxserver/old:latest', base_name: 'old', name: 'Old App', image_type: 'app', category: ['Tools'], hidden: true, status: 'removed' }),
  webtop('ubuntu-kde', 'KDE Ubuntu', { image_id: 3, image_enabled: true, featured: true }),
  webtop('debian-xfce', 'XFCE Debian'),
  webtop('alpine-i3', 'i3 Alpine', { hidden: true }),
]

let wrapper: VueWrapper | null = null
async function open(entries = ENTRIES) {
  vi.mocked(imagesApi.catalog).mockResolvedValue({ entries, sync: makeStatus({ new_count: 1 }) })
  wrapper = mount(CatalogBrowserModal, { props: { modelValue: true } })
  await flushPromises()
  return wrapper
}
const card = (w: VueWrapper, id: string) => w.find(`.c-card[data-key="${id}"]`)
const cardIds = (w: VueWrapper) => w.findAll('.c-card').map(c => c.attributes('data-key'))
const btn = (scope: ReturnType<VueWrapper['find']>, text: string) => {
  const b = scope.findAll('button').find(x => x.text().trim().startsWith(text))
  if (!b) throw new Error(`button "${text}" not found`)
  return b
}

describe('CatalogBrowserModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(imagesApi.catalogAdd).mockResolvedValue({ added: [], skipped: [] })
    vi.mocked(imagesApi.catalogHide).mockResolvedValue({ updated: 1 })
  })
  afterEach(() => { wrapper?.unmount(); wrapper = null })

  it('is wide, shows the sync status and emits it', async () => {
    const w = await open()
    expect(w.find('.modal').attributes('data-width')).toBe('1000px')
    expect(w.find('.b-sync').text()).toContain('Synced 2 h ago · next in 22 h')
    expect(w.emitted('status')![0][0]).toMatchObject({ new_count: 1 })
  })

  it('shows one card per image, desktop tags grouped as variants, hidden ones left out', async () => {
    const w = await open()
    // New first, then featured, then by name.
    expect(cardIds(w)).toEqual(['lscr.io/linuxserver/gimp:latest', 'lscr.io/linuxserver/chromium:latest', 'webtop', 'lscr.io/linuxserver/firefox:latest'])
    const wt = card(w, 'webtop')
    expect(wt.find('.c-name').text()).toBe('Webtop')
    expect(wt.findAll('.variant').map(v => v.text())).toEqual(['KDE Ubuntu', 'XFCE Debian'])
    expect(wt.find('.variant.added').attributes('disabled')).toBeDefined()
    expect(wt.text()).toContain('1 in catalog')
  })

  it('renders cards like the launch wizard: logo, type, category, clamped description, arch, links', async () => {
    const w = await open()
    const ff = card(w, 'lscr.io/linuxserver/firefox:latest')
    expect(ff.find('.c-logo').exists()).toBe(true)
    expect(ff.find('.c-type').text()).toBe('browser')
    expect(ff.find('.c-cat').text()).toBe('Web Browser')
    expect(ff.find('.c-desc').text()).toContain('Mozilla Firefox')
    expect(ff.findAll('.arch').map(a => a.text())).toEqual(['x86_64', 'arm64'])
    const links = ff.findAll('a')
    expect(links.map(a => a.attributes('href'))).toEqual(['https://www.mozilla.org/firefox/', 'https://github.com/linuxserver/docker-firefox'])
    for (const a of links) {
      expect(a.attributes('target')).toBe('_blank')
      expect(a.attributes('rel')).toBe('noopener noreferrer')
    }
    expect(links[1].text()).toContain('linuxserver/docker-firefox')
  })

  it('badges new, featured, in catalog (disabled) and hidden/removed', async () => {
    const w = await open()
    expect(card(w, 'lscr.io/linuxserver/gimp:latest').find('.badge.new').exists()).toBe(true)
    const chromium = card(w, 'lscr.io/linuxserver/chromium:latest')
    expect(chromium.find('.badge.featured').exists()).toBe(true)
    expect(chromium.find('.badge.in').text()).toContain('In catalog · disabled')
    await w.find('input[type="checkbox"]:not(.c-check)').setValue(true) // Show hidden
    const old = card(w, 'lscr.io/linuxserver/old:latest')
    expect(old.text()).toContain('Hidden')
    expect(old.find('.badge.danger').text()).toBe('Removed')
    expect(card(w, 'webtop').findAll('.variant').map(v => v.text())).toContain('i3 Alpine')
  })

  it('filters by search, type tab (with counts), category and not-added', async () => {
    const w = await open()
    const tabs = w.findAll('[role="tab"]')
    expect(tabs.map(t => t.text())).toEqual(['All 4', 'Desktop 1', 'App 1', 'Browser 2'])
    await tabs[3].trigger('click')
    expect(cardIds(w)).toEqual(['lscr.io/linuxserver/chromium:latest', 'lscr.io/linuxserver/firefox:latest'])
    await tabs[0].trigger('click')
    await btn(w.find('.cats'), 'Image Editor').trigger('click')
    expect(cardIds(w)).toEqual(['lscr.io/linuxserver/gimp:latest'])
    await btn(w.find('.cats'), 'All').trigger('click')
    await w.find('input[type="search"]').setValue('xfce')
    expect(cardIds(w)).toEqual(['webtop'])
    expect(card(w, 'webtop').findAll('.variant').map(v => v.text())).toEqual(['XFCE Debian'])
    await w.find('input[type="search"]').setValue('')
    const notAdded = w.findAll('label.check input')[1]
    await notAdded.setValue(true)
    // Chromium (added) is gone; webtop keeps only its variant that isn't added
    // (no longer featured, so it sorts by name).
    expect(cardIds(w)).toEqual(['lscr.io/linuxserver/gimp:latest', 'lscr.io/linuxserver/firefox:latest', 'webtop'])
    expect(card(w, 'webtop').findAll('.variant').map(v => v.text())).toEqual(['XFCE Debian'])
  })

  it('adds one image enabled, or disabled, and tells the parent', async () => {
    const result = { added: [], skipped: [] }
    vi.mocked(imagesApi.catalogAdd).mockResolvedValue(result)
    const w = await open()
    const ff = card(w, 'lscr.io/linuxserver/firefox:latest')
    await btn(ff, 'Add disabled').trigger('click')
    await flushPromises()
    expect(imagesApi.catalogAdd).toHaveBeenCalledWith(['lscr.io/linuxserver/firefox:latest'], false)
    await btn(card(w, 'lscr.io/linuxserver/firefox:latest'), 'Add').trigger('click')
    await flushPromises()
    expect(imagesApi.catalogAdd).toHaveBeenLastCalledWith(['lscr.io/linuxserver/firefox:latest'], true)
    expect(w.emitted('added')).toHaveLength(2)
    expect(imagesApi.catalog).toHaveBeenCalledTimes(3)
  })

  it('cannot add an image that is already in the list', async () => {
    const w = await open()
    const chromium = card(w, 'lscr.io/linuxserver/chromium:latest')
    // A status in place of the Add buttons, saying whether users see it.
    expect(chromium.find('.c-actions').exists()).toBe(false)
    expect(chromium.get('.c-added').text()).toBe('Added · disabled')
    expect(chromium.find('.c-check').attributes('disabled')).toBeDefined()
  })

  it('adds the picked variants of a desktop', async () => {
    const w = await open()
    const wt = card(w, 'webtop')
    expect(btn(wt, 'Add (0)').attributes('disabled')).toBeDefined()
    await btn(wt, 'XFCE Debian').trigger('click')
    expect(btn(card(w, 'webtop'), 'Add (1)').attributes('disabled')).toBeUndefined()
    await btn(card(w, 'webtop'), 'Add (1)').trigger('click')
    await flushPromises()
    expect(imagesApi.catalogAdd).toHaveBeenCalledWith(['lscr.io/linuxserver/webtop:debian-xfce'], true)
  })

  it('multi-selects across cards and adds them together', async () => {
    const w = await open()
    await card(w, 'lscr.io/linuxserver/firefox:latest').find('.c-check').setValue(true)
    await card(w, 'webtop').find('.c-check').setValue(true)
    const add = btn(w.find('.b-foot'), 'Add selected (2)')
    await add.trigger('click')
    await flushPromises()
    expect(imagesApi.catalogAdd).toHaveBeenCalledWith(
      ['lscr.io/linuxserver/firefox:latest', 'lscr.io/linuxserver/webtop:debian-xfce'], true,
    )
    expect(w.find('.b-foot').text()).toContain('Tick images')
  })

  it('reports skipped keys', async () => {
    vi.mocked(imagesApi.catalogAdd).mockResolvedValue({ added: [], skipped: [{ key: 'k', reason: 'name taken' }] })
    const w = await open()
    await btn(card(w, 'lscr.io/linuxserver/firefox:latest'), 'Add').trigger('click')
    await flushPromises()
    expect(toastMock).toHaveBeenCalledWith('Skipped 1: k (name taken)', 'error')
  })

  it('hides an entry, and unhides a hidden one', async () => {
    const w = await open()
    const hide = card(w, 'lscr.io/linuxserver/firefox:latest').find('.c-actions button[aria-label^="Hide"]')
    await hide.trigger('click')
    await flushPromises()
    expect(imagesApi.catalogHide).toHaveBeenCalledWith(['lscr.io/linuxserver/firefox:latest'], true)
    expect(w.emitted('changed')).toHaveLength(1)
    await w.find('input[type="checkbox"]:not(.c-check)').setValue(true)
    const unhide = card(w, 'lscr.io/linuxserver/old:latest').find('.c-actions button[aria-label^="Unhide"]')
    await unhide.trigger('click')
    await flushPromises()
    expect(imagesApi.catalogHide).toHaveBeenLastCalledWith(['lscr.io/linuxserver/old:latest'], false)
  })

  it('syncs from its header and handles a running sync', async () => {
    vi.mocked(imagesApi.sync).mockResolvedValueOnce({ ...makeStatus().last_result!, added: 1 })
    const w = await open()
    await btn(w.find('.b-head'), 'Sync now').trigger('click')
    await flushPromises()
    expect(imagesApi.sync).toHaveBeenCalled()
    expect(w.emitted('changed')).toHaveLength(1)
    vi.mocked(imagesApi.sync).mockRejectedValueOnce(Object.assign(new Error('busy'), { status: 409 }))
    await btn(w.find('.b-head'), 'Sync now').trigger('click')
    await flushPromises()
    expect(toastMock).toHaveBeenCalledWith('A sync is already running', 'info')
    expect(w.find('.b-sync').text()).toContain('Syncing')
  })

  it('shows the last sync error', async () => {
    vi.mocked(imagesApi.catalog).mockResolvedValue({
      entries: ENTRIES,
      sync: makeStatus({ last_result: { ...makeStatus().last_result!, ok: false, error: 'GitHub rate limit' } }),
    })
    wrapper = mount(CatalogBrowserModal, { props: { modelValue: true } })
    await flushPromises()
    expect(wrapper.find('.b-error').text()).toContain('GitHub rate limit')
  })
})
