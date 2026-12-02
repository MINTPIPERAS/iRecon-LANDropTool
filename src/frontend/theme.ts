import { ref } from 'vue'
import { getCurrentWindow } from '@tauri-apps/api/window'

export type Theme = 'dark' | 'light'

const THEME_STORAGE_KEY = 'irecon-theme'
const isDesktop = '__TAURI_INTERNALS__' in window

export const currentTheme = ref<Theme>(
  document.documentElement.dataset.theme === 'light' ? 'light' : 'dark',
)

/** Apply the theme to the document, storage and the native titlebar. */
export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Storage may be unavailable; the choice still applies to this session.
  }
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute('content', theme === 'dark' ? '#0C141F' : '#F2F5F9')
  if (!isDesktop) return
  void getCurrentWindow().setTheme(theme).catch(() => {
    // Older shells may not allow changing the native titlebar theme.
  })
}

export function toggleTheme() {
  currentTheme.value = currentTheme.value === 'dark' ? 'light' : 'dark'
  applyTheme(currentTheme.value)
}
