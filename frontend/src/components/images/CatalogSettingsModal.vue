<template>
  <BaseModal :modelValue="modelValue" title="Catalog settings" width="540px" @update:modelValue="emit('update:modelValue', $event)">
    <form v-if="!confirmReset" class="form" @submit.prevent="save">
      <div class="form-group">
        <label for="catalog-interval">Sync every (hours)</label>
        <input id="catalog-interval" v-model.number="interval" type="number" min="0" max="168" step="1" required />
        <span class="hint">
          How often Cove re-reads the LinuxServer catalog and then checks the images on each zone for updates.
          0 turns the schedule off (Sync now still works). At most 168 (a week).
        </span>
      </div>

      <fieldset class="auto-add">
        <legend>New upstream images</legend>
        <label v-for="opt in AUTO_ADD" :key="opt.value" class="choice" :class="{ on: autoAdd === opt.value }">
          <input v-model="autoAdd" type="radio" name="auto-add" :value="opt.value" />
          <span class="choice-body">
            <span class="choice-name">{{ opt.label }}</span>
            <span class="choice-desc">{{ opt.desc }}</span>
          </span>
        </label>
      </fieldset>

      <div v-if="error" class="form-error">{{ error }}</div>
      <div class="form-actions">
        <NeonButton
          type="button"
          variant="danger"
          class="reset-btn"
          title="Drop every edit on catalog images and re-apply upstream's values"
          @click="confirmReset = true"
        ><RotateCcw :size="13" /> Reset to upstream…</NeonButton>
        <span class="spacer" />
        <NeonButton type="button" variant="secondary" @click="emit('update:modelValue', false)">Cancel</NeonButton>
        <NeonButton type="submit" variant="primary" :loading="saving" :disabled="!valid">Save</NeonButton>
      </div>
    </form>

    <div v-else class="reset">
      <p class="reset-q">Reset every catalog image to upstream?</p>
      <p class="reset-desc">
        This runs a sync that <strong>drops every edit you made to catalog images</strong> (names,
        descriptions, types, ports, capabilities…) and any open conflicts, and applies upstream's
        values again. Custom images, enabled/disabled choices and hidden entries are left alone.
      </p>
      <div v-if="error" class="form-error">{{ error }}</div>
      <div class="form-actions">
        <NeonButton type="button" variant="secondary" :disabled="resetting" @click="confirmReset = false">Back</NeonButton>
        <NeonButton type="button" variant="danger" :loading="resetting" @click="reset">Reset to upstream</NeonButton>
      </div>
    </div>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RotateCcw } from 'lucide-vue-next'
import BaseModal from '@/components/BaseModal.vue'
import NeonButton from '@/components/NeonButton.vue'
import { imagesApi } from '@/api/images'
import { isConflict } from './catalog'
import type { CatalogAutoAdd, SyncResult, SyncStatus } from '@/types'

const props = defineProps<{ modelValue: boolean; status: SyncStatus | null }>()
const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'saved', status: SyncStatus): void
  (e: 'reset', result: SyncResult): void
}>()

const AUTO_ADD: { value: CatalogAutoAdd; label: string; desc: string }[] = [
  { value: 'off', label: 'Show in Browse catalog', desc: 'New images appear in Browse catalog as “New”; you add the ones you want.' },
  { value: 'disabled', label: 'Add disabled', desc: 'Added to this list but disabled, so users don’t see them until you enable them.' },
  { value: 'enabled', label: 'Add enabled', desc: 'Added and offered to users right away.' },
]

const interval = ref(24)
const autoAdd = ref<CatalogAutoAdd>('off')
const saving = ref(false)
const resetting = ref(false)
const confirmReset = ref(false)
const error = ref('')

const valid = computed(() =>
  Number.isInteger(interval.value) && interval.value >= 0 && interval.value <= 168,
)

watch(() => props.modelValue, open => {
  if (!open) return
  interval.value = props.status?.interval_hours ?? 24
  autoAdd.value = props.status?.auto_add ?? 'off'
  confirmReset.value = false
  error.value = ''
}, { immediate: true })

async function save() {
  if (!valid.value) {
    error.value = 'Enter a whole number of hours from 0 to 168.'
    return
  }
  saving.value = true
  error.value = ''
  try {
    const status = await imagesApi.saveCatalogSettings({ interval_hours: interval.value, auto_add: autoAdd.value })
    emit('saved', status)
    emit('update:modelValue', false)
  } catch (e: any) {
    error.value = e?.message || 'Could not save'
  } finally {
    saving.value = false
  }
}

async function reset() {
  resetting.value = true
  error.value = ''
  try {
    const result = await imagesApi.sync(true)
    emit('reset', result)
    emit('update:modelValue', false)
  } catch (e: any) {
    error.value = isConflict(e) ? 'A sync is already running; try again when it finishes.' : (e?.message || 'Reset failed')
  } finally {
    resetting.value = false
  }
}
</script>

<style scoped>
.form { display: flex; flex-direction: column; gap: 16px; }
.hint { font-size: 11px; color: var(--text-muted); line-height: 1.5; }
.auto-add { border: none; display: flex; flex-direction: column; gap: 8px; }
.auto-add legend {
  font-size: 12px; color: var(--text-muted); margin-bottom: 6px; letter-spacing: 0.8px;
  text-transform: uppercase; font-family: var(--font-mono);
}
.choice {
  display: flex; gap: 10px; align-items: flex-start; cursor: pointer;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px;
  transition: border-color 0.15s;
  /* A card, not a form label: undo the global uppercase mono label style. */
  margin: 0; font-family: inherit; font-size: inherit; letter-spacing: normal; text-transform: none; color: inherit;
}
.choice:hover, .choice.on { border-color: var(--accent); }
.choice:has(input:focus-visible) { outline: 1px solid var(--accent); outline-offset: 1px; }
.choice input { width: 15px; height: 15px; margin: 2px 0 0; padding: 0; flex: none; accent-color: var(--accent); }
.choice-body { display: flex; flex-direction: column; gap: 2px; }
.choice-name { font-size: 13px; color: var(--text); }
.choice.on .choice-name { color: var(--accent); }
.choice-desc { font-size: 11px; color: var(--text-muted); line-height: 1.4; }
.form-actions { display: flex; gap: 8px; align-items: center; }
.spacer { flex: 1; }
.reset { display: flex; flex-direction: column; gap: 14px; }
.reset-q { margin: 0; font-size: 14px; color: var(--text); }
.reset-desc { margin: 0; font-size: 13px; color: var(--text-muted); line-height: 1.6; }
.reset-desc strong { color: var(--red); }
.reset .form-actions { justify-content: flex-end; }
</style>
