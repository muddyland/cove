<template>
  <BaseModal :modelValue="modelValue" :title="image ? 'Edit Image' : 'Add Custom Image'" width="640px" @update:modelValue="emit('update:modelValue', $event)">
    <form class="form" @submit.prevent="submit">
      <div v-if="image?.catalog_key" class="upstream-note">
        <Library :size="13" />
        <span>
          Catalog image <code>{{ image.catalog_key }}</code><template v-if="image.upstream?.version"> · upstream {{ image.upstream.version }}</template>.
          Sync keeps fields you haven't changed in line with upstream; changed ones are marked <em>edited</em>.
        </span>
      </div>

      <div v-for="f in visibleFields" :key="f.key" class="form-group">
        <div class="field-head">
          <label :for="`img-${f.key}`">{{ f.label }}</label>
          <span v-if="conflictOf(f.key)" class="field-conflict" :title="`Upstream changed this since you edited it. Upstream now: ${fmtValue(conflictOf(f.key)?.upstream)}`">
            <TriangleAlert :size="11" /> upstream: {{ fmtValue(conflictOf(f.key)?.upstream) }}
          </span>
          <span v-else-if="isOverridden(f.key)" class="field-edited" title="You changed this away from upstream; sync leaves it alone">edited</span>
          <button
            v-if="isOverridden(f.key) || conflictOf(f.key)"
            type="button"
            class="reset-link"
            :disabled="resetting !== null"
            :title="`Reset ${f.label.toLowerCase()} to upstream's value and follow upstream again`"
            @click="resetField(f.key)"
          >
            <Loader v-if="resetting === f.key" :size="11" class="spin" /><Undo2 v-else :size="11" /> reset to upstream
          </button>
        </div>
        <select v-if="f.key === 'image_type'" :id="`img-${f.key}`" v-model="form.image_type">
          <option value="desktop">Desktop</option>
          <option value="app">App (single Selkies GUI app)</option>
          <option value="browser">Browser</option>
        </select>
        <input
          v-else-if="f.key === 'internal_port'"
          :id="`img-${f.key}`"
          v-model.number="form.internal_port"
          type="number" min="1" max="65535" placeholder="3000"
        />
        <input
          v-else
          :id="`img-${f.key}`"
          v-model="(form as Record<string, any>)[f.key]"
          :required="f.required"
          :placeholder="f.placeholder"
        />
        <span v-if="f.hint" class="field-hint">{{ f.hint }}</span>
      </div>

      <section v-if="image" class="caps-section">
        <div class="caps-head">
          <span class="caps-title">Capabilities</span>
          <span class="caps-help">What the launch and edit dialogs offer for this image. <em>Default</em> follows what was detected upstream, or the default for its type.</span>
        </div>
        <CapabilityToggles v-model="caps" :defaults="capDefaults" :descriptions="descriptions" :impossible="capImpossible" />
      </section>
      <p v-else class="field-hint">Capabilities follow the image type's defaults; you can change them after adding.</p>

      <div v-if="error" class="form-error">{{ error }}</div>
      <div class="form-actions">
        <NeonButton type="button" variant="secondary" @click="emit('update:modelValue', false)">Cancel</NeonButton>
        <NeonButton type="submit" variant="primary" :loading="saving">{{ image ? 'Save' : 'Add' }}</NeonButton>
      </div>
    </form>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Library, Loader, TriangleAlert, Undo2 } from 'lucide-vue-next'
import BaseModal from '@/components/BaseModal.vue'
import NeonButton from '@/components/NeonButton.vue'
import CapabilityToggles, { type CapabilityDefaults, type CapabilityState } from './CapabilityToggles.vue'
import { fmtValue } from './catalog'
import { imagesApi } from '@/api/images'
import { CAPABILITY_NAMES, type CapabilityName, type CapabilityPatch, type ImageAdmin, type ImagePatch, type ImageType } from '@/types'

const props = withDefaults(defineProps<{
  modelValue: boolean
  /** The image to edit; null adds a custom image. */
  image?: ImageAdmin | null
  descriptions?: Record<string, string>
}>(), { image: null, descriptions: () => ({}) })
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  /** Saved (closes) or changed in place by a reset (stays open). */
  (e: 'saved', img: ImageAdmin, mode: 'add' | 'edit' | 'reset'): void
}>()

