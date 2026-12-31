<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Moon, Sun } from '@lucide/vue'
import { open } from '@tauri-apps/plugin-dialog'
import { applyHotkey, hotkeyStatus, hotkeySupported, toggleHotkey } from '../hotkey'
import { currentTheme, toggleTheme } from '../theme'
import {
  HOTKEY_MODIFIERS,
  autostartEnabled,
  hotkey,
  hotkeyLabel,
  persistConfig,
  refreshAutostart,
  setAutostart,
  settings,
  updateSystemSettings,
} from '../store/transfer'

const isDesktop = '__TAURI_INTERNALS__' in window
const systemHint = ref<string | null>(null)
const hotkeyHint = ref<string | null>(null)
const companionHint = ref<string | null>(null)
const transferRootHint = ref<string | null>(null)
const draftModifiers = ref<string[]>([...hotkey.value.modifiers])
const draftKey = ref(hotkey.value.key)

onMounted(() => {
  void refreshAutostart()
})

async function saveSystemSettings() {
  const error = await updateSystemSettings()
  systemHint.value = error ?? '已保存'
}

async function chooseCompanionRoot(field: 'companionARoot' | 'companionBRoot') {
  if (!isDesktop) return
  const selected = await open({ directory: true })
  if (typeof selected === 'string') settings[field] = selected
}

async function saveCompanionSettings() {
  const error = await persistConfig()
  companionHint.value = error ?? '已保存'
}

async function chooseTransferRoot() {
  if (!isDesktop) return
  const selected = await open({ directory: true })
  if (typeof selected === 'string') settings.transferRoot = selected
}

async function saveTransferRoot() {
  transferRootHint.value = null
  const error = await persistConfig()
  transferRootHint.value = error ?? '已保存'
}

async function toggleAutostart(event: Event) {
  const enabled = (event.target as HTMLInputElement).checked
  const error = await setAutostart(enabled)
  if (error) {
    autostartEnabled.value = !enabled
    systemHint.value = error
    return
  }
  systemHint.value = enabled ? '已开启开机自启' : '已关闭开机自启'
}

function toggleModifier(modifier: string) {
  const index = draftModifiers.value.indexOf(modifier)
  if (index >= 0) draftModifiers.value.splice(index, 1)
  else draftModifiers.value.push(modifier)
}

async function submitHotkey() {
  hotkeyHint.value = null
  const error = await applyHotkey(draftModifiers.value, draftKey.value)
  if (error) {
    hotkeyHint.value = error
    return
  }
  draftModifiers.value = [...hotkey.value.modifiers]
  draftKey.value = hotkey.value.key
  hotkeyHint.value = '已保存'
}
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">外观</h2>
      </div>
      <div class="auth-toggle">
        <button :class="{ active: currentTheme === 'dark' }" @click="currentTheme === 'light' && toggleTheme()">
          <Moon :size="16" />深色
        </button>
        <button :class="{ active: currentTheme === 'light' }" @click="currentTheme === 'dark' && toggleTheme()">
          <Sun :size="16" />浅色
        </button>
      </div>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">启动与窗口</h2>
      </div>
      <div class="system-options">
        <label class="remember">
          <input v-model="settings.closeToTray" type="checkbox" @change="saveSystemSettings" />
          <span>关闭窗口时最小化到托盘</span>
        </label>
        <label class="remember">
          <input :checked="autostartEnabled" type="checkbox" @change="toggleAutostart" />
          <span>开机自动启动</span>
        </label>
      </div>
      <p v-if="systemHint" class="log-hint">{{ systemHint }}</p>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">传输目录</h2>
      </div>
      <div class="form-grid log-form">
        <label class="field wide"><span>传输根目录</span>
          <div class="log-dir-row">
            <input v-model="settings.transferRoot" placeholder="E:\userdata" />
            <button class="inline-action" :disabled="!isDesktop" @click="chooseTransferRoot">浏览</button>
            <button class="inline-action" @click="settings.transferRoot = 'E:\\userdata'">默认</button>
          </div>
        </label>
      </div>
      <div class="log-meta">
        <span>发送主界面、定时任务和 U 盘导出的来源必须在此目录内；从 U 盘导入不受此限制。</span>
        <button class="primary-button" @click="saveTransferRoot">保存目录</button>
      </div>
      <p v-if="transferRootHint" class="log-hint">{{ transferRootHint }}</p>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">伴随传输目录</h2>
      </div>
      <div class="form-grid log-form">
        <label class="field wide"><span>A 位置目录（发送源）</span>
          <div class="log-dir-row">
            <input v-model="settings.companionARoot" :placeholder="'E:\\userdata\\temp'" />
            <button class="inline-action" :disabled="!isDesktop" @click="chooseCompanionRoot('companionARoot')">浏览</button>
            <button class="inline-action" @click="settings.companionARoot = ''">清除</button>
          </div>
        </label>
        <label class="field wide"><span>B 位置目录（DICOM 信息源）</span>
          <div class="log-dir-row">
            <input v-model="settings.companionBRoot" :placeholder="'E:\\Imagedata'" />
            <button class="inline-action" :disabled="!isDesktop" @click="chooseCompanionRoot('companionBRoot')">浏览</button>
            <button class="inline-action" @click="settings.companionBRoot = ''">清除</button>
          </div>
        </label>
      </div>
      <div class="log-meta">
        <span>B 位置没有同名文件/文件夹、没有 dcm 或提取不到信息时会静默跳过；仅 SFTP 手动发送生效。</span>
        <button class="primary-button" @click="saveCompanionSettings">保存目录</button>
      </div>
      <p v-if="companionHint" class="log-hint">{{ companionHint }}</p>
    </section>

    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">全局快捷键</h2>
        <button v-if="hotkeySupported" class="inline-action" @click="toggleHotkey">
          {{ hotkeyStatus === '快捷键已关闭' ? '开启' : '关闭' }}
        </button>
      </div>

      <div class="hotkey-row">
        <span class="hotkey-status">{{ hotkeyStatus }}</span>
        <div class="hotkey-mods">
          <button
            v-for="modifier in HOTKEY_MODIFIERS"
            :key="modifier"
            class="hotkey-mod"
            :class="{ active: draftModifiers.includes(modifier) }"
            @click="toggleModifier(modifier)"
          >{{ modifier === 'super' ? 'Win' : modifier === 'ctrl' ? 'Ctrl' : modifier === 'alt' ? 'Alt' : 'Shift' }}</button>
        </div>
        <input
          v-model="draftKey"
          class="hotkey-key-input"
          maxlength="24"
          placeholder="space / f9 / k"
          @keydown.stop
        />
        <button class="primary-button" :disabled="!hotkeySupported" @click="submitHotkey">应用</button>
      </div>
      <p class="hotkey-preview"><code>{{ hotkeyLabel({ modifiers: draftModifiers, key: draftKey }) }}</code></p>
      <p v-if="hotkeyHint" class="log-hint">{{ hotkeyHint }}</p>
    </section>
  </div>
</template>
