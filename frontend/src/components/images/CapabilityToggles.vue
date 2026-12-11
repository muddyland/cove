<template>
  <div class="caps" role="group" aria-label="Capabilities">
    <div v-for="name in CAPABILITY_NAMES" :key="name" class="cap-row" :class="{ set: model[name] !== null && model[name] !== undefined }">
      <div class="cap-text">
        <span class="cap-name">{{ CAPABILITY_LABELS[name] }}</span>
        <span v-if="descriptions[name]" class="cap-desc">{{ descriptions[name] }}</span>
      </div>
      <div class="tri" role="radiogroup" :aria-label="CAPABILITY_LABELS[name]">
        <button
          type="button"
          role="radio"
          class="tri-opt tri-default"
          :class="{ on: model[name] === null || model[name] === undefined }"
          :aria-checked="model[name] === null || model[name] === undefined"
          :disabled="disabled"
          :title="defaultTitle(name)"
          @click="set(name, null)"
        >
          Default<span class="tri-sub" :class="defaultClass(name)">{{ defaultText(name) }}</span>
        </button>
        <button
          type="button"
          role="radio"
          class="tri-opt tri-yes"
          :class="{ on: model[name] === true }"
          :aria-checked="model[name] === true"
          :disabled="disabled || !!impossible[name]"
          :title="impossible[name] || `Always offer ${CAPABILITY_LABELS[name]} for this image`"
          @click="set(name, true)"
        >On</button>
        <button
          type="button"
          role="radio"
          class="tri-opt tri-no"
          :class="{ on: model[name] === false }"
          :aria-checked="model[name] === false"
          :disabled="disabled"
          :title="`Never offer ${CAPABILITY_LABELS[name]} for this image`"
          @click="set(name, false)"
        >Off</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { CAPABILITY_NAMES, type CapabilityName } from '@/types'
import { CAPABILITY_LABELS } from './catalog'

export type CapabilityState = Record<CapabilityName, boolean | null>
export type CapabilityDefaults = Partial<Record<CapabilityName, { value: boolean | undefined; source: 'detected' | 'default' }>>

// Per capability: null = follow the default (detected upstream, else the type
// default), true/false = the admin's explicit choice.
const model = defineModel<CapabilityState>({ required: true })
const props = withDefaults(defineProps<{
  defaults?: CapabilityDefaults
  descriptions?: Record<string, string>
  disabled?: boolean
  // Capabilities that can't be switched on for this image, with the reason
  // (shown as the On button's tooltip); the server would ignore an On anyway.
  impossible?: Partial<Record<CapabilityName, string>>
}>(), { defaults: () => ({}), descriptions: () => ({}), disabled: false, impossible: () => ({}) })

function set(name: CapabilityName, value: boolean | null) {
  model.value = { ...model.value, [name]: value }
}

function defaultText(name: CapabilityName): string {
  const d = props.defaults?.[name]
  if (!d || d.value === undefined) return ''
  return `${d.value ? 'on' : 'off'} · ${d.source}`
}
function defaultClass(name: CapabilityName) {
  const v = props.defaults?.[name]?.value
  return v === true ? 'yes' : v === false ? 'no' : ''
}
function defaultTitle(name: CapabilityName): string {
  const d = props.defaults?.[name]
  if (!d || d.value === undefined) return 'Follow the default for this image type'
  const where = d.source === 'detected' ? 'detected from upstream' : 'the default for this image type'
  return `Follow ${where}: currently ${d.value ? 'on' : 'off'}`
}
</script>

<style scoped>
.caps { display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: var(--radius); }
.cap-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: center;
  padding: 8px 10px; border-bottom: 1px solid var(--border);
}
.cap-row:last-child { border-bottom: none; }
.cap-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.cap-name { font-size: 13px; color: var(--text); }
.cap-row.set .cap-name { color: var(--accent); }
.cap-desc { font-size: 11px; color: var(--text-muted); line-height: 1.4; }
.tri {
  display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr) minmax(0, 1fr);
  width: 210px; border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden;
}
.tri-opt {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px;
  background: transparent; border: none; border-left: 1px solid var(--border);
  color: var(--text-muted); font-family: var(--font-mono); font-size: 11px; letter-spacing: 0.5px;
  padding: 4px 6px; cursor: pointer; transition: all 0.15s; min-height: 32px;
}
.tri-opt:first-child { border-left: none; }
.tri-opt:hover:not(:disabled) { color: var(--text); background: var(--surface-2); }
.tri-opt:disabled { opacity: 0.5; cursor: not-allowed; }
.tri-opt.on { background: var(--accent-dim); color: var(--accent); }
.tri-yes.on { color: var(--green); background: rgba(0, 255, 157, 0.08); }
.tri-no.on { color: var(--red); background: rgba(255, 32, 85, 0.08); }
.tri-sub { font-size: 10px; color: var(--text-muted); letter-spacing: 0; }
.tri-sub.yes { color: var(--green); }
.tri-sub.no { color: var(--text-faint); }
.tri-opt.on .tri-sub.no { color: var(--text-muted); }
@media (max-width: 560px) {
  .cap-row { grid-template-columns: 1fr; }
}
</style>
