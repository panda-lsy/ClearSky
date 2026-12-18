export type UiLanguage = 'auto' | 'zh-CN' | 'en-US';
export type Locale = 'zh-CN' | 'en-US';

export function resolveLocale(setting: string | undefined | null, systemLocale?: string): Locale {
  if (setting === 'zh-CN') return 'zh-CN';
  if (setting === 'en-US') return 'en-US';
  const sys = (systemLocale ?? (typeof navigator !== 'undefined' ? navigator.language : 'en-US')).toLowerCase();
  return sys.startsWith('zh') ? 'zh-CN' : 'en-US';
}

const en = {
  // Tray & window titles
  'app.name': 'OpenSky',
  'tray.open': 'Open OpenSky',
  'tray.settings': 'Settings',
  'tray.autostart': 'Start with Windows',
  'tray.quit': 'Quit OpenSky',
  'settings.windowTitle': 'OpenSky settings',
  'beacon.windowTitle': 'OpenSky beacon',

  // Bar
  'bar.hint.listening': 'Say “Sky” and what you want',
  'bar.hint.muted': 'The microphone is off',
  'bar.mic.on': 'Turn the microphone on',
  'bar.mic.off': 'Turn the microphone off',
  'bar.settings': 'Settings',
  'bar.confirm.hint': 'Say “yes” or “no”',
  'bar.confirm.deny': 'Deny',
  'bar.confirm.allow': 'Allow',
  'bar.answer.newChat': 'Start a new chat',
  'bar.pill.aria': 'OpenSky is working',
  'bar.pill.looking': 'Looking at the screen',
  'bar.pill.stop': 'Stop',
  'bar.pill.stopTitle': 'Stop (Esc twice)',

  // Beacon
  'beacon.aria': 'OpenSky: open the bar',
  'beacon.working': 'OpenSky is working',
  'beacon.listening': 'OpenSky is listening',
  'beacon.muted': 'OpenSky: the microphone is off',

  // Settings header & providers
  'settings.title': 'Settings',
  'settings.subtitle': 'Pick the model that drives OpenSky. Keys stay in your Windows credential store.',
  'settings.group.plan': 'A plan you already have',
  'settings.group.api': 'API key',
  'settings.group.local': 'On this PC',
  'settings.lead.plan': 'Uses the subscription you already pay for through its official command-line tool. No API key and no extra bill. Slower per step than an API key.',
  'settings.lead.api': 'Pay per use with an API key from the provider. The fastest option.',
  'settings.lead.local': 'Runs on this PC with no account. Needs a vision model and a decent GPU.',
  'settings.mark.installed': 'installed',
  'settings.mark.notInstalled': 'not installed',
  'settings.mark.keySaved': 'key saved',
  'settings.badge.installed': 'Installed',
  'settings.badge.notInstalled': 'Not installed',
  'settings.installLink': 'How to install',
  'settings.signInLabel': 'Sign in once in a terminal',
  'settings.copy': 'Copy',
  'settings.apiKey': 'API key',
  'settings.apiKey.placeholderSaved': 'Saved in your credential store. Paste a new key to replace it.',
  'settings.apiKey.placeholderNew': 'Paste your key',
  'settings.apiKey.getAt': 'Get a key at ',
  'settings.model': 'Model',
  'settings.model.defaultPlaceholder': 'Default model',
  'settings.model.fetch': 'Fetch models',
  'settings.customEndpoint': 'Custom endpoint',
  'settings.baseUrl': 'Base URL',

  // Interface language
  'settings.section.language': 'Language',
  'settings.uiLanguage': 'Interface language',
  'settings.uiLanguage.auto': 'Follow system',
  'settings.uiLanguage.zhCN': '简体中文',
  'settings.uiLanguage.enUS': 'English',

  // Speech recognition (ASR)
  'settings.section.asr': 'Speech recognition',
  'settings.asr.model': 'Speech model',
  'settings.asr.source': 'Download source',
  'settings.asr.source.modelscope': 'ModelScope (recommended in China)',
  'settings.asr.source.hf_mirror': 'HF-Mirror',
  'settings.asr.source.huggingface': 'HuggingFace',
  'settings.asr.language': 'Recognition language',
  'settings.asr.lang.auto': 'Auto detect',
  'settings.asr.lang.zh': 'Chinese',
  'settings.asr.lang.en': 'English',
  'settings.asr.lang.yue': 'Cantonese',
  'settings.asr.lang.ja': 'Japanese',
  'settings.asr.lang.ko': 'Korean',
  'settings.asr.customRepo': 'Custom repo or local folder',
  'settings.asr.customRepoPlaceholder': 'e.g. csukuangfj/sherpa-onnx-... or C:\\models\\sensevoice',
  'settings.asr.autoDownload': 'Automatically download missing speech model on startup',
  'settings.asr.status.installed': 'Downloaded',
  'settings.asr.status.notInstalled': 'Not downloaded',
  'settings.asr.status.cloud': 'Cloud API (no local download)',
  'settings.asr.status.noRuntime': 'Runtime missing — install opensky[voice]',
  'settings.asr.recommended': 'Recommended',
  'settings.asr.download': 'Download model',
  'settings.asr.cancel': 'Cancel',
  'settings.asr.delete': 'Delete model',
  'settings.asr.downloading': 'Downloading…',
  'settings.asr.downloadDone': 'Speech model downloaded and ready.',
  'settings.asr.downloadCancelled': 'Download cancelled.',
  'settings.asr.downloadFailed': 'Download failed: ',
  'settings.asr.deleted': 'Speech model deleted.',

  // Behaviour
  'settings.section.behaviour': 'While it works',
  'settings.cursorSpeed': 'Cursor speed',
  'settings.speed.instant': 'instant',
  'settings.speed.quick': 'quick',
  'settings.speed.medium': 'easy to follow',
  'settings.speed.slow': 'slow',
  'settings.confirmAll': 'Ask before every click and keystroke',
  'settings.grabSelection': 'Send selected text along with the task',
  'settings.wakeWord': 'Only start a task when I say “Sky” first',
  'settings.microphone': 'Microphone',
  'settings.microphone.help': 'Empty means your system default. If the chosen microphone is unplugged, OpenSky falls back to the default.',
  'settings.microphone.default': 'System default',
  'settings.microphone.disconnected': ' (not connected)',
  'settings.hotkey': 'Shortcut that opens the bar',
  'settings.hotkey.help': 'Click the box, then press the keys you want. Press it again, or Esc twice, to stop a task. Use your mouse or keyboard and OpenSky pauses until you are done.',

  // Voice output
  'settings.section.voice': 'Voice',
  'settings.speakCaptions': 'Say captions out loud',
  'settings.speakMissing': 'Install the voice first: pip install "opensky[speak]", then restart OpenSky.',
  'settings.voicesLegend': 'Click a name to hear it',

  // Instructions & memory
  'settings.section.instructions': 'Your instructions',
  'settings.instructionsLabel': 'Rules OpenSky follows on every task',
  'settings.instructionsPlaceholder': 'For example: answer in Chinese. Use Chrome for anything on the web.',
  'settings.memoryHelp': 'OpenSky remembers the conversation until you start a new one.',
  'settings.forget': 'Forget the conversation',

  // Footer & status messages
  'settings.close': 'Close',
  'settings.save': 'Save',
  'settings.msg.pickProvider': 'Pick a provider and save to get started.',
  'settings.msg.hotkeyInvalid': 'Hold Ctrl, Alt, Shift or Win and press a letter, number, F-key or Space.',
  'settings.msg.hotkeyNew': 'New shortcut. Save to use it.',
  'settings.msg.fetchingModels': 'Asking the provider for its models…',
  'settings.msg.modelsCount': '{n} models. Start typing to pick one.',
  'settings.msg.modelsEmpty': 'The provider listed no models.',
  'settings.msg.modelsError': 'Could not list models: ',
  'settings.msg.saving': 'Saving…',
  'settings.msg.savedReady': 'Saved. Press the hotkey and tell OpenSky what to do.',
  'settings.msg.savedPlan': 'Saved. Install the tool and sign in, then it is ready.',
  'settings.msg.savedNeedKey': 'Saved, but this provider still needs a key.',
  'settings.msg.forgotten': 'Forgotten. The next task starts a new conversation.',
  'settings.msg.copied': 'Copied. Paste it in a terminal.',
  'settings.msg.engineDown': 'The engine is not answering: ',
} as const;

