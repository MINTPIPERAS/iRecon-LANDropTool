<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import FilePickerDialog from '../components/FilePickerDialog.vue'
import { uniqueRemoteNames, type PickerConfirmResult } from '../picker'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Eject,
  File,
  Folder,
  RefreshCw,
  Settings2,
  Upload,
  Usb,
  X,
} from '@lucide/vue'
import {
  activeTask,
  addFiles,
  addFolder,
  batch,
  batchMessage,
  busy,
  canSend,
  cancelActive,
  cancelQueue,
  clearQueue,
  defaultRemoteFolderName,
  destinationTarget,
  devices,
  ejectSelectedUsb,
  errorHint,
  fileName,
  formatBytes,
  formatSpeed,
  hasTargetConflicts,
  isLocked,
  isUsbTask,
  lastError,
  percent,
  phaseLabel,
  queue,
  queueSummary,
  refreshUsbDrives,
  removeSource,
  retryActive,
  retryFailedWithOverwrite,
  selectTask,
  sendBlockReason,
  sendQueue,
  setDestinationTarget,
  tasks,
  usbCapacityError,
  usbDrives,
  usbError,
  usbLoading,
  usbRoot,
  validateRemoteName,
} from '../store/transfer'

const emit = defineEmits<{ (event: 'open-receiver'): void }>()

type FolderDialogMode = 'add' | 'rename'
const picker = ref<{ mode: 'file' | 'folder'; multiple: boolean; title: string } | null>(null)
const folderDialog = ref<{ path: string; mode: FolderDialogMode; key: string | null } | null>(null)
const folderDialogName = ref('')
const folderDialogError = ref<string | null>(null)
const folderDialogBusy = ref(false)
const folderDialogInput = ref<HTMLInputElement | null>(null)
const folderBatch = ref({ running: false, done: 0, total: 0 })
const showHistory = ref(false)
const usbHint = ref<string | null>(null)
const usbHintError = ref(false)
const usbEjecting = ref(false)

const isDesktop = '__TAURI_INTERNALS__' in window
const isUsbMode = computed(() => destinationTarget.value === 'usb')
const selectedTask = computed(() => activeTask.value ?? tasks.value[0] ?? null)
const recentTasks = computed(() => tasks.value.slice(0, 8))

const sendActionLabel = computed(() => {
  const verb = isUsbMode.value ? '开始导出' : '开始发送'
  return queue.value.length ? `${verb} ${queue.value.length} 项` : verb
})

const folderNameLabel = computed(() =>
  isUsbMode.value ? 'U 盘文件夹名' : '远端文件夹名',
)

const blockedHint = computed(() => {
  // An empty queue already has an obvious primary action; only explain real blockers.
  if (!queue.value.length) return ''
  if (isUsbMode.value) return sendBlockReason.value
  if (!devices.value.length) return '还没有接收电脑，点左侧「接收电脑」旁的 + 添加'
  return sendBlockReason.value
})

function tone(task: { status: string }): 'green' | 'blue' | 'amber' | 'red' {
  if (task.status === 'succeeded') return 'green'
  if (task.status === 'partial') return 'amber'
  if (task.status === 'failed') return 'red'
  if (task.status === 'cancelled') return 'amber'
  return 'blue'
}

function openPicker(mode: 'file' | 'folder', multiple: boolean, title: string) {
  if (isLocked.value) return
  picker.value = { mode, multiple, title }
}

function chooseFile() {
  openPicker('file', true, '添加文件或文件夹')
}

function chooseFolder() {
  openPicker('folder', true, '添加文件或文件夹')
}

function handlePickerConfirm(result: PickerConfirmResult) {
  picker.value = null
  if (result.files.length) addFiles(result.files)
  if (result.folders.length === 1) {
    openFolderDialog(result.folders[0], 'add')
  } else if (result.folders.length > 1) {
    void addFoldersFromPicker(result.folders)
  }
}

