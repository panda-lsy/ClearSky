export type UiTheme = 'auto' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

let currentSetting: UiTheme = 'auto';

export function resolveTheme(
  setting: string | undefined | null,
): ResolvedTheme {
  if (setting === 'dark') return 'dark';
  if (setting === 'light') return 'light';
  if (
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-color-scheme: dark)').matches
  ) {
    return 'dark';
  }
  return 'light';
}

export function applyTheme(setting: string | undefined | null): ResolvedTheme {
  currentSetting = setting === 'dark' || setting === 'light' ? setting : 'auto';
  const resolved = resolveTheme(currentSetting);
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
  }
  return resolved;
}

if (typeof window !== 'undefined' && window.matchMedia) {
  window
    .matchMedia('(prefers-color-scheme: dark)')
    .addEventListener('change', () => {
      if (currentSetting === 'auto') applyTheme('auto');
    });
}
