import { describe, it, expect, beforeEach, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { makeImage, makeStatus } from './fixtures'

vi.mock('@/api/images', () => ({ imagesApi: { resolve: vi.fn(), saveCatalogSettings: vi.fn(), sync: vi.fn() } }))
vi.mock('@/components/BaseModal.vue', () => ({
  default: { props: ['modelValue', 'title'], template: '<div v-if="modelValue"><slot /></div>' },
}))

import { imagesApi } from '@/api/images'
import ImageConflictModal from '../ImageConflictModal.vue'
import CatalogSettingsModal from '../CatalogSettingsModal.vue'

const btn = (w: ReturnType<typeof mount>, text: string, scope = '') => {
  const b = w.findAll(`${scope} button`.trim()).find(x => x.text().trim() === text)
  if (!b) throw new Error(`button "${text}" not found`)
  return b
}

describe('ImageConflictModal', () => {
  beforeEach(() => vi.clearAllMocks())
  const clash = makeImage({
    name: 'My Firefox',
    overrides: ['name', 'cap:start_url'],
    conflicts: {
      name: { mine: 'My Firefox', upstream: 'Firefox' },
      'cap:start_url': { mine: true, upstream: false },
    },
  })

  it('lists each conflict with both values', () => {
    const w = mount(ImageConflictModal, { props: { modelValue: true, image: clash } })
    const name = w.find('[data-field="name"]')
    expect(name.text()).toContain('Display name')
    expect(name.find('.mine').text()).toBe('My Firefox')
    expect(name.find('.upstream').text()).toBe('Firefox')
    const cap = w.find('[data-field="cap:start_url"]')
    expect(cap.text()).toContain('Capability: Start URL')
    expect(cap.find('.mine').text()).toBe('on')
    expect(cap.find('.upstream').text()).toBe('off')
  })

  it('resolves one field and stays open while others remain', async () => {
    const after = makeImage({ conflicts: { 'cap:start_url': { mine: true, upstream: false } } })
    vi.mocked(imagesApi.resolve).mockResolvedValue(after)
    const w = mount(ImageConflictModal, { props: { modelValue: true, image: clash } })
    await btn(w, 'Use upstream', '[data-field="name"]').trigger('click')
    await flushPromises()
    expect(imagesApi.resolve).toHaveBeenCalledWith(1, 'name', 'upstream')
    expect(w.emitted('resolved')![0]).toEqual([after])
    expect(w.emitted('update:modelValue')).toBeUndefined()
  })

  it('keeps mine for all and closes when none are left', async () => {
    vi.mocked(imagesApi.resolve).mockResolvedValue(makeImage({ conflicts: {} }))
    const w = mount(ImageConflictModal, { props: { modelValue: true, image: clash } })
    await btn(w, 'Keep mine for all').trigger('click')
    await flushPromises()
    expect(imagesApi.resolve).toHaveBeenCalledWith(1, null, 'mine')
    expect(w.emitted('update:modelValue')![0]).toEqual([false])
  })

  it('offers Use upstream for all', async () => {
    vi.mocked(imagesApi.resolve).mockResolvedValue(makeImage({ conflicts: {} }))
    const w = mount(ImageConflictModal, { props: { modelValue: true, image: clash } })
    await btn(w, 'Use upstream for all').trigger('click')
    await flushPromises()
    expect(imagesApi.resolve).toHaveBeenCalledWith(1, null, 'upstream')
  })

  it('shows the error when resolving fails', async () => {
    vi.mocked(imagesApi.resolve).mockRejectedValue(new Error('nope'))
    const w = mount(ImageConflictModal, { props: { modelValue: true, image: clash } })
    await btn(w, 'Keep mine', '[data-field="name"]').trigger('click')
    await flushPromises()
    expect(w.find('.form-error').text()).toBe('nope')
  })
})

describe('CatalogSettingsModal', () => {
  beforeEach(() => vi.clearAllMocks())

  it('loads the current settings and saves interval and auto-add', async () => {
    const saved = makeStatus({ interval_hours: 6, auto_add: 'disabled' })
    vi.mocked(imagesApi.saveCatalogSettings).mockResolvedValue(saved)
    const w = mount(CatalogSettingsModal, { props: { modelValue: true, status: makeStatus({ interval_hours: 12, auto_add: 'enabled' }) } })
    const interval = w.find('#catalog-interval')
    expect((interval.element as HTMLInputElement).value).toBe('12')
    expect((w.find('input[value="enabled"]').element as HTMLInputElement).checked).toBe(true)
    // Each choice explains itself.
    expect(w.text()).toContain('appear in Browse catalog as “New”')
    expect(w.text()).toContain('0 turns the schedule off')
    await interval.setValue('6')
    await w.find('input[value="disabled"]').setValue(true)
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.saveCatalogSettings).toHaveBeenCalledWith({ interval_hours: 6, auto_add: 'disabled' })
    expect(w.emitted('saved')![0]).toEqual([saved])
    expect(w.emitted('update:modelValue')![0]).toEqual([false])
  })

  it('accepts 0 (off) and refuses values outside 0–168', async () => {
    vi.mocked(imagesApi.saveCatalogSettings).mockResolvedValue(makeStatus({ interval_hours: 0 }))
    const w = mount(CatalogSettingsModal, { props: { modelValue: true, status: makeStatus() } })
    await w.find('#catalog-interval').setValue('200')
    expect(btn(w, 'Save').attributes('disabled')).toBeDefined()
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.saveCatalogSettings).not.toHaveBeenCalled()
    expect(w.find('.form-error').text()).toContain('0 to 168')
    await w.find('#catalog-interval').setValue('0')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.saveCatalogSettings).toHaveBeenCalledWith({ interval_hours: 0, auto_add: 'off' })
  })

  it('resets to upstream after a confirmation', async () => {
    const result = makeStatus().last_result!
    vi.mocked(imagesApi.sync).mockResolvedValue(result)
    const w = mount(CatalogSettingsModal, { props: { modelValue: true, status: makeStatus() } })
    await btn(w, 'Reset to upstream…').trigger('click')
    expect(imagesApi.sync).not.toHaveBeenCalled()
    expect(w.text()).toContain('drops every edit you made to catalog images')
    await btn(w, 'Reset to upstream').trigger('click')
    await flushPromises()
    expect(imagesApi.sync).toHaveBeenCalledWith(true)
    expect(w.emitted('reset')![0]).toEqual([result])
  })

  it('says so when a sync is already running', async () => {
    vi.mocked(imagesApi.sync).mockRejectedValue(Object.assign(new Error('busy'), { status: 409 }))
    const w = mount(CatalogSettingsModal, { props: { modelValue: true, status: makeStatus() } })
    await btn(w, 'Reset to upstream…').trigger('click')
    await btn(w, 'Reset to upstream').trigger('click')
    await flushPromises()
    expect(w.find('.form-error').text()).toContain('already running')
    expect(w.emitted('reset')).toBeUndefined()
  })
})