type FormState = {
  name: string; docker_image: string; image_type: ImageType; internal_port: number
  url_env: string; category: string; description: string; logo_url: string
}
type FieldKey = keyof FormState

const FIELDS: { key: FieldKey; label: string; placeholder?: string; required?: boolean; hint?: string; editOnly?: boolean }[] = [
  { key: 'name', label: 'Display name', placeholder: 'Ubuntu KDE', required: true },
  { key: 'docker_image', label: 'Docker image', placeholder: 'lscr.io/linuxserver/webtop:ubuntu-kde', required: true },
  { key: 'image_type', label: 'Type' },
  { key: 'internal_port', label: 'Internal port' },
  { key: 'url_env', label: 'Start-URL variable (optional)', placeholder: 'e.g. FIREFOX_CLI', hint: 'Environment variable the image reads its start page from; without one, no start URL is offered.' },
  { key: 'category', label: 'Category (optional)', placeholder: 'e.g. Web Browser', editOnly: true },
  { key: 'description', label: 'Description (optional)' },
  { key: 'logo_url', label: 'Logo URL (optional)', placeholder: 'https://…/logo.png' },
]
const visibleFields = computed(() => FIELDS.filter(f => props.image || !f.editOnly))

const form = reactive<FormState>(blankForm())
let initial: FormState = blankForm()
const caps = ref<CapabilityState>(blankCaps())
let initialCaps: CapabilityState = blankCaps()
const saving = ref(false)
const resetting = ref<string | null>(null)
const error = ref('')

function blankForm(): FormState {
  return { name: '', docker_image: '', image_type: 'desktop', internal_port: 3000, url_env: '', category: '', description: '', logo_url: '' }
}
function blankCaps(): CapabilityState {
  return Object.fromEntries(CAPABILITY_NAMES.map(n => [n, null])) as CapabilityState
}
function formFrom(img: ImageAdmin): FormState {
  return {
    name: img.name,
    docker_image: img.docker_image,
    image_type: img.image_type,
    internal_port: img.internal_port ?? 3000,
    url_env: img.url_env ?? '',
    category: img.category ?? '',
    description: img.description ?? '',
    logo_url: img.logo_url ?? '',
  }
}
/** The tri-state per capability. On a catalog image an explicit value counts as
 *  the admin's only when it's an override (sync writes the detected ones). */
function capsFrom(img: ImageAdmin): CapabilityState {
  const linked = !!img.catalog_key
  const explicit = img.capabilities_explicit ?? {}
  const out = blankCaps()
  for (const n of CAPABILITY_NAMES) {
    const mine = linked ? img.overrides?.includes(`cap:${n}`) : n in explicit
    out[n] = mine && typeof explicit[n] === 'boolean' ? explicit[n]! : null
  }
  return out
}

const capDefaults = computed<CapabilityDefaults>(() => {
  const img = props.image
  if (!img) return {}
  const out: CapabilityDefaults = {}
  for (const n of CAPABILITY_NAMES) {
    const detected = img.capabilities_detected?.[n]
    out[n] = detected !== undefined
      ? { value: detected, source: 'detected' }
      : { value: img.capabilities_base?.[n], source: 'default' }
  }
  return out
})

// Mirrors the server's hard rules (server.capabilities): a start URL needs a
// start-URL variable (links excepted), the browser options ride on the start
// URL, and GPU acceleration needs Wayland.
const capImpossible = computed<Partial<Record<CapabilityName, string>>>(() => {
  const out: Partial<Record<CapabilityName, string>> = {}
  // Locks only on a known "off"; an unknown default (no data) never locks.
  const known = (n: CapabilityName) => caps.value[n] ?? capDefaults.value[n]?.value
  if (!form.url_env.trim() && form.image_type !== 'link') {
    out.start_url = 'Needs a start-URL variable (set one above)'
  }
  if (out.start_url || known('start_url') === false) {
    for (const n of ['kiosk', 'fullscreen', 'dark'] as const) out[n] = out.start_url ?? 'Needs Start URL'
  }
  if (known('wayland') === false) out.gpu = 'Needs Wayland'
  return out
})

function load() {
  error.value = ''
  const f = props.image ? formFrom(props.image) : blankForm()
  Object.assign(form, f)
  initial = { ...f }
  caps.value = props.image ? capsFrom(props.image) : blankCaps()
  initialCaps = { ...caps.value }
}
watch(() => [props.modelValue, props.image?.id] as const, ([open]) => { if (open) load() }, { immediate: true })

