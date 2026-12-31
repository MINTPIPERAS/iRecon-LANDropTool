<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  AlertCircle,
  ArrowDownToLine,
  CalendarClock,
  CircleHelp,
  FileText,
  Laptop,
  Plus,
  Settings2,
} from '@lucide/vue'
import brandLogo from './assets/xmu-logo.svg'
import HelpView from './views/HelpView.vue'
import LogsView from './views/LogsView.vue'
import ReceiverView from './views/ReceiverView.vue'
import ScheduleView from './views/ScheduleView.vue'
import SettingsView from './views/SettingsView.vue'
import TransferView from './views/TransferView.vue'
import { initHotkey, teardownHotkey } from './hotkey'
import {
  activeDeviceId,
  addDevice,
  connectService,
  devices,
  refreshAutostart,
  resetScheduleDraft,
  serviceMessage,
  serviceState,
  switchDevice,
  syncLiveState,
  tasks,
} from './store/transfer'
import { applyTheme, currentTheme } from './theme'
import { IS_LAB } from './edition'
import packageInfo from '../../package.json'

type View = 'transfer' | 'schedule' | 'logs' | 'settings' | 'help' | 'receiver'

const VIEW_TITLES: Record<View, string> = {
  transfer: '传输任务',
  schedule: '定时传输',
  logs: '日志设置',
  settings: '系统设置',
  help: '使用帮助',
  receiver: '接收电脑',
}

const view = ref<View>('transfer')
let liveTimer: number | null = null

const isDesktop = '__TAURI_INTERNALS__' in window

const pageTitle = computed(() => VIEW_TITLES[view.value])

const serviceLabel = computed(() => {
  if (!isDesktop) return '预览模式'
  if (serviceState.value === 'ready') return '已就绪'
  if (serviceState.value === 'connecting') return '启动中'
  return '启动失败'
})

function retryService() {
  void connectService()
}

function goto(next: View) {
  view.value = next
  window.scrollTo({ top: 0 })
}

async function addReceiver() {
  await addDevice()
  goto('receiver')
}

function selectDevice(id: string) {
  void switchDevice(id)
}

function editReceiver(id: string) {
  if (id !== activeDeviceId.value) void switchDevice(id)
  goto('receiver')
}

onMounted(async () => {
  applyTheme(currentTheme.value)
  await connectService()
  resetScheduleDraft()
  void refreshAutostart()
  // Scheduled runs are created inside the service; polling keeps the UI fresh.
  void syncLiveState()
  liveTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible') void syncLiveState()
  }, 3000)
  void initHotkey()
  // Nothing to send to yet: start on the receiver page.
  if (!devices.value.length) goto('receiver')
})

onUnmounted(() => {
  if (liveTimer !== null) {
    window.clearInterval(liveTimer)
    liveTimer = null
  }
  teardownHotkey()
})
</script>

<template>
  <div class="app-frame">
    <aside class="sidebar">
      <div class="brand-row">
        <div class="brand-mark"><img :src="brandLogo" alt="厦门大学 · iRecon" /></div>
        <span class="brand-name">iRecon</span>
      </div>

      <nav class="side-nav">
        <button class="nav-item" :class="{ selected: view === 'transfer' }" @click="goto('transfer')">
          <ArrowDownToLine :size="19" /><span>传输任务</span>
          <span class="nav-count">{{ tasks.length }}</span>
        </button>
        <button class="nav-item" :class="{ selected: view === 'schedule' }" @click="goto('schedule')">
          <CalendarClock :size="19" /><span>定时传输</span>
        </button>
        <button class="nav-item" :class="{ selected: view === 'logs' }" @click="goto('logs')">
          <FileText :size="19" /><span>日志设置</span>
        </button>
        <button class="nav-item" :class="{ selected: view === 'settings' }" @click="goto('settings')">
          <Settings2 :size="19" /><span>系统设置</span>
        </button>
        <button class="nav-item" :class="{ selected: view === 'help' }" @click="goto('help')">
          <CircleHelp :size="19" /><span>使用帮助</span>
        </button>
      </nav>

      <div class="side-section-heading">
        <span class="side-section-label">接收电脑</span>
        <button class="icon-button small" aria-label="添加接收电脑" @click="addReceiver">
          <Plus :size="18" />
        </button>
      </div>
      <div class="connection-list">
        <div
          v-for="device in devices"
          :key="device.id"
          class="connection-item"
          :class="{ active: device.id === activeDeviceId }"
        >
          <button class="connection-pick" @click="selectDevice(device.id)">
            <span class="connection-icon"><Laptop :size="18" /></span>
            <span class="connection-copy">
              <span class="connection-name">{{ device.name || device.host || '未命名接收电脑' }}</span>
              <span class="connection-host">{{ device.host || '未填写 IP 地址' }}</span>
            </span>
          </button>
          <button class="icon-button small connection-edit" aria-label="修改接收电脑" @click="editReceiver(device.id)">
            <Settings2 :size="16" />
          </button>
        </div>
        <button v-if="!devices.length" class="connection-empty" @click="addReceiver">添加接收电脑</button>
      </div>

      <div class="side-version">v{{ packageInfo.version }}{{ IS_LAB ? ' · 实验室特供版' : '' }}</div>
    </aside>

    <main class="main-area">
      <header class="topbar">
        <h1 class="page-title">{{ pageTitle }}</h1>
        <div class="local-status" :title="serviceMessage">
          <span class="pulse-dot" :class="{ online: serviceState === 'ready' }"></span>
          <span>{{ serviceLabel }}</span>
          <button
            v-if="isDesktop && serviceState === 'error'"
            class="inline-action"
            @click="retryService"
          >重试</button>
        </div>
      </header>

      <div class="content-wrap">
        <div v-if="isDesktop && serviceState === 'error'" class="error-banner service-banner">
          <AlertCircle :size="17" />
          <span>{{ serviceMessage }}</span>
          <button class="inline-action retry-service" @click="retryService">重试连接</button>
        </div>
        <TransferView v-if="view === 'transfer'" @open-receiver="goto('receiver')" />
        <ReceiverView v-else-if="view === 'receiver'" />
        <ScheduleView v-else-if="view === 'schedule'" />
        <LogsView v-else-if="view === 'logs'" />
        <SettingsView v-else-if="view === 'settings'" />
        <HelpView v-else />
      </div>
    </main>
  </div>
</template>
