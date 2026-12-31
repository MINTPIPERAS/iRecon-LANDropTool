<script setup lang="ts">
import { onMounted, ref } from 'vue'
import FilePickerDialog from '../components/FilePickerDialog.vue'
import type { PickerConfirmResult } from '../picker'
import { Plus, RefreshCw, X } from '@lucide/vue'
import {
  addSchedule,
  busy,
  defaultScheduleFolderName,
  deleteSchedule,
  devices,
  fileName,
  refreshScheduleStatus,
  resetScheduleDraft,
  runScheduleNow,
  scheduleDraft,
  scheduleStatus,
  schedules,
  settings,
  toggleSchedule,
} from '../store/transfer'

const scheduleHint = ref<string | null>(null)
const picker = ref<{ mode: 'file' | 'folder' } | null>(null)
const WEEKDAY_LABELS = ['一', '二', '三', '四', '五', '六', '日']

onMounted(() => {
  if (!scheduleDraft.deviceId) resetScheduleDraft()
  void refreshScheduleStatus()
})

function chooseScheduleSource() {
  picker.value = { mode: 'file' }
}

function chooseScheduleFolder() {
  picker.value = { mode: 'folder' }
}

function handlePickerConfirm(result: PickerConfirmResult) {
  picker.value = null
  if (result.files.length) {
    scheduleDraft.sourcePath = result.files[0]
    scheduleDraft.recursive = false
    scheduleDraft.remoteName = ''
  } else if (result.folders.length) {
    scheduleDraft.sourcePath = result.folders[0]
    scheduleDraft.recursive = true
    scheduleDraft.remoteName = defaultScheduleFolderName(result.folders[0])
  }
}

function toggleDraftWeekday(day: number) {
  const index = scheduleDraft.weekdays.indexOf(day)
  if (index >= 0) scheduleDraft.weekdays.splice(index, 1)
  else scheduleDraft.weekdays.push(day)
}

function deviceLabel(id: string): string {
  const device = devices.value.find(item => item.id === id)
  return device ? device.name || device.host : '设备已删除'
}

function scheduleModeLabel(item: {
  mode: string
  time: string
  weekdays: number[]
  date: string
  time_window?: boolean
  end_time?: string
}): string {
  const overnight = item.time_window && item.end_time && item.end_time <= item.time ? '（次日）' : ''
  const span = item.time_window && item.end_time ? `${item.time}–${item.end_time}${overnight}` : item.time
  if (item.mode === 'once') return `${item.date} ${span}`
  if (item.mode === 'daily') return `每天 ${span}`
  const days = item.weekdays.map(day => `周${WEEKDAY_LABELS[day] ?? day}`).join('、')
  return `${days || '每周'} ${span}`
}

function scheduleNextLabel(id: string): string {
  const status = scheduleStatus.value[id]
  if (!status) return '—'
  if (status.active_window_end_at) {
    return `进行中，至 ${status.active_window_end_at.replace('T', ' ').slice(11, 16)}`
  }
  if (status.missed) return '上次未执行'
  return status.next_run_at ? status.next_run_at.replace('T', ' ').slice(0, 16) : '—'
}

function scheduleStatusLabel(status: string): string {
  switch (status) {
    case 'succeeded':
      return '成功'
    case 'partial':
      return '部分完成'
    case 'failed':
      return '失败'
    case 'cancelled':
      return '已取消'
    case 'running':
      return '执行中'
    default:
      return '未执行'
  }
}

function scheduleLastRun(item: {
  id: string
  last_run_at: string
  last_run_status: string
}): { at: string; status: string } {
  const status = scheduleStatus.value[item.id]
  return {
    at: status?.last_run_at ?? item.last_run_at,
    status: status?.last_run_status ?? item.last_run_status,
  }
}

async function submitSchedule() {
  scheduleHint.value = null
  const error = await addSchedule()
  scheduleHint.value = error ?? '已添加'
}

async function removeScheduleItem(id: string) {
  const confirmed = window.confirm('删除这个定时任务？系统里的计划任务也会一并移除。')
  if (!confirmed) return
  const error = await deleteSchedule(id)
  if (error) scheduleHint.value = error
}

async function toggleScheduleEnabled(id: string) {
  const error = await toggleSchedule(id)
  if (error) scheduleHint.value = error
}

