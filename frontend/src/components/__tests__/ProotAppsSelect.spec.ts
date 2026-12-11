import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

vi.mock('@/api/proot', () => ({ prootApi: { list: vi.fn() } }))

import { prootApi } from '@/api/proot'
import ProotAppsSelect from '@/components/ProotAppsSelect.vue'

const catalog = {
  apps: ['affine', 'audacity', 'firefox'],
  meta: {
    affine: {
      full_name: 'AFFiNE', icon_url: 'https://raw.githubusercontent.com/x/affine.png', category: 'Office',
      description: 'A local first knowledge base.', repo_url: 'https://github.com/toeverything/AFFiNE',
    },
    audacity: {
      full_name: 'Audacity', icon_url: null, category: 'AudioVideo',
      description: 'Multi-track audio editor.', repo_url: 'https://github.com/audacity/audacity',
    },
    // A distro-packaged app: no repo.
    firefox: { full_name: 'Firefox', icon_url: null, category: 'Network', description: 'Web browser.' },
  },
}

async function mountSelect(props: Record<string, unknown> = {}) {
  const wrapper = mount(ProotAppsSelect, { props: { modelValue: [], ...props } })
  await flushPromises()
  return wrapper
}

describe('ProotAppsSelect', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(prootApi.list).mockResolvedValue(catalog)
  })

  it('shows each app as a card with name, id, category, description and repo', async () => {
    const wrapper = await mountSelect()
    const cards = wrapper.findAll('.proot-item')
    expect(cards).toHaveLength(3)
    const affine = cards[0]
    expect(affine.get('.card-name').text()).toBe('AFFiNE')
    expect(affine.get('.card-id').text()).toBe('affine')
    expect(affine.get('.card-cat').text()).toBe('Office')
    expect(affine.get('.card-desc').text()).toBe('A local first knowledge base.')
    const repo = affine.get('a.card-repo')
    expect(repo.text()).toBe('toeverything/AFFiNE')
    expect(repo.attributes('href')).toBe('https://github.com/toeverything/AFFiNE')
    expect(repo.attributes('target')).toBe('_blank')
    expect(repo.attributes('rel')).toBe('noopener noreferrer')
    expect(cards[1].get('.card-cat').text()).toBe('Audio & video')
    expect(cards[2].find('a.card-repo').exists()).toBe(false)
  })

  it('filters by category and searches descriptions', async () => {
    const wrapper = await mountSelect()
    const cats = wrapper.findAll('.cat')
    expect(cats.map(c => c.text())).toEqual(['All', 'Audio & video', 'Network', 'Office'])
    await cats[3].trigger('click')
    expect(wrapper.findAll('.card-name').map(n => n.text())).toEqual(['AFFiNE'])
    await cats[0].trigger('click')
    // Matches the description only.
    await wrapper.get('.proot-search').setValue('knowledge')
    expect(wrapper.findAll('.card-name').map(n => n.text())).toEqual(['AFFiNE'])
    await wrapper.get('.proot-search').setValue('audio')
    expect(wrapper.findAll('.card-name').map(n => n.text())).toEqual(['Audacity'])
  })

  it('selects by card and keeps installed apps locked', async () => {
    const wrapper = await mountSelect({ installed: ['firefox'] })
    const boxes = wrapper.findAll('.proot-item input[type="checkbox"]')
    await boxes[0].setValue(true)
    const emitted = wrapper.emitted('update:modelValue')!
    expect(emitted[emitted.length - 1]).toEqual([['affine']])
    expect((boxes[2].element as HTMLInputElement).disabled).toBe(true)
    expect((boxes[2].element as HTMLInputElement).checked).toBe(true)
    expect(wrapper.findAll('.proot-item')[2].text()).toContain('installed')
  })
})
