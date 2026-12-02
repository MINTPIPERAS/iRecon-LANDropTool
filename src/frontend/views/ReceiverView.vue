<script setup lang="ts">
import { ref } from 'vue'
import { open } from '@tauri-apps/plugin-dialog'
import { CheckCircle2, KeyRound, ShieldAlert, Trash2 } from '@lucide/vue'
import {
  activeDeviceId,
  busy,
  checkHostKey,
  confirmHostKey,
  deleteDevice,
  fileName,
  form,
  hostKey,
  isLocked,
  passwordSaved,
  saveConnection,
} from '../store/transfer'

const connectionHint = ref<string | null>(null)
const connectionHintError = ref(false)

const isDesktop = '__TAURI_INTERNALS__' in window

async function choosePrivateKey() {
  if (!isDesktop) return
  const path = await open({ multiple: false, directory: false })
  if (typeof path === 'string') form.privateKeyPath = path
}

async function saveActiveConnection() {
  busy.value = true
  const error = await saveConnection()
  busy.value = false
  connectionHintError.value = Boolean(error)
  connectionHint.value = error ?? '已保存'
}

function removeActiveDevice() {
  if (!activeDeviceId.value) return
  const confirmed = window.confirm('删除这台电脑？已保存的密码不会被删除。')
  if (!confirmed) return
  void deleteDevice(activeDeviceId.value)
}
</script>

<template>
  <div class="page-stack">
    <section class="send-panel">
      <div class="panel-heading">
        <h2 class="block-title">{{ form.host ? '接收电脑' : '添加接收电脑' }}</h2>
        <button
          v-if="activeDeviceId"
          class="inline-action danger"
          :disabled="isLocked"
          @click="removeActiveDevice"
        >
          <Trash2 :size="16" />删除
        </button>
      </div>

      <div class="form-grid">
        <label class="field wide"><span>电脑名称</span>
          <input v-model="form.deviceName" :disabled="isLocked" placeholder="例如：家里的台式机" />
        </label>
        <label class="field"><span>IP 地址</span>
          <input v-model="form.host" :disabled="isLocked" placeholder="192.168.1.23" />
        </label>
        <label class="field narrow"><span>端口</span>
          <input v-model.number="form.port" :disabled="isLocked" type="number" min="1" max="65535" />
        </label>
        <label class="field"><span>用户名</span>
          <input v-model="form.username" :disabled="isLocked" placeholder="例如：lin" />
        </label>
        <label class="field wide"><span>保存到哪个文件夹</span>
          <input v-model="form.remoteDir" :disabled="isLocked" placeholder="例如：D:/iRecon" />
        </label>
      </div>

      <div class="auth-row">
        <div class="auth-toggle">
          <button :class="{ active: form.authMethod === 'password' }" :disabled="isLocked" @click="form.authMethod = 'password'">密码</button>
          <button :class="{ active: form.authMethod === 'key' }" :disabled="isLocked" @click="form.authMethod = 'key'">密钥文件</button>
        </div>
      </div>

      <div v-if="form.authMethod === 'key'" class="auth-detail">
        <button class="file-picker compact" :disabled="isLocked" @click="choosePrivateKey">
          <span class="file-picker-icon"><KeyRound :size="18" /></span>
          <span class="file-picker-copy">
            <strong>{{ form.privateKeyPath ? fileName(form.privateKeyPath) : '选择密钥文件' }}</strong>
          </span>
        </button>
      </div>
      <div v-else class="auth-detail">
        <input v-model="form.password" class="password-input" :disabled="isLocked" type="password"
          :placeholder="passwordSaved ? '已保存密码，留空即可' : '登录密码'" autocomplete="off" />
        <label class="remember">
          <input v-model="form.rememberPassword" :disabled="isLocked" type="checkbox" />
          <span>{{ passwordSaved ? '已保存到 Windows 凭据管理器' : '记住密码' }}</span>
        </label>
      </div>

      <div class="hostkey-row">
        <button class="inline-action" :disabled="busy || isLocked" @click="checkHostKey">
          <ShieldAlert :size="16" />验证对方电脑身份
        </button>
        <template v-if="hostKey">
          <code>{{ hostKey.key_type }} {{ hostKey.fingerprint }}</code>
          <span v-if="hostKey.trusted" class="trusted-tag"><CheckCircle2 :size="15" />已验证</span>
          <button v-else class="inline-action trust" :disabled="busy" @click="confirmHostKey">
            确认验证
          </button>
        </template>
      </div>

      <div class="panel-foot">
        <span v-if="connectionHint" class="log-hint" :class="{ error: connectionHintError }">{{ connectionHint }}</span>
        <button class="primary-button" :disabled="busy || isLocked" @click="saveActiveConnection">
          保存
        </button>
      </div>
    </section>
  </div>
</template>