async function runScheduleItem(id: string) {
  scheduleHint.value = null
  const error = await runScheduleNow(id)
  if (error) scheduleHint.value = error
}
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">定时任务</h2>
      </div>

      <div class="form-grid">
        <label class="field"><span>任务名称</span>
          <input v-model="scheduleDraft.name" placeholder="例如 每晚备份" />
        </label>
        <label class="field wide"><span>来源</span>
          <div class="log-dir-row">
            <input v-model="scheduleDraft.sourcePath" placeholder="选择文件或文件夹" readonly />
            <button class="inline-action" :disabled="scheduleDraft.timeWindow" @click="chooseScheduleSource">文件</button>
            <button class="inline-action" @click="chooseScheduleFolder">文件夹</button>
          </div>
        </label>
        <label v-if="scheduleDraft.recursive" class="field wide"><span>远端文件夹名</span>
          <input v-model="scheduleDraft.remoteName" placeholder="例如 {date}_项目备份" />
        </label>
        <label class="field"><span>目标设备</span>
          <select v-model="scheduleDraft.deviceId" class="log-select">
            <option v-for="device in devices" :key="device.id" :value="device.id">{{ device.name || device.host }}</option>
          </select>
        </label>
        <label class="field"><span>发送方式</span>
          <select v-model="scheduleDraft.timeWindow" class="log-select">
            <option :value="false">单次时刻</option>
            <option :value="true">时间段</option>
          </select>
        </label>
        <label class="field"><span>模式</span>
          <select v-model="scheduleDraft.mode" class="log-select">
            <option value="once">一次性</option>
            <option value="daily">每天</option>
            <option value="weekly">每周</option>
          </select>
        </label>
        <label class="field narrow"><span>{{ scheduleDraft.timeWindow ? '开始时间' : '时间' }}</span>
          <input v-model="scheduleDraft.time" type="time" />
        </label>
        <label v-if="scheduleDraft.timeWindow" class="field narrow"><span>结束时间</span>
          <input v-model="scheduleDraft.endTime" type="time" />
        </label>
        <label v-if="scheduleDraft.mode === 'once'" class="field narrow"><span>{{ scheduleDraft.timeWindow ? '开始日期' : '日期' }}</span>
          <input v-model="scheduleDraft.date" type="date" />
        </label>
      </div>
      <p v-if="scheduleDraft.timeWindow" class="log-hint">
        进入时间段后扫描文件夹一次并发送已有内容；到结束时间仍未传完会停止并清理远端 .irecon.part。
        <template v-if="scheduleDraft.endTime && scheduleDraft.endTime <= scheduleDraft.time">结束时间早于开始时间，将跨到次日。</template>
        时间段模式仅支持文件夹。
      </p>

      <div v-if="scheduleDraft.mode === 'weekly'" class="weekday-row">
        <span>星期</span>
        <button
          v-for="(label, index) in WEEKDAY_LABELS"
          :key="index"
          class="hotkey-mod"
          :class="{ active: scheduleDraft.weekdays.includes(index) }"
          @click="toggleDraftWeekday(index)"
        >{{ label }}</button>
      </div>

      <div class="log-meta">
        <label class="remember">
          <input v-model="scheduleDraft.overwrite" type="checkbox" />
          <span>覆盖远端同名文件</span>
        </label>
        <button class="primary-button" :disabled="busy" @click="submitSchedule">
          <Plus :size="18" />添加任务
        </button>
      </div>
      <p v-if="scheduleHint" class="log-hint">{{ scheduleHint }}</p>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">任务列表</h2>
        <button class="inline-action" :disabled="busy" @click="refreshScheduleStatus">
          <RefreshCw :size="16" />刷新
        </button>
      </div>
      <div class="schedule-list">
        <div v-if="!schedules.length" class="empty-row">还没有定时任务</div>
        <div v-for="item in schedules" :key="item.id" class="schedule-row">
          <label class="schedule-toggle">
            <input type="checkbox" :checked="item.enabled" @change="toggleScheduleEnabled(item.id)" />
          </label>
          <span class="schedule-copy">
            <strong>{{ item.name }}</strong>
            <small>{{ fileName(item.source_path) }} · {{ deviceLabel(item.device_id) }} · {{ scheduleModeLabel(item) }}</small>
            <small v-if="item.recursive" class="schedule-meta">远端文件夹：{{ item.remote_name || '默认' }}</small>
            <small class="schedule-meta">
              下次：{{ scheduleNextLabel(item.id) }}
              <template v-if="scheduleLastRun(item).at"> · 上次：{{ scheduleStatusLabel(scheduleLastRun(item).status) }}</template>
            </small>
          </span>
          <span class="schedule-actions">
            <button class="inline-action" :disabled="busy" @click="runScheduleItem(item.id)">立即执行</button>
            <button class="icon-button small" aria-label="删除" @click="removeScheduleItem(item.id)">
              <X :size="16" />
            </button>
          </span>
        </div>
      </div>
    </section>
  </div>

  <FilePickerDialog
    v-if="picker"
    :mode="picker.mode"
    :multiple="false"
    title="选择定时任务来源"
    :initial-path="settings.transferRoot"
    :root-path="settings.transferRoot"
    @close="picker = null"
    @confirm="handlePickerConfirm"
  />
</template>