export type MessageKey = keyof typeof en;

const zh: Record<MessageKey, string> = {
  // Tray & window titles
  'app.name': 'OpenSky',
  'tray.open': '打开 OpenSky',
  'tray.settings': '设置',
  'tray.autostart': '开机自动启动',
  'tray.quit': '退出 OpenSky',
  'settings.windowTitle': 'OpenSky 设置',
  'beacon.windowTitle': 'OpenSky 状态点',

  // Bar
  'bar.hint.listening': '说“Sky”或“小天”，再说出你的需求',
  'bar.hint.muted': '麦克风已关闭',
  'bar.mic.on': '开启麦克风',
  'bar.mic.off': '关闭麦克风',
  'bar.settings': '设置',
  'bar.confirm.hint': '可以说“是 / 允许”或“不要 / 取消”',
  'bar.confirm.deny': '拒绝',
  'bar.confirm.allow': '允许',
  'bar.answer.newChat': '开始新对话',
  'bar.pill.aria': 'OpenSky 正在执行',
  'bar.pill.looking': '正在查看屏幕',
  'bar.pill.stop': '停止',
  'bar.pill.stopTitle': '停止（连按两次 Esc）',

  // Beacon
  'beacon.aria': 'OpenSky：打开浮条',
  'beacon.working': 'OpenSky 正在执行任务',
  'beacon.listening': 'OpenSky 正在聆听',
  'beacon.muted': 'OpenSky：麦克风已关闭',

  // Settings header & providers
  'settings.title': '设置',
  'settings.subtitle': '选择驱动 OpenSky 的模型。API 密钥保存在系统凭据管理器中。',
  'settings.group.plan': '已有订阅方案',
  'settings.group.api': 'API 密钥',
  'settings.group.local': '本地模型',
  'settings.lead.plan': '通过官方命令行工具使用已有订阅，无需 API 密钥和额外费用，但单步速度略慢。',
  'settings.lead.api': '使用服务商 API 密钥按量计费，响应速度最快。',
  'settings.lead.local': '在本机离线运行，无需账号，需要视觉模型与较好的显卡。',
  'settings.mark.installed': '已安装',
  'settings.mark.notInstalled': '未安装',
  'settings.mark.keySaved': '已存密钥',
  'settings.badge.installed': '已安装',
  'settings.badge.notInstalled': '未安装',
  'settings.installLink': '安装指南',
  'settings.signInLabel': '在终端中登录一次',
  'settings.copy': '复制',
  'settings.apiKey': 'API 密钥',
  'settings.apiKey.placeholderSaved': '已保存到系统凭据库，粘贴新密钥即可替换。',
  'settings.apiKey.placeholderNew': '粘贴你的密钥',
  'settings.apiKey.getAt': '获取密钥：',
  'settings.model': '模型',
  'settings.model.defaultPlaceholder': '默认模型',
  'settings.model.fetch': '拉取模型列表',
  'settings.customEndpoint': '自定义接口地址',
  'settings.baseUrl': 'Base URL',

  // Interface language
  'settings.section.language': '界面语言',
  'settings.uiLanguage': '显示语言',
  'settings.uiLanguage.auto': '跟随系统',
  'settings.uiLanguage.zhCN': '简体中文',
  'settings.uiLanguage.enUS': 'English',

  // Speech recognition (ASR)
  'settings.section.asr': '语音识别（ASR）',
  'settings.asr.model': '语音识别模型',
  'settings.asr.source': '模型下载源',
  'settings.asr.source.modelscope': 'ModelScope 魔搭（国内推荐）',
  'settings.asr.source.hf_mirror': 'HF-Mirror 镜像站',
  'settings.asr.source.huggingface': 'HuggingFace 官方',
  'settings.asr.language': '识别语言',
  'settings.asr.lang.auto': '自动检测',
  'settings.asr.lang.zh': '中文',
  'settings.asr.lang.en': '英文',
  'settings.asr.lang.yue': '粤语',
  'settings.asr.lang.ja': '日语',
  'settings.asr.lang.ko': '韩语',
  'settings.asr.customRepo': '自定义仓库或本地目录',
  'settings.asr.customRepoPlaceholder': '例如 csukuangfj/sherpa-onnx-... 或 C:\\models\\sensevoice',
  'settings.asr.autoDownload': '启动时自动下载缺失的语音模型',
  'settings.asr.status.installed': '已下载',
  'settings.asr.status.notInstalled': '未下载',
  'settings.asr.status.cloud': '云端 API（无需本地下载）',
  'settings.asr.status.noRuntime': '缺少运行依赖，请安装 opensky[voice]',
  'settings.asr.recommended': '推荐',
  'settings.asr.download': '下载模型',
  'settings.asr.cancel': '取消下载',
  'settings.asr.delete': '删除模型',
  'settings.asr.downloading': '正在下载…',
  'settings.asr.downloadDone': '语音模型下载完成，已就绪。',
  'settings.asr.downloadCancelled': '已取消下载。',
  'settings.asr.downloadFailed': '下载失败：',
  'settings.asr.deleted': '已删除该语音模型。',

  // Behaviour
  'settings.section.behaviour': '运行行为',
  'settings.cursorSpeed': '鼠标移动速度',
  'settings.speed.instant': '瞬间',
  'settings.speed.quick': '较快',
  'settings.speed.medium': '适中',
  'settings.speed.slow': '较慢',
  'settings.confirmAll': '每次点击和输入前都先征求确认',
  'settings.grabSelection': '发送任务时附带当前选中的文本',
  'settings.wakeWord': '仅在说出“Sky”或“小天”唤醒词后才开始任务',
  'settings.microphone': '麦克风',
  'settings.microphone.help': '留空表示使用系统默认麦克风；若所选设备被拔出，将自动回退到默认设备。',
  'settings.microphone.default': '系统默认',
  'settings.microphone.disconnected': '（未连接）',
  'settings.hotkey': '呼出快捷键',
  'settings.hotkey.help': '点击输入框后按下组合键。再按一次或连按两次 Esc 可停止任务；移动鼠标或敲键盘时 OpenSky 会自动暂停。',

  // Voice output
  'settings.section.voice': '语音播报',
  'settings.speakCaptions': '朗读屏幕字幕',
  'settings.speakMissing': '请先安装语音播报依赖：pip install "opensky[speak]"，然后重启 OpenSky。',
  'settings.voicesLegend': '点击音色名称试听',

  // Instructions & memory
  'settings.section.instructions': '自定义指令',
  'settings.instructionsLabel': 'OpenSky 每次执行任务都会遵守的规则',
  'settings.instructionsPlaceholder': '例如：始终使用中文回答；网页操作优先使用 Chrome。',
  'settings.memoryHelp': 'OpenSky 会记住当前对话上下文，直到你手动重置。',
  'settings.forget': '清空对话记忆',

  // Footer & status messages
  'settings.close': '关闭',
  'settings.save': '保存',
  'settings.msg.pickProvider': '请选择模型服务商并保存以开始使用。',
  'settings.msg.hotkeyInvalid': '请按住 Ctrl、Alt、Shift 或 Win，再按字母、数字、功能键或空格。',
  'settings.msg.hotkeyNew': '已设置新快捷键，点击保存后生效。',
  'settings.msg.fetchingModels': '正在从服务商拉取模型列表…',
  'settings.msg.modelsCount': '已获取 {n} 个模型，输入关键字即可筛选。',
  'settings.msg.modelsEmpty': '该服务商未返回可用模型列表。',
  'settings.msg.modelsError': '无法获取模型列表：',
  'settings.msg.saving': '正在保存…',
  'settings.msg.savedReady': '已保存。按下快捷键或直接说话即可开始使用。',
  'settings.msg.savedPlan': '已保存。安装对应命令行工具并登录后即可使用。',
  'settings.msg.savedNeedKey': '已保存，但当前服务商仍需要配置 API 密钥。',
  'settings.msg.forgotten': '已清空对话记忆，下次任务将开启新对话。',
  'settings.msg.copied': '已复制，请粘贴到终端中运行。',
  'settings.msg.engineDown': '引擎未响应：',
};

