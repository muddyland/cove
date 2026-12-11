import { describe, it, expect, beforeEach, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { makeImage } from './fixtures'
import { CAPABILITY_NAMES, type ImageAdmin } from '@/types'

vi.mock('@/api/images', () => ({ imagesApi: { update: vi.fn(), create: vi.fn(), resolve: vi.fn() } }))
vi.mock('@/components/BaseModal.vue', () => ({
  default: { props: ['modelValue', 'title'], template: '<div v-if="modelValue"><h1 class="title">{{ title }}</h1><slot /></div>' },
}))

import { imagesApi } from '@/api/images'
import ImageEditModal from '../ImageEditModal.vue'
import CapabilityToggles from '../CapabilityToggles.vue'

const blank = () => Object.fromEntries(CAPABILITY_NAMES.map(n => [n, null])) as Record<(typeof CAPABILITY_NAMES)[number], boolean | null>
const group = (w: ReturnType<typeof mount>, label: string) => w.find(`[role="radiogroup"][aria-label="${label}"]`)

describe('CapabilityToggles', () => {
  it('shows each default with where it comes from, and the descriptions', () => {
    const w = mount(CapabilityToggles, {
      props: {
        modelValue: blank(),
        defaults: { start_url: { value: false, source: 'detected' }, gpu: { value: true, source: 'default' } },
        descriptions: { start_url: 'Open a page on start' },
      },
    })
    expect(group(w, 'Start URL').find('[aria-checked="true"]').text()).toContain('off · detected')
    expect(group(w, 'GPU').find('.tri-default').text()).toContain('on · default')
    expect(w.text()).toContain('Open a page on start')
    expect(w.findAll('[role="radiogroup"]')).toHaveLength(CAPABILITY_NAMES.length)
  })

  it('emits true, false and back to null', async () => {
    const w = mount(CapabilityToggles, { props: { modelValue: blank() } })
    const btns = group(w, 'Kiosk').findAll('button')
    await btns[2].trigger('click')
    expect(w.emitted('update:modelValue')![0][0]).toMatchObject({ kiosk: false })
    await w.setProps({ modelValue: { ...blank(), kiosk: false } })
    expect(group(w, 'Kiosk').find('.tri-no').attributes('aria-checked')).toBe('true')
    await group(w, 'Kiosk').findAll('button')[0].trigger('click')
    expect(w.emitted('update:modelValue')![1][0]).toMatchObject({ kiosk: null })
  })
})

describe('ImageEditModal', () => {
  beforeEach(() => vi.clearAllMocks())

  function open(image: ImageAdmin | null) {
    return mount(ImageEditModal, { props: { modelValue: true, image, descriptions: { wayland: 'Wayland session' } } })
  }

  it('maps overrides and detected values into the tri-state', () => {
    const img = makeImage({
      capabilities_explicit: { start_url: false, gpu: true },
      capabilities_detected: { start_url: false },
      capabilities_base: { gpu: false, wayland: true },
      overrides: ['cap:gpu'],
    })
    const w = open(img)
    // start_url's explicit value comes from sync (no override): Default, showing detected.
    expect(group(w, 'Start URL').find('.tri-default').attributes('aria-checked')).toBe('true')
    expect(group(w, 'Start URL').find('.tri-default').text()).toContain('off · detected')
    // gpu is the admin's: On.
    expect(group(w, 'GPU').find('.tri-yes').attributes('aria-checked')).toBe('true')
    expect(group(w, 'Wayland').find('.tri-default').text()).toContain('on · default')
    expect(w.text()).toContain('Wayland session')
  })

  it('locks On where the server would ignore it', async () => {
    // A desktop with no start-URL variable can't open a start URL, so neither
    // the URL nor the browser options can be switched on; GPU needs Wayland.
    const img = makeImage({
      image_type: 'desktop', url_env: null,
      capabilities_base: { start_url: false, kiosk: false, wayland: true, gpu: true },
    })
    const w = open(img)
    for (const label of ['Start URL', 'Kiosk']) {
      const on = group(w, label).find('.tri-yes')
      expect(on.attributes('disabled')).toBeDefined()
      expect(on.attributes('title')).toContain('start-URL variable')
    }
    expect(group(w, 'GPU').find('.tri-yes').attributes('disabled')).toBeUndefined()
    await group(w, 'Wayland').find('.tri-no').trigger('click')
    expect(group(w, 'GPU').find('.tri-yes').attributes('title')).toBe('Needs Wayland')
    // Typing a variable unlocks Start URL.
    const urlEnv = w.findAll('input').find(i => i.attributes('placeholder') === 'e.g. FIREFOX_CLI')!
    await urlEnv.setValue('CHROME_CLI')
    expect(group(w, 'Start URL').find('.tri-yes').attributes('disabled')).toBeUndefined()
  })

  it('on a custom image, any explicit value is the admin choice', () => {
    const w = open(makeImage({ catalog_key: null, capabilities_explicit: { docker: false } }))
    expect(group(w, 'Docker').find('.tri-no').attributes('aria-checked')).toBe('true')
  })

  it('sends only changed fields, null for a cleared optional field, and capability changes', async () => {
    const img = makeImage({ overrides: ['cap:gpu'], capabilities_explicit: { gpu: true } })
    vi.mocked(imagesApi.update).mockResolvedValue(img)
    const w = open(img)
    await w.find('#img-description').setValue('')
    await w.find('#img-internal_port').setValue('3001')
    await group(w, 'GPU').find('.tri-default').trigger('click')
    await group(w, 'Dark mode').find('.tri-no').trigger('click')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.update).toHaveBeenCalledWith(1, {
      description: null,
      internal_port: 3001,
      capabilities: { gpu: null, dark: false },
    })
    expect(w.emitted('saved')![0]).toEqual([img, 'edit'])
    expect(w.emitted('update:modelValue')![0]).toEqual([false])
  })

  it('closes without a request when nothing changed', async () => {
    const w = open(makeImage())
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.update).not.toHaveBeenCalled()
    expect(w.emitted('update:modelValue')![0]).toEqual([false])
  })

  it('marks overridden fields and resets one to upstream', async () => {
    const img = makeImage({ name: 'My Firefox', overrides: ['name'] })
    vi.mocked(imagesApi.resolve).mockResolvedValue(makeImage({ name: 'Firefox', overrides: [] }))
    const w = open(img)
    const head = w.find('#img-name').element.parentElement!
    expect(head.textContent).toContain('edited')
    const reset = w.findAll('.reset-link')
    expect(reset).toHaveLength(1)
    await reset[0].trigger('click')
    await flushPromises()
    expect(imagesApi.resolve).toHaveBeenCalledWith(1, 'name', 'upstream')
    expect((w.find('#img-name').element as HTMLInputElement).value).toBe('Firefox')
    expect(w.emitted('saved')![0][1]).toBe('reset')
    // The modal stays open after a reset.
    expect(w.emitted('update:modelValue')).toBeUndefined()
  })

  it('shows the upstream value of a conflicting field', () => {
    const w = open(makeImage({ overrides: ['category'], conflicts: { category: { mine: 'Browsers', upstream: 'Web Browser' } } }))
    expect(w.find('.field-conflict').text()).toContain('upstream: Web Browser')
  })

  it('adds a custom image without capabilities or category', async () => {
    vi.mocked(imagesApi.create).mockResolvedValue(makeImage({ id: 9, catalog_key: null }))
    const w = open(null)
    expect(w.find('.title').text()).toBe('Add Custom Image')
    expect(w.find('[role="radiogroup"]').exists()).toBe(false)
    expect(w.find('#img-category').exists()).toBe(false)
    await w.find('#img-name').setValue('Tool')
    await w.find('#img-docker_image').setValue('ghcr.io/me/tool:1')
    await w.find('#img-image_type').setValue('app')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(imagesApi.create).toHaveBeenCalledWith({
      name: 'Tool', docker_image: 'ghcr.io/me/tool:1', image_type: 'app', internal_port: 3000,
      description: undefined, url_env: undefined, logo_url: undefined,
    })
    expect(w.emitted('saved')![0][1]).toBe('add')
  })

  it('shows the API error and stays open', async () => {
    vi.mocked(imagesApi.update).mockRejectedValue(new Error('Name already taken'))
    const w = open(makeImage())
    await w.find('#img-name').setValue('Dup')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(w.find('.form-error').text()).toBe('Name already taken')
    expect(w.emitted('update:modelValue')).toBeUndefined()
  })
})
