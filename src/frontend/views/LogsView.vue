<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { open } from '@tauri-apps/plugin-dialog'
import {
  applyLogSettings,
  busy,
  formatBytes,
  logsInfo,
  openLogDirectory,
  refreshLogs,
  settings,
} from '../store/transfer'

const logHint = ref<string | null>(null)
const isDesktop = '__TAURI_INTERNALS__' in window

onMounted(() => {
  void refreshLogs()
})

async function chooseLogDir() {
  if (!isDesktop) return
  const selected = await open({ directory: true })
  if (typeof selected === 'string') settings.logDir = selected
}

function resetLogDir() {
  settings.logDir = ''
}

async function saveLogSettings() {
  busy.value = true
  const error = await applyLogSettings()
  busy.value = false
  if (error) {
    logHint.value = error
    return
  }
  logHint.value = logsInfo.value ? `已保存，当前目录：${logsInfo.value.dir}` : '已保存'
}

async function openLogFolder() {
  const opened = await openLogDirectory()
  if (!opened) logHint.value = '无法打开日志目录'
}
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">日志</h2>
        <button class="inline-action" @click="openLogFolder">打开目录</button>
      </div>

      <div class="form-grid log-form">
        <label class="field wide"><span>日志目录</span>
          <div class="log-dir-row">
            <input v-model="settings.logDir" :placeholder="logsInfo?.default_dir || '默认目录'" />
            <button class="inline-action" @click="chooseLogDir">浏览</button>
            <button class="inline-action" @click="resetLogDir">用默认</button>
          </div>
        </label>
        <label class="field narrow"><span>保留天数</span>
          <select v-model.number="settings.logRetentionDays" class="log-select">
            <option v-for="days in [7, 14, 30, 90, 0]" :key="days" :value="days">{{ days ? `${days} 天` : '永久' }}</option>
          </select>
        </label>
      </div>

      <div class="log-meta">
        <span v-if="logsInfo">{{ formatBytes(logsInfo.total_size) }} · {{ logsInfo.files.length }} 个文件</span>
        <span v-else>尚未读取日志目录</span>
        <button class="primary-button" :disabled="busy" @click="saveLogSettings">保存</button>
      </div>
      <p v-if="logHint" class="log-hint">{{ logHint }}</p>
    </section>
  </div>
</template>
