<template>
  <BaseModal :modelValue="modelValue" title="Resolve upstream changes" width="720px" @update:modelValue="emit('update:modelValue', $event)">
    <div v-if="image" class="conflicts">
      <p class="intro">
        Upstream changed {{ fields.length === 1 ? 'a field' : `${fields.length} fields` }} of <strong>{{ image.name }}</strong>
        that you had edited. Pick which value to keep. <em>Use upstream</em> also makes the field follow upstream again.
      </p>
      <div class="grid" role="table" aria-label="Conflicts">
        <div class="row head" role="row">
          <span role="columnheader">Field</span>
          <span role="columnheader">Yours</span>
          <span role="columnheader">Upstream</span>
          <span role="columnheader"><span class="sr-only">Actions</span></span>
        </div>
        <div v-for="f in fields" :key="f" class="row" role="row" :data-field="f">
          <span class="field" role="cell">{{ fieldLabel(f) }}</span>
          <span class="val mine" role="cell" :title="fmtValue(image.conflicts[f]?.mine)">{{ fmtValue(image.conflicts[f]?.mine) }}</span>
          <span class="val upstream" role="cell" :title="fmtValue(image.conflicts[f]?.upstream)">{{ fmtValue(image.conflicts[f]?.upstream) }}</span>
          <span class="btns" role="cell">
            <NeonButton variant="primary" :loading="busy === `${f}:upstream`" :disabled="busy !== null" title="Apply upstream's value and follow upstream for this field" @click="resolve(f, 'upstream')">Use upstream</NeonButton>
            <NeonButton variant="secondary" :loading="busy === `${f}:mine`" :disabled="busy !== null" title="Keep your value; sync keeps leaving it alone" @click="resolve(f, 'mine')">Keep mine</NeonButton>
          </span>
        </div>
      </div>
      <p v-if="error" class="form-error">{{ error }}</p>
      <div class="all">
        <NeonButton variant="secondary" :disabled="busy !== null" @click="emit('update:modelValue', false)">Close</NeonButton>
        <span class="spacer" />
        <NeonButton v-if="fields.length > 1" variant="secondary" :loading="busy === '*:mine'" :disabled="busy !== null" title="Keep your value for every field listed" @click="resolve(null, 'mine')">Keep mine for all</NeonButton>
        <NeonButton v-if="fields.length > 1" variant="primary" :loading="busy === '*:upstream'" :disabled="busy !== null" title="Apply upstream's value for every field listed" @click="resolve(null, 'upstream')">Use upstream for all</NeonButton>
      </div>
    </div>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseModal from '@/components/BaseModal.vue'
import NeonButton from '@/components/NeonButton.vue'
import { imagesApi } from '@/api/images'
import { fieldLabel, fmtValue } from './catalog'
import type { ImageAdmin } from '@/types'

const props = defineProps<{ modelValue: boolean; image: ImageAdmin | null }>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'resolved', img: ImageAdmin): void
}>()

const busy = ref<string | null>(null)
const error = ref('')
const fields = computed(() => Object.keys(props.image?.conflicts ?? {}))

async function resolve(field: string | null, use: 'upstream' | 'mine') {
  if (!props.image) return
  busy.value = `${field ?? '*'}:${use}`
  error.value = ''
  try {
    const updated = await imagesApi.resolve(props.image.id, field, use)
    emit('resolved', updated)
    if (!Object.keys(updated.conflicts ?? {}).length) emit('update:modelValue', false)
  } catch (e: any) {
    error.value = e?.message || 'Could not resolve'
  } finally {
    busy.value = null
  }
}
</script>

<style scoped>
.conflicts { display: flex; flex-direction: column; gap: 14px; }
.intro { margin: 0; font-size: 13px; color: var(--text-muted); line-height: 1.6; }
.intro strong { color: var(--accent); }
.grid { display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: var(--radius); }
.row {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr) minmax(0, 1.3fr) auto;
  gap: 10px; align-items: start; padding: 8px 10px; border-bottom: 1px solid var(--border);
}
.row:last-child { border-bottom: none; }
.row.head span {
  font-family: var(--font-mono); font-size: 11px; letter-spacing: 1px; text-transform: uppercase; color: var(--text-muted);
}
.field { font-size: 12px; color: var(--text); }
/* Wrap so long values (descriptions) can be compared in full; scroll if huge. */
.val {
  font-family: var(--font-mono); font-size: 12px; line-height: 1.45;
  white-space: pre-wrap; overflow-wrap: anywhere; max-height: 9.5em; overflow-y: auto;
}
.mine { color: var(--text); }
.upstream { color: var(--amber); }
.btns { display: grid; grid-template-columns: auto auto; gap: 6px; }
.btns :deep(.btn) { padding: 5px 10px; font-size: 11px; }
.all { display: flex; gap: 8px; align-items: center; }
.spacer { flex: 1; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
@media (max-width: 560px) {
  .row { grid-template-columns: 1fr 1fr; }
  .row.head { display: none; }
}
</style>