async function addFoldersFromPicker(paths: string[]) {
  const pending = paths.filter(
    path => !queue.value.some(item => item.key === path.trim().toLowerCase()),
  )
  if (!pending.length) return
  const existingNames = queue.value
    .filter(item => item.kind === 'folder')
    .map(item => item.remoteName?.trim() || defaultRemoteFolderName(item.path))
  const names = uniqueRemoteNames(pending, existingNames)
  if (!isDesktop) {
    for (const path of pending) {
      queue.value.push({
        key: path.trim().toLowerCase(),
        path,
        kind: 'folder',
        size: 0,
        fileCount: 0,
        remoteName: names.get(path) ?? defaultRemoteFolderName(path),
      })
    }
    return
  }
  const errors: string[] = []
  busy.value = true
  try {
    for (let index = 0; index < pending.length; index += 1) {
      const path = pending[index]
      folderBatch.value = { running: true, done: index, total: pending.length }
      const name = names.get(path) ?? defaultRemoteFolderName(path)
      const error = await addFolder(path, name)
      if (error) errors.push(`${fileName(path)}：${error}`)
    }
  } finally {
    folderBatch.value = { running: false, done: pending.length, total: pending.length }
    busy.value = false
  }
  if (errors.length) lastError.value = errors.join('；')
}

function openFolderDialog(
  path: string,
  mode: FolderDialogMode,
  key: string | null = null,
  currentName = '',
) {
  if (isLocked.value) return
  folderDialog.value = { path, mode, key }
  folderDialogName.value = currentName || defaultRemoteFolderName(path)
  folderDialogError.value = null
  folderDialogBusy.value = false
  void nextTick(() => {
    folderDialogInput.value?.focus()
    folderDialogInput.value?.select()
  })
}

function closeFolderDialog() {
  if (folderDialogBusy.value) return
  folderDialog.value = null
  folderDialogError.value = null
}

async function confirmFolderDialog() {
  const dialog = folderDialog.value
  if (!dialog || folderDialogBusy.value) return
  if (isLocked.value) {
    folderDialogError.value = '正在发送，请等待这一批完成'
    return
  }
  const name = folderDialogName.value.trim()
  const nameError = validateRemoteName(name)
  if (nameError) {
    folderDialogError.value = nameError
    return
  }
  const duplicate = queue.value.some(
    item =>
      item.kind === 'folder' &&
      item.key !== dialog.key &&
      (item.remoteName?.trim() || defaultRemoteFolderName(item.path)) === name,
  )
  if (duplicate) {
    folderDialogError.value = '列表中已有同名远端文件夹，请换一个名称'
    return
  }
  if (dialog.mode === 'rename') {
    const item = queue.value.find(entry => entry.key === dialog.key)
    if (item) item.remoteName = name
    closeFolderDialog()
    return
  }
  if (!isDesktop) {
    queue.value.push({
      key: `preview-folder-${queue.value.length}`,
      path: dialog.path,
      kind: 'folder',
      size: 0,
      fileCount: 0,
      remoteName: name,
    })
    closeFolderDialog()
    return
  }
  folderDialogBusy.value = true
  const scanError = await addFolder(dialog.path, name)
  folderDialogBusy.value = false
  if (scanError) {
    folderDialogError.value = scanError
    return
  }
  closeFolderDialog()
}

function editFolderName(item: {
  key: string
  path: string
  kind: 'file' | 'folder'
  remoteName?: string
}) {
  if (item.kind !== 'folder' || batch.value.running) return
  openFolderDialog(
    item.path,
    'rename',
    item.key,
    item.remoteName || defaultRemoteFolderName(item.path),
  )
}

function chooseDestination(target: 'sftp' | 'usb') {
  usbHint.value = null
  usbHintError.value = false
  setDestinationTarget(target)
}

async function refreshDrives() {
  usbHint.value = null
  usbHintError.value = false
  await refreshUsbDrives()
}