function isOverridden(field: string) {
  return !!props.image?.overrides?.includes(field)
}
function conflictOf(field: string) {
  return props.image?.conflicts?.[field]
}

/** Only what changed, so an untouched field never becomes an override. */
function patchBody(): ImagePatch {
  const body: Record<string, unknown> = {}
  for (const k of Object.keys(form) as FieldKey[]) {
    const now = form[k]
    if (now === initial[k]) continue
    if (k === 'internal_port') body[k] = Number(now) || 3000
    else if (typeof now === 'string') {
      const t = now.trim()
      // Optional text fields: empty clears them.
      body[k] = t === '' && !['name', 'docker_image', 'image_type'].includes(k) ? null : t
    } else body[k] = now
  }
  const capPatch: CapabilityPatch = {}
  for (const n of CAPABILITY_NAMES) {
    if (caps.value[n] !== initialCaps[n]) capPatch[n] = caps.value[n]
  }
  if (Object.keys(capPatch).length) body.capabilities = capPatch
  return body as ImagePatch
}

async function submit() {
  error.value = ''
  saving.value = true
  try {
    if (props.image) {
      const body = patchBody()
      if (!Object.keys(body).length) {
        emit('update:modelValue', false)
        return
      }
      const updated = await imagesApi.update(props.image.id, body)
      emit('saved', updated, 'edit')
    } else {
      const created = await imagesApi.create({
        name: form.name.trim(),
        docker_image: form.docker_image.trim(),
        image_type: form.image_type,
        internal_port: Number(form.internal_port) || 3000,
        description: form.description.trim() || undefined,
        url_env: form.url_env.trim() || undefined,
        logo_url: form.logo_url.trim() || undefined,
      })
      emit('saved', created, 'add')
    }
    emit('update:modelValue', false)
  } catch (e: any) {
    error.value = e?.message || 'Save failed'
  } finally {
    saving.value = false
  }
}

/** Drop the override (and any conflict): upstream's value applies again. */
async function resetField(field: FieldKey) {
  if (!props.image) return
  resetting.value = field
  error.value = ''
  try {
    const updated = await imagesApi.resolve(props.image.id, field, 'upstream')
    const fresh = formFrom(updated)
    ;(form as Record<string, unknown>)[field] = fresh[field]
    ;(initial as Record<string, unknown>)[field] = fresh[field]
    emit('saved', updated, 'reset')
  } catch (e: any) {
    error.value = e?.message || 'Reset failed'
  } finally {
    resetting.value = null
  }
}
</script>

<style scoped>
.form { display: flex; flex-direction: column; gap: 14px; }
.form-actions { display: flex; gap: 8px; justify-content: flex-end; }
.upstream-note {
  display: flex; gap: 8px; align-items: flex-start;
  font-size: 12px; color: var(--text-muted); line-height: 1.5;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 8px 10px;
}
.upstream-note svg { flex: none; margin-top: 2px; color: var(--accent); }
.upstream-note code { font-size: 11px; }
.field-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.field-head label { margin-bottom: 0; }
.field-edited {
  font-family: var(--font-mono); font-size: 10px; letter-spacing: 1px; text-transform: uppercase;
  color: var(--accent); border: 1px solid rgba(0, 245, 255, 0.35); border-radius: 999px; padding: 0 6px;
}
.field-conflict {
  display: inline-flex; align-items: center; gap: 4px; max-width: 100%;
  font-size: 11px; color: var(--amber); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.reset-link {
  display: inline-flex; align-items: center; gap: 4px; margin-left: auto;
  background: none; border: none; padding: 0; cursor: pointer;
  font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
}
.reset-link:hover:not(:disabled) { color: var(--accent); }
.reset-link:disabled { opacity: 0.5; cursor: default; }
.field-hint { font-size: 11px; color: var(--text-muted); line-height: 1.4; margin: 0; }
.caps-section { display: flex; flex-direction: column; gap: 8px; }
.caps-head { display: flex; flex-direction: column; gap: 2px; }
.caps-title {
  font-family: var(--font-mono); font-size: 12px; letter-spacing: 0.8px; text-transform: uppercase; color: var(--text-muted);
}
.caps-help { font-size: 11px; color: var(--text-muted); line-height: 1.4; }
.spin { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
