export type ThemePreference = 'light' | 'dark' | 'system'

const THEME_STORAGE_KEY = 'kg_theme'

export function getThemePreference(): ThemePreference {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved
  } catch {
    // ignore
  }
  return 'system'
}

export function resolveTheme(pref: ThemePreference): 'light' | 'dark' {
  if (pref === 'light' || pref === 'dark') return pref
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyThemePreference(pref: ThemePreference): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, pref)
  } catch {
    // ignore
  }
  document.documentElement.dataset.theme = resolveTheme(pref)
}

export function initTheme(): void {
  const pref = getThemePreference()
  document.documentElement.dataset.theme = resolveTheme(pref)

  const media = window.matchMedia('(prefers-color-scheme: dark)')
  const handleChange = () => {
    if (getThemePreference() === 'system') {
      document.documentElement.dataset.theme = media.matches ? 'dark' : 'light'
    }
  }
  media.addEventListener('change', handleChange)
}
