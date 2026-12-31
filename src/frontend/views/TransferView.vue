<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import FilePickerDialog from '../components/FilePickerDialog.vue'
import DeleteDataDialog from '../components/DeleteDataDialog.vue'
import { uniqueRemoteNames, type PickerConfirmResult } from '../picker'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Download,
  Eject,
  File,
  Folder,
  RefreshCw,
  Settings2,
  Trash2,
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
  defaultImportFolderName,
  defaultRemoteFolderName,
  destinationTarget,
  devices,
  ejectSelectedUsb,
  errorHint,
  fileName,
  formatBytes,
  formatSpeed,
  hasTargetConflicts,
  isImportTask,
  isLocked,
  isUsbTask,
  lastError,
  localScope,
  localScopeError,
  percent,
  phaseLabel,
  queue,
  queueSummary,
  refreshLocalScope,
  refreshUsbDrives,
  removeSource,
  retryActive,
  retryFailedWithOverwrite,
  selectTask,
  sendBlockReason,
  sendQueue,
  setDestinationTarget,
  settings,
  tasks,
  usbCapacityError,
  usbDrives,
  usbError,
  usbLoading,
  usbRoot,
  validateRemoteName,
  type DestinationTarget,
} from '../store/transfer'
import { IS_LAB } from '../edition'
import type { TransferSnapshot } from '../services/api'

const emit = defineEmits<{ (event: 'open-receiver'): void }>()

type FolderDialogMode = 'add' | 'rename'
const picker = ref<{
  mode: 'file' | 'folder'
  multiple: boolean
  title: string
  initialPath?: string
  rootPath?: string
} | null>(null)
const folderDialog = ref<{ path: string; mode: FolderDialogMode; key: string | null } | null>(null)
const folderDialogName = ref('')
const folderDialogError = ref<string | null>(null)
const folderDialogBusy = ref(false)
const folderDialogInput = ref<HTMLInputElement | null>(null)
const folderBatch = ref({ running: false, done: 0, total: 0 })
const showHistory = ref(false)
const showCleanup = ref(false)
const usbHint = ref<string | null>(null)
const usbHintError = ref(false)
const usbEjecting = ref(false)

const isDesktop = '__TAURI_INTERNALS__' in window
const isUsbMode = computed(() => destinationTarget.value === 'usb')
const isImportMode = computed(() => destinationTarget.value === 'usb_import')
const showsUsbPicker = computed(() => isUsbMode.value || isImportMode.value)
const selectedTask = computed(() => activeTask.value ?? tasks.value[0] ?? null)
const recentTasks = computed(() => tasks.value.slice(0, 8))

const taskVerb = computed(() =>
  isImportMode.value ? '导入' : isUsbMode.value ? '导出' : '发送',
)

const sendActionLabel = computed(() => {
  const verb = `开始${taskVerb.value}`
  return queue.value.length ? `${verb} ${queue.value.length} 项` : verb
})

const folderNameLabel = computed(() =>
  isImportMode.value
    ? '本机文件夹名'
    : isUsbMode.value
      ? 'U 盘文件夹名'
      : '远端文件夹名',
)

const destinationLabel = computed(() =>
  isImportMode.value ? '保存到' : '目标位置',
)

const blockedHint = computed(() => {
  // An empty queue already has an obvious primary action; only explain real blockers.
  if (!queue.value.length) return ''
  if (isUsbMode.value || isImportMode.value) return sendBlockReason.value
  if (!devices.value.length) return '还没有接收电脑，点左侧「接收电脑」旁的 + 添加'
  return sendBlockReason.value
})

function taskVerbFor(task: TransferSnapshot): string {
  if (isImportTask(task)) return '导入'
  if (isUsbTask(task)) return '导出'
  return '发送'
}

function resultLabel(task: TransferSnapshot): string {
  if (isImportTask(task)) return '已导入到'
  if (isUsbTask(task)) return '已导出到'
  return '已保存到'
}

function queueFallbackName(path: string): string {
  return isImportMode.value
    ? defaultImportFolderName(path)
    : defaultRemoteFolderName(path)
}

function tone(task: { status: string }): 'green' | 'blue' | 'amber' | 'red' {
  if (task.status === 'succeeded') return 'green'
  if (task.status === 'partial') return 'amber'
  if (task.status === 'failed') return 'red'
  if (task.status === 'cancelled') return 'amber'
  return 'blue'
}

