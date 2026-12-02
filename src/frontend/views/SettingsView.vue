<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Moon, Sun } from '@lucide/vue'
import { applyHotkey, hotkeyStatus, hotkeySupported, toggleHotkey } from '../hotkey'
import { currentTheme, toggleTheme } from '../theme'
import {
  HOTKEY_MODIFIERS,
  autostartEnabled,
  hotkey,
  hotkeyLabel,
  refreshAutostart,
  setAutostart,
  settings,
  updateSystemSettings,
} from '../store/transfer'

const systemHint = ref<string | null>(null)
const hotkeyHint = ref<string | null>(null)
const draftModifiers = ref<string[]>([...hotkey.value.modifiers])
const draftKey = ref(hotkey.value.key)

onMounted(() => {
  void refreshAutostart()
})

async function saveSystemSettings() {
  const error = await updateSystemSettings()
  systemHint.value = error ?? '已保存'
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