const TABLES: Record<Locale, Record<MessageKey, string>> = {
  'en-US': en,
  'zh-CN': zh,
};

export function t(locale: Locale, key: MessageKey, params?: Record<string, string | number>): string {
  let text = TABLES[locale]?.[key] ?? en[key];
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      text = text.replace(`{${k}}`, String(v));
    }
  }
  return text;
}

export function applyI18n(locale: Locale, root: ParentNode = document): void {
  if (typeof document !== 'undefined') {
    document.documentElement.lang = locale;
  }
  for (const el of root.querySelectorAll<HTMLElement>('[data-i18n]')) {
    const key = el.dataset.i18n as MessageKey | undefined;
    if (key && key in en) el.textContent = t(locale, key);
  }
  for (const el of root.querySelectorAll<HTMLElement>('[data-i18n-placeholder]')) {
    const key = el.dataset.i18nPlaceholder as MessageKey | undefined;
    if (key && key in en && ('placeholder' in el)) {
      (el as HTMLInputElement | HTMLTextAreaElement).placeholder = t(locale, key);
    }
  }
  for (const el of root.querySelectorAll<HTMLElement>('[data-i18n-title]')) {
    const key = el.dataset.i18nTitle as MessageKey | undefined;
    if (key && key in en) el.title = t(locale, key);
  }
  for (const el of root.querySelectorAll<HTMLElement>('[data-i18n-aria]')) {
    const key = el.dataset.i18nAria as MessageKey | undefined;
    if (key && key in en) el.setAttribute('aria-label', t(locale, key));
  }
}