async function ejectUsbAt(path?: string) {
  const target = path || usbRoot.value
  if (!target) {
    usbHintError.value = true
    usbHint.value = '请先选择 U 盘'
    return
  }
  usbEjecting.value = true
  usbHint.value = null
  usbHintError.value = false
  const error = await ejectSelectedUsb(target)
  usbEjecting.value = false
  usbHintError.value = Boolean(error)
  usbHint.value = error ?? '已安全弹出，可以拔出 U 盘'
}
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">发送文件</h2>
      </div>

      <div class="auth-toggle destination-switch">
        <button :class="{ active: !isUsbMode }" :disabled="isLocked" @click="chooseDestination('sftp')">发送到电脑</button>
        <button :class="{ active: isUsbMode }" :disabled="isLocked" @click="chooseDestination('usb')">
          <Usb :size="15" />导出到 U 盘
        </button>
      </div>

      <div class="send-controls">
        <button class="tool-button" :disabled="isLocked" @click="chooseFile">
          <File :size="18" /><span>添加文件</span>
        </button>
        <button class="tool-button" :disabled="isLocked" @click="chooseFolder">
          <Folder :size="18" /><span>添加文件夹</span>
        </button>

        <div v-if="isUsbMode" class="usb-inline">
          <Usb :size="17" />
          <select
            v-model="usbRoot"
            class="usb-drive-select"
            :disabled="isLocked || usbLoading"
            @change="usbHint = null"
          >
            <option value="">
              {{ usbLoading ? '正在读取 U 盘…' : (usbDrives.length ? '选择 U 盘' : '未检测到 U 盘') }}
            </option>
            <option v-for="drive in usbDrives" :key="drive.path" :value="drive.path">
              {{ drive.letter }} {{ drive.label || 'U 盘' }} · 可用 {{ formatBytes(drive.free) }}
            </option>
          </select>
          <button class="icon-button small" aria-label="刷新 U 盘列表" :disabled="usbLoading || isLocked" @click="refreshDrives">
            <RefreshCw :size="16" :class="{ spinning: usbLoading }" />
          </button>
          <button class="inline-action" :disabled="!usbRoot || isLocked || usbEjecting" @click="ejectUsbAt()">
            <Eject :size="15" />{{ usbEjecting ? '正在弹出…' : '安全弹出' }}
          </button>
        </div>

        <span class="send-spacer"></span>

        <button class="primary-button send-action" :disabled="!canSend" @click="sendQueue">
          <Usb v-if="isUsbMode" :size="18" /><Upload v-else :size="18" />{{ sendActionLabel }}
        </button>
      </div>

      <p v-if="blockedHint" class="send-hint">
        <AlertCircle :size="15" />
        <span>{{ blockedHint }}</span>
        <button v-if="!isUsbMode && !devices.length" class="inline-action trust" @click="emit('open-receiver')">去添加</button>
      </p>
      <p v-if="isUsbMode && (usbError || usbHint)" class="send-hint" :class="{ ready: !usbError && !usbHintError }">
        <AlertCircle v-if="usbError || usbHintError" :size="15" />
        <CheckCircle2 v-else :size="15" />
        <span>{{ usbError || usbHint }}</span>
      </p>
      <p v-if="folderBatch.running" class="send-hint ready">
        <RefreshCw :size="15" class="spinning" />
        <span>正在读取文件夹 {{ Math.min(folderBatch.done + 1, folderBatch.total) }}/{{ folderBatch.total }}…</span>
      </p>

      <div v-if="queue.length" class="queue-panel">
        <div class="queue-head">
          <span class="queue-title">
            {{ queue.length }} 项<template v-if="queueSummary.size"> · {{ formatBytes(queueSummary.size) }}</template>
          </span>
          <span class="queue-head-actions">
            <button v-if="batch.running" class="inline-action danger" @click="cancelQueue">{{ isUsbMode ? '取消导出' : '取消发送' }}</button>
            <button v-else class="inline-action" @click="clearQueue">清空列表</button>
          </span>
        </div>
        <div class="queue-list">
          <div v-for="item in queue" :key="item.key" class="queue-row">
            <span class="queue-icon">
              <Folder v-if="item.kind === 'folder'" :size="16" />
              <File v-else :size="16" />
            </span>
            <span class="queue-copy">
              <strong>{{ fileName(item.path) }}</strong>
              <small>
                <template v-if="item.kind === 'folder'">{{ item.fileCount }} 个文件 · {{ formatBytes(item.size) }} · {{ isUsbMode ? 'U盘文件夹' : '远端' }}：{{ item.remoteName || '默认' }}</template>
                <template v-else>{{ item.path }}</template>
                <template v-if="item.error"> · {{ item.error }}</template>
              </small>
            </span>
            <span v-if="!batch.running" class="queue-row-actions">
              <button v-if="item.kind === 'folder'" class="icon-button small" :aria-label="isUsbMode ? '修改 U 盘文件夹名' : '修改远端文件夹名'" @click="editFolderName(item)">
                <Settings2 :size="15" />
              </button>
              <button class="icon-button small" aria-label="从列表移除" @click="removeSource(item.key)">
                <X :size="15" />
              </button>
            </span>
          </div>
        </div>
        <div v-if="batch.running || batchMessage" class="queue-foot">
          <span v-if="batch.running">正在{{ isUsbMode ? '导出' : '发送' }} {{ Math.min(batch.done + 1, batch.total) }}/{{ batch.total }}</span>
          <span v-else>{{ batchMessage }}</span>
          <button
            v-if="!batch.running && hasTargetConflicts"
            class="primary-button queue-overwrite"
            @click="retryFailedWithOverwrite"
          ><RefreshCw :size="18" />{{ isUsbMode ? '覆盖并重新导出' : '覆盖并重发' }}</button>
        </div>
      </div>
    </section>

    <section v-if="selectedTask" class="active-panel" :class="tone(selectedTask)">
      <div class="active-head">
        <span class="file-icon" :class="tone(selectedTask)"><File :size="19" /></span>
        <div class="file-meta">
          <strong>
            {{ fileName(selectedTask.request.local_path) }}
            <span v-if="selectedTask.source === 'schedule'" class="source-tag">定时</span>
          </strong>
          <small>
            {{ selectedTask.message }}
            <template v-if="selectedTask.files_total"> · 第 {{ selectedTask.files_done }}/{{ selectedTask.files_total }} 个</template>
            <template v-if="selectedTask.current_file"> · {{ fileName(selectedTask.current_file) }}</template>
            <template v-if="selectedTask.error"> · {{ errorHint(selectedTask.error_code) || selectedTask.error }}</template>
          </small>
        </div>
        <div class="active-actions">
          <button v-if="selectedTask.status === 'running' || selectedTask.status === 'queued'" class="inline-action danger" @click="cancelActive">{{ isUsbTask(selectedTask) ? '停止导出' : '停止发送' }}</button>
          <button v-if="selectedTask.status === 'failed' || selectedTask.status === 'cancelled' || selectedTask.status === 'partial'" class="inline-action retry-action" :disabled="busy" @click="retryActive()">
            <RefreshCw :size="16" />{{ isUsbTask(selectedTask) ? '重新导出' : '重新发送' }}
          </button>
          <button v-if="selectedTask.status === 'failed' || selectedTask.status === 'cancelled' || selectedTask.status === 'partial'" class="inline-action retry-action" :disabled="busy" @click="retryActive(true)">
            <RefreshCw :size="16" />覆盖重试
          </button>
        </div>
      </div>
      <div class="progress-label">
        <span :class="`status-text ${tone(selectedTask)}`">{{ phaseLabel(selectedTask) }}</span>
        <span v-if="selectedTask.phase === 'verifying'">
          正在核对文件 {{ formatBytes(selectedTask.verified) }} / {{ formatBytes(selectedTask.verify_total || selectedTask.total) }}
        </span>
        <span v-else>{{ formatBytes(selectedTask.sent) }} / {{ formatBytes(selectedTask.total) }} · {{ formatSpeed(selectedTask.speed) }} · {{ percent(selectedTask) }}%</span>
      </div>
      <div class="progress-track tall">
        <span :class="`progress-fill ${tone(selectedTask)}`" :style="{ width: `${percent(selectedTask)}%` }"></span>
      </div>
      <div v-if="selectedTask.result" class="result-row">
        <template v-if="selectedTask.result.files">
          <span>已保存到：<code>{{ selectedTask.result.remote_path }}</code></span>
          <span>成功 {{ selectedTask.result.ok_count }} · 失败 {{ selectedTask.result.failed_count }}</span>
          <span
            v-for="failure in selectedTask.result.files.filter(item => !item.ok)"
            :key="failure.rel_path"
            class="failure-line"
          >{{ failure.rel_path }}：{{ errorHint(failure.error_code) || failure.error }}</span>
        </template>
        <template v-else>
          <span>已保存到：<code>{{ selectedTask.result.remote_path }}</code></span>
          <span v-if="selectedTask.result.sha256">校验值：<code>{{ selectedTask.result.sha256 }}</code></span>
          <span v-if="selectedTask.result.resumed_from">从上次中断处继续（已传 {{ formatBytes(selectedTask.result.resumed_from) }}）</span>
        </template>
        <button
          v-if="isUsbTask(selectedTask)"
          class="inline-action"
          :disabled="usbEjecting || isLocked"
          @click="ejectUsbAt(selectedTask.request.usb_root || undefined)"
        >
          <Eject :size="15" />{{ usbEjecting ? '正在弹出…' : '安全弹出 U 盘' }}
        </button>
      </div>
    </section>

    <div v-if="lastError" class="error-banner">
      <AlertCircle :size="17" /><span>{{ lastError }}</span>
    </div>

    <section class="history-panel">
      <button
        class="history-toggle"
        :aria-expanded="showHistory"
        @click="showHistory = !showHistory"
      >
        <ChevronDown :size="18" class="history-chevron" :class="{ open: showHistory }" />
        <span class="history-title">传输记录</span>
        <span class="history-count">{{ tasks.length }}</span>
        <span v-if="recentTasks.length" class="history-latest">{{ recentTasks[0].message }}</span>
      </button>

      <div v-if="showHistory" class="history-table">
        <div class="table-header"><span>文件</span><span>状态</span><span>大小</span></div>
        <div v-if="!recentTasks.length" class="empty-row">还没有传输记录</div>
        <button v-for="task in recentTasks" :key="task.id" class="transfer-row" @click="selectTask(task.id)">
          <div class="file-cell">
            <span class="file-icon" :class="tone(task)"><File :size="19" /></span>
            <span class="file-meta">
              <strong>
                {{ fileName(task.request.local_path) }}
                <span v-if="task.source === 'schedule'" class="source-tag">定时</span>
              </strong>
              <small>{{ task.message }}<template v-if="task.error"> · {{ errorHint(task.error_code) || task.error }}</template></small>
            </span>
          </div>
          <div class="progress-cell">
            <div class="progress-label">
              <span :class="`status-text ${tone(task)}`">{{ phaseLabel(task) }}</span>
              <span>{{ percent(task) }}%</span>
            </div>
            <div class="progress-track"><span :class="`progress-fill ${tone(task)}`" :style="{ width: `${percent(task)}%` }"></span></div>
          </div>
          <div class="size-cell">{{ formatBytes(task.total) }}</div>
        </button>
      </div>
    </section>
  </div>

  <Teleport to="body">
    <div v-if="folderDialog" class="modal-backdrop" @click.self="closeFolderDialog">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="folder-dialog-title">
        <div class="modal-head">
          <h3 id="folder-dialog-title">{{ folderDialog.mode === 'rename' ? `修改${folderNameLabel}` : folderNameLabel }}</h3>
          <button class="text-button" aria-label="关闭" @click="closeFolderDialog"><X :size="18" /></button>
        </div>
        <p class="modal-copy">本地文件夹：<code>{{ fileName(folderDialog.path) }}</code></p>
        <label class="field">
          <span>{{ folderNameLabel }}</span>
          <input
            ref="folderDialogInput"
            v-model="folderDialogName"
            maxlength="255"
            placeholder="例如 2026-11-17_project"
            @keydown.enter.prevent="confirmFolderDialog"
            @keydown.esc.prevent="closeFolderDialog"
          />
        </label>
        <p v-if="folderDialogError" class="modal-error">{{ folderDialogError }}</p>
        <div class="modal-actions">
          <button class="inline-action" :disabled="folderDialogBusy" @click="closeFolderDialog">取消</button>
          <button class="primary-button" :disabled="folderDialogBusy" @click="confirmFolderDialog">
            {{ folderDialogBusy ? '添加中…' : '确定' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>

  <FilePickerDialog
    v-if="picker"
    :mode="picker.mode"
    :multiple="picker.multiple"
    :title="picker.title"
    @close="picker = null"
    @confirm="handlePickerConfirm"
  />
</template>