function openPicker(mode: 'file' | 'folder', multiple: boolean, title: string) {
  if (isLocked.value) return
  if (isImportMode.value) {
    if (!usbRoot.value) {
      usbHintError.value = true
      usbHint.value = '请先选择来源 U 盘'
      return
    }
    picker.value = {
      mode,
      multiple,
      title: '从 U 盘添加文件或文件夹',
      initialPath: usbRoot.value,
      rootPath: usbRoot.value,
    }
    return
  }
  picker.value = {
    mode,
    multiple,
    title,
    initialPath: settings.transferRoot,
    rootPath: settings.transferRoot,
  }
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
    .map(item => item.remoteName?.trim() || queueFallbackName(item.path))
  const names = uniqueRemoteNames(pending, existingNames, queueFallbackName)
  if (!isDesktop) {
    for (const path of pending) {
      queue.value.push({
        key: path.trim().toLowerCase(),
        path,
        kind: 'folder',
        size: 0,
        fileCount: 0,
        remoteName: names.get(path) ?? queueFallbackName(path),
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
      const name = names.get(path) ?? queueFallbackName(path)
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
  folderDialogName.value = currentName || queueFallbackName(path)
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
      (item.remoteName?.trim() || queueFallbackName(item.path)) === name,
  )
  if (duplicate) {
    folderDialogError.value = '列表中已有同名文件夹，请换一个名称'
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
    item.remoteName || queueFallbackName(item.path),
  )
}

function chooseDestination(target: DestinationTarget) {
  usbHint.value = null
  usbHintError.value = false
  setDestinationTarget(target)
  if (IS_LAB && target === 'usb_import') void refreshLocalScope()
}

function openCleanup() {
  if (isLocked.value) return
  showCleanup.value = true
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
        <h2 class="block-title">{{ isImportMode ? '导入文件' : '发送文件' }}</h2>
      </div>

      <div class="auth-toggle destination-switch">
        <button :class="{ active: !isUsbMode && !isImportMode }" :disabled="isLocked" @click="chooseDestination('sftp')">发送到电脑</button>
        <button :class="{ active: isUsbMode }" :disabled="isLocked" @click="chooseDestination('usb')">
          <Usb :size="15" />导出到 U 盘
        </button>
        <button v-if="IS_LAB" :class="{ active: isImportMode }" :disabled="isLocked" @click="chooseDestination('usb_import')">
          <Download :size="15" />从 U 盘导入
        </button>
      </div>

      <div class="send-controls">
        <button class="tool-button" :disabled="isLocked" @click="chooseFile">
          <File :size="18" /><span>添加文件</span>
        </button>
        <button class="tool-button" :disabled="isLocked" @click="chooseFolder">
          <Folder :size="18" /><span>添加文件夹</span>
        </button>

        <div v-if="showsUsbPicker" class="usb-inline">
          <Usb :size="17" />
          <select
            v-model="usbRoot"
            class="usb-drive-select"
            :disabled="isLocked || usbLoading"
            @change="usbHint = null"
          >
            <option value="">
              {{ usbLoading
                ? '正在读取 U 盘…'
                : usbDrives.length
                  ? (isImportMode ? '选择来源 U 盘' : '选择 U 盘')
                  : '未检测到 U 盘' }}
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
          <Download v-if="isImportMode" :size="18" /><Usb v-else-if="isUsbMode" :size="18" /><Upload v-else :size="18" />{{ sendActionLabel }}
        </button>
      </div>

      <div v-if="isImportMode" class="destination-row import-destination">
        <span>{{ destinationLabel }}</span>
        <code>{{ localScope?.root || '正在读取本机导入目录…' }}</code>
        <template v-if="localScope">
          <span>· 可用 {{ formatBytes(localScope.free) }}</span>
          <span v-if="localScope.exists && localScope.writable" class="import-scope-ok">目录可用</span>
        </template>
        <button class="inline-action" :disabled="isLocked" @click="refreshLocalScope">刷新</button>
      </div>

      <p v-if="blockedHint" class="send-hint">
        <AlertCircle :size="15" />
        <span>{{ blockedHint }}</span>
        <button v-if="!isUsbMode && !isImportMode && !devices.length" class="inline-action trust" @click="emit('open-receiver')">去添加</button>
      </p>
      <p v-if="isImportMode && !usbRoot && !usbLoading" class="send-hint">
        <AlertCircle :size="15" />
        <span>请插入并选择来源 U 盘；导入目标固定为本机指定目录。</span>
      </p>
      <p v-if="showsUsbPicker && (usbError || usbHint)" class="send-hint" :class="{ ready: !usbError && !usbHintError }">
        <AlertCircle v-if="usbError || usbHintError" :size="15" />
        <CheckCircle2 v-else :size="15" />
        <span>{{ usbError || usbHint }}</span>
      </p>
      <p v-if="isImportMode && localScopeError" class="send-hint">
        <AlertCircle :size="15" />
        <span>{{ localScopeError }}</span>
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
            <button v-if="batch.running" class="inline-action danger" @click="cancelQueue">{{ isImportMode ? '取消导入' : isUsbMode ? '取消导出' : '取消发送' }}</button>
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
                <template v-if="item.kind === 'folder'">{{ item.fileCount }} 个文件 · {{ formatBytes(item.size) }} · {{ isImportMode ? '本机文件夹' : isUsbMode ? 'U盘文件夹' : '远端' }}：{{ item.remoteName || '默认' }}</template>
                <template v-else>{{ item.path }}</template>
                <template v-if="item.error"> · {{ item.error }}</template>
              </small>
            </span>
            <span v-if="!batch.running" class="queue-row-actions">
              <button v-if="item.kind === 'folder'" class="icon-button small" :aria-label="`修改${folderNameLabel}`" @click="editFolderName(item)">
                <Settings2 :size="15" />
              </button>
              <button class="icon-button small" aria-label="从列表移除" @click="removeSource(item.key)">
                <X :size="15" />
              </button>
            </span>
          </div>
        </div>
        <div v-if="batch.running || batchMessage" class="queue-foot">
          <span v-if="batch.running">正在{{ taskVerb }} {{ Math.min(batch.done + 1, batch.total) }}/{{ batch.total }}</span>
          <span v-else>{{ batchMessage }}</span>
          <button
            v-if="!batch.running && hasTargetConflicts"
            class="primary-button queue-overwrite"
            @click="retryFailedWithOverwrite"
          ><RefreshCw :size="18" />覆盖并重新{{ taskVerb }}</button>
        </div>
      </div>
    </section>

    <section v-if="IS_LAB && isImportMode" class="send-panel cleanup-panel">
      <div class="panel-heading">
        <div class="panel-title-group">
          <span class="panel-icon"><Trash2 :size="16" /></span>
          <div>
            <h2 class="block-title">本机数据清理</h2>
            <p>只允许删除固定导入目录内的文件，不会改动 iRecon 的配置、密码和日志。</p>
          </div>
        </div>
        <button
          class="inline-action danger"
          :disabled="isLocked || !localScope?.exists"
          @click="openCleanup"
        >
          <Trash2 :size="15" />选择要删除的文件
        </button>
      </div>
      <div class="destination-row cleanup-scope">
        <code>{{ localScope?.root || '正在读取本机导入目录…' }}</code>
        <span v-if="localScope">· 可用 {{ formatBytes(localScope.free) }}</span>
      </div>
      <p v-if="localScope && !localScope.exists" class="send-hint">
        <AlertCircle :size="15" /><span>导入目录不存在：{{ localScope.root }}</span>
      </p>
      <p v-else-if="localScope && !localScope.writable" class="send-hint">
        <AlertCircle :size="15" /><span>导入目录不可写，请检查目录权限。</span>
      </p>
      <p v-else class="log-hint">删除默认移到回收站；永久删除需要再次确认。</p>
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
          <button v-if="selectedTask.status === 'running' || selectedTask.status === 'queued'" class="inline-action danger" @click="cancelActive">停止{{ taskVerbFor(selectedTask) }}</button>
          <button v-if="selectedTask.status === 'failed' || selectedTask.status === 'cancelled' || selectedTask.status === 'partial'" class="inline-action retry-action" :disabled="busy" @click="retryActive()">
            <RefreshCw :size="16" />重新{{ taskVerbFor(selectedTask) }}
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
          <span>{{ resultLabel(selectedTask) }}：<code>{{ selectedTask.result.remote_path }}</code></span>
          <span>成功 {{ selectedTask.result.ok_count }} · 失败 {{ selectedTask.result.failed_count }}</span>
          <span
            v-for="failure in selectedTask.result.files.filter(item => !item.ok)"
            :key="failure.rel_path"
            class="failure-line"
          >{{ failure.rel_path }}：{{ errorHint(failure.error_code) || failure.error }}</span>
        </template>
        <template v-else>
          <span>{{ resultLabel(selectedTask) }}：<code>{{ selectedTask.result.remote_path }}</code></span>
          <span v-if="selectedTask.result.sha256">校验值：<code>{{ selectedTask.result.sha256 }}</code></span>
          <span v-if="selectedTask.result.resumed_from">从上次中断处继续（已传 {{ formatBytes(selectedTask.result.resumed_from) }}）</span>
        </template>
        <span v-if="selectedTask.result.companion?.remote_path">
          附带 DICOM 信息：<code>{{ selectedTask.result.companion.remote_path }}</code>
        </span>
        <span v-if="selectedTask.result.companion?.error" class="failure-line">
          附带 DICOM 信息失败：{{ selectedTask.result.companion.error }}
        </span>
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
    :initial-path="picker.initialPath"
    :root-path="picker.rootPath"
    @close="picker = null"
    @confirm="handlePickerConfirm"
  />

  <DeleteDataDialog v-if="showCleanup" @close="showCleanup = false" />
</template>
