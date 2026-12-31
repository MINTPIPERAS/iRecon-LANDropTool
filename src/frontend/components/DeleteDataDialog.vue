<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertTriangle, Trash2, X } from '@lucide/vue'
import FilePickerDialog from './FilePickerDialog.vue'
import type { LocalDeleteResult } from '../services/api'
import {
  deleteLocalFiles,
  localScope,
  refreshLocalScope,
} from '../store/transfer'

const emit = defineEmits<{ (event: 'close'): void }>()

const picking = ref(true)
const selected = ref<string[]>([])
const permanent = ref(false)
const confirmedPermanent = ref(false)
const busy = ref(false)
const error = ref<string | null>(null)
const result = ref<LocalDeleteResult | null>(null)

const scopeRoot = computed(() => localScope.value?.root ?? '')
const selectedCount = computed(() => selected.value.length)

function close() {
  if (busy.value) return
  emit('close')
}

function handlePick(selection: { files: string[]; folders: string[] }) {
  selected.value = [...selection.files, ...selection.folders]
  picking.value = false
  permanent.value = false
  confirmedPermanent.value = false
  error.value = null
  result.value = null
}

function backToPicker() {
  if (busy.value) return
  picking.value = true
  error.value = null
  result.value = null
}

async function runDelete() {
  if (!selectedCount.value || busy.value) return
  if (!scopeRoot.value) {
    error.value = '本机导入目录不可用'
    return
  }
  if (permanent.value && !confirmedPermanent.value) {
    error.value = '永久删除前请勾选确认'
    return
  }
  busy.value = true
  error.value = null
  result.value = null
  const response = await deleteLocalFiles(selected.value, permanent.value)
  busy.value = false
  if (typeof response === 'string') {
    error.value = response
    return
  }
  result.value = response
  // Keep only the failed paths so a retry targets exactly what is left.
  selected.value = response.failed.map(item => item.path)
  void refreshLocalScope()
}

function finish() {
  if (result.value?.failed.length) {
    error.value = '部分文件未能删除，请处理后重试'
    result.value = null
    return
  }
  close()
}
</script>

<template>
  <FilePickerDialog
    v-if="picking"
    mode="any"
    :multiple="true"
    :root-path="scopeRoot"
    :initial-path="scopeRoot"
    title="选择要删除的文件或文件夹"
    confirm-label="下一步"
    @close="close"
    @confirm="handlePick"
  />

  <Teleport v-else to="body">
    <div class="modal-backdrop" @click.self="close">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="delete-dialog-title">
        <div class="modal-head">
          <h3 id="delete-dialog-title">确认删除</h3>
          <button class="text-button" aria-label="关闭" :disabled="busy" @click="close">
            <X :size="18" />
          </button>
        </div>

        <p class="modal-copy">
          只能删除 <code>{{ scopeRoot }}</code> 内的文件；iRecon 的配置、密码和日志不会被删除。
        </p>
        <div v-if="selectedCount" class="delete-list">
          <span v-for="path in selected" :key="path">{{ path }}</span>
        </div>
        <p v-else class="modal-copy">没有剩余待删除的文件。</p>

        <template v-if="selectedCount">
          <label class="delete-option">
            <input v-model="permanent" type="radio" :value="false" :disabled="busy" />
            <span>移到回收站（可恢复）</span>
          </label>
          <label class="delete-option">
            <input v-model="permanent" type="radio" :value="true" :disabled="busy" />
            <span>永久删除（不可恢复）</span>
          </label>
          <label v-if="permanent" class="remember delete-confirm-check">
            <input v-model="confirmedPermanent" type="checkbox" :disabled="busy" />
            <span>我确认这些文件删除后无法恢复</span>
          </label>
          <p v-else class="modal-hint">
            回收站是否可用取决于磁盘设置；不可用时 Windows 可能直接永久删除。
          </p>
        </template>

        <p v-if="error" class="modal-error">{{ error }}</p>
        <p v-if="result" class="modal-hint delete-result">
          已删除 {{ result.removed.length }} 项<template v-if="result.failed.length">，失败 {{ result.failed.length }} 项</template>。
        </p>
        <div v-if="result?.failed.length" class="delete-failures">
          <span v-for="item in result.failed" :key="item.path">{{ item.path }}：{{ item.error }}</span>
        </div>

        <div class="modal-actions">
          <button class="inline-action" :disabled="busy" @click="backToPicker">返回选择</button>
          <button class="inline-action" :disabled="busy" @click="close">取消</button>
          <button
            v-if="selectedCount"
            class="primary-button danger"
            :disabled="busy || (permanent && !confirmedPermanent)"
            @click="runDelete"
          >
            <Trash2 :size="16" />{{ busy ? '正在删除…' : `删除 ${selectedCount} 项` }}
          </button>
          <button v-else class="primary-button" :disabled="busy" @click="finish">完成</button>
        </div>

        <p class="delete-note">
          <AlertTriangle :size="15" />
          <span>删除操作不可撤销；请确认路径后再执行。</span>
        </p>
      </div>
    </div>
  </Teleport>
</template>
