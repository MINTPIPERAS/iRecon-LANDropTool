import { ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { isRegistered, register, unregister } from '@tauri-apps/plugin-global-shortcut'
import {
  buildHotkey,
  hotkey,
  hotkeyAccelerator,
  hotkeyLabel,
  lastError,
  saveHotkey,
} from './store/transfer'

/** Shown next to the shortcut in the settings page. */
export const hotkeyStatus = ref('快捷键未注册')

export const hotkeySupported = '__TAURI_INTERNALS__' in window

let registeredAccelerator: string | null = null

function bind(accelerator: string) {
  return register(accelerator, () => void invoke('show_main_window'))
}

/** Register the shortcut from config; returns false when another app holds it. */
export async function registerHotkey(): Promise<boolean> {
  const accelerator = hotkeyAccelerator()
  try {
    await bind(accelerator)
  } catch {
    registeredAccelerator = null
    hotkeyStatus.value = '快捷键被占用'
    return false
  }
  registeredAccelerator = accelerator
  hotkeyStatus.value = hotkeyLabel()
  return true
}

/** Called once by the shell so the shortcut works from any page. */
export async function initHotkey() {
  if (!hotkeySupported) {
    hotkeyStatus.value = '仅桌面版支持快捷键'
    return
  }
  try {
    if (await isRegistered(hotkeyAccelerator())) {
      hotkeyStatus.value = hotkeyLabel()
      return
    }
    await registerHotkey()
  } catch {
    hotkeyStatus.value = '快捷键被占用，可在系统设置中重新设置'
  }
}

/** Turn the global shortcut on or off without changing the stored combination. */
export async function toggleHotkey() {
  if (!hotkeySupported) {
    hotkeyStatus.value = '仅桌面版支持快捷键'
    return
  }
  try {
    if (registeredAccelerator && (await isRegistered(registeredAccelerator))) {
      await unregister(registeredAccelerator)
      registeredAccelerator = null
      hotkeyStatus.value = '快捷键已关闭'
      return
    }
    await registerHotkey()
  } catch {
    hotkeyStatus.value = '快捷键被占用'
  }
}

/** Apply an edited combination, keeping the old one if the new one is taken. */
export async function applyHotkey(modifiers: readonly string[], key: string): Promise<string | null> {
  const next = buildHotkey(modifiers, key)
  if (!next) return '快捷键需要至少一个修饰键，且按键不能包含空格或加号'

  const previous = { modifiers: [...hotkey.value.modifiers], key: hotkey.value.key }
  const previousStatus = hotkeyStatus.value
  const previousAccelerator = registeredAccelerator

  if (hotkeySupported && previousAccelerator) {
    try {
      await unregister(previousAccelerator)
    } catch {
      // The old accelerator may already be gone; keep going.
    }
    registeredAccelerator = null
  }

  hotkey.value = next
  if (hotkeySupported && !(await registerHotkey())) {
    hotkey.value = previous
    if (previousAccelerator) {
      try {
        await bind(previousAccelerator)
        registeredAccelerator = previousAccelerator
        hotkeyStatus.value = previousStatus
      } catch {
        registeredAccelerator = null
        hotkeyStatus.value = '快捷键未注册'
      }
    }
    return `${hotkeyLabel(next)} 已被其他程序占用，已保留原快捷键`
  }

  const saveError = await saveHotkey(next)
  if (saveError) return saveError
  lastError.value = null
  return null
}

export function teardownHotkey() {
  if (registeredAccelerator) void unregister(registeredAccelerator)
  registeredAccelerator = null
}
