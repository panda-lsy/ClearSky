export type UiLanguage = 'auto' | 'zh-CN' | 'en-US';
export type Locale = 'zh-CN' | 'en-US';

export function resolveLocale(
  setting: string | undefined | null,
  systemLocale?: string,
): Locale {
  if (setting === 'zh-CN') return 'zh-CN';
  if (setting === 'en-US') return 'en-US';
  const sys = (
    systemLocale ??
    (typeof navigator !== 'undefined' ? navigator.language : 'en-US')
  ).toLowerCase();
  return sys.startsWith('zh') ? 'zh-CN' : 'en-US';
}

const en = {
  // Tray & window titles
  'app.name': 'ClearSky',
  'tray.open': 'Open ClearSky',
  'tray.history': 'History & Context',
  'tray.settings': 'Settings',
  'tray.ghostPill': 'Ghost click-through pill',
  'tray.autostart': 'Start with Windows',
  'tray.quit': 'Quit ClearSky',
  'settings.windowTitle': 'ClearSky settings',
  'history.windowTitle': 'ClearSky history & context',
  'beacon.windowTitle': 'ClearSky beacon',

  // Bar
  'bar.hint.listening': 'Say “ClearSky” or “Sky” and what you want',
  'bar.hint.listeningCustom': 'Say “{name}” and what you want',
  'bar.hint.muted': 'The microphone is off',
  'bar.mic.on': 'Turn the microphone on',
  'bar.mic.off': 'Turn the microphone off',
  'bar.settings': 'Settings',
  'bar.newChat': 'New chat',
  'bar.perm.approve': 'Ask',
  'bar.perm.auto': 'Auto',
  'bar.perm.full': 'Full',
  'bar.perm.unrestricted': 'Unrestricted',
  'bar.perm.title': 'Permission mode (click to switch for this session)',
  'bar.confirm.hint': 'Say “yes” or “no”',
  'bar.confirm.deny': 'Deny',
  'bar.confirm.allow': 'Allow',
  'bar.answer.newChat': 'Start a new chat',
  'bar.pill.aria': 'ClearSky is working',
  'bar.pill.looking': 'Looking at the screen',
  'bar.pill.stop': 'Stop',
  'bar.pill.continue': 'Continue',
  'bar.pill.stopTitle': 'Pause / Continue',
  'bar.pill.end': 'End',
  'bar.pill.endTitle': 'Force stop immediately',
  'bar.pill.pausedStatus': 'Paused — click Continue or End',

  // Beacon
  'beacon.aria': 'ClearSky: open the bar',
  'beacon.working': 'ClearSky is working',
  'beacon.listening': 'ClearSky is listening',
  'beacon.muted': 'ClearSky: the microphone is off',

  // Settings header & providers
  'settings.title': 'Settings',
  'settings.subtitle':
    'Pick the model that drives ClearSky. Keys stay in your Windows credential store.',
  'settings.group.plan': 'A plan you already have',
  'settings.group.api': 'API key',
  'settings.group.local': 'On this PC',
  'settings.lead.plan':
    'Uses the subscription you already pay for through its official command-line tool. No API key and no extra bill. Slower per step than an API key.',
  'settings.lead.api':
    'Pay per use with an API key from the provider. The fastest option.',
  'settings.lead.local':
    'Runs on this PC with no account. Needs a vision model and a decent GPU.',
  'settings.mark.installed': 'installed',
  'settings.mark.notInstalled': 'not installed',
  'settings.mark.keySaved': 'key saved',
  'settings.badge.installed': 'Installed',
  'settings.badge.notInstalled': 'Not installed',
  'settings.installLink': 'How to install',
  'settings.signInLabel': 'Sign in once in a terminal',
  'settings.copy': 'Copy',
  'settings.apiKey': 'API key',
  'settings.apiKey.placeholderSaved':
    'Saved in your credential store. Paste a new key to replace it.',
  'settings.apiKey.placeholderNew': 'Paste your key',
  'settings.apiKey.getAt': 'Get a key at ',
  'settings.model': 'Model',
  'settings.model.defaultPlaceholder': 'Default model',
  'settings.model.fetch': 'Fetch models',
  'settings.model.test': 'Test latency',
  'settings.model.testing': 'Testing response & latency…',
  'settings.model.testOk': 'OK · TTFT {ttft} ms · Total {total} ms · “{reply}”',
  'settings.model.testError': 'Test failed: ',
  'settings.customEndpoint': 'Custom endpoint',
  'settings.baseUrl': 'Base URL',

  // Interface language & appearance
  'settings.section.language': 'Language & appearance',
  'settings.uiLanguage': 'Interface language',
  'settings.uiLanguage.auto': 'Follow system',
  'settings.uiLanguage.zhCN': '简体中文',
  'settings.uiLanguage.enUS': 'English',
  'settings.theme': 'Color theme',
  'settings.theme.auto': 'Follow system',
  'settings.theme.light': 'Light',
  'settings.theme.dark': 'Dark',
  'settings.opacity': 'Floating bar opacity',
  'settings.opacity.help':
    'Adjust the transparency of the floating bar and status dot (40%–100%).',
  'settings.nav.general': 'General',
  'settings.nav.appearance': 'Appearance',
  'settings.nav.permissions': 'Permissions',
  'settings.nav.memory': 'Memory',
  'settings.nav.skills': 'Skills',
  'settings.nav.asr': 'Speech recognition (ASR)',
  'settings.nav.tts': 'Text to speech (TTS)',
  'settings.nav.llm': 'LLM models',
  'settings.permissions.mode': 'Default permission mode',
  'settings.permissions.mode.approve': 'Ask before every action',
  'settings.permissions.mode.auto': 'Auto review (recommended)',
  'settings.permissions.mode.full': 'Full access (still checks risky words)',
  'settings.permissions.mode.unrestricted':
    'Unrestricted (ignores risky words)',
  'settings.permissions.mode.help':
    'Switch modes from the floating bar. Shell commands, browser tab listings and external MCP tools always require a decision on the current desktop confirmation card.',
  'settings.permissions.riskyWords': 'Risky words',
  'settings.permissions.riskyWords.placeholder':
    'e.g. transfer, delete all, drop database',
  'settings.permissions.riskyWords.help':
    'Built-in risky words are locked by default—click the lock icon to unlock and edit/remove them. You can also add your own rows (ignored in Unrestricted mode).',
  'settings.permissions.addWord': '+ Add risky word',
  'settings.permissions.defaultBadge': 'Default',
  'settings.permissions.lock': 'Locked default (click to unlock)',
  'settings.permissions.unlock': 'Unlocked (click to re-lock)',
  'settings.permissions.deleteWord': 'Remove',
  'settings.section.dnd': 'Do Not Disturb',
  'settings.dnd.enabled': 'Enable quiet hours (no proactive interruptions)',
  'settings.dnd.start': 'Start time',
  'settings.dnd.end': 'End time',
  'settings.dnd.fullscreen':
    'Pause proactive interruptions when another app is fullscreen',
  'settings.dnd.help':
    'Suppresses passive voice wake and spoken notifications during quiet hours or fullscreen apps. Manual hotkey/click summons always work.',
  'settings.memory.enabled': 'Automatically remember preferences and key facts',
  'settings.memory.help':
    'When enabled, ClearSky saves enduring preferences and facts locally and applies them in future chats. Click any item to inspect details.',
  'settings.memory.empty': 'No saved memories yet.',
  'settings.memory.clearAll': 'Clear all',
  'settings.memory.delete': 'Delete',
  'settings.skills.lead':
    'Import local SKILL.md workflows or copy a prompt so another AI agent (Claude Code, Cursor, Gemini CLI, Codex) can install skills directly into ClearSky.',
  'settings.skills.refresh': 'Refresh skills',
  'settings.skills.refreshed': 'Skills reloaded ({n} total).',
  'settings.skills.copyPrompt': 'Copy import prompt for other agents',
  'settings.skills.copied': 'Copied! Paste into any agent to import a skill.',
  'settings.skills.pathLabel': 'Import from local folder or SKILL.md path',
  'settings.skills.pathPlaceholder': 'e.g. C:\\path\\to\\my-skill or SKILL.md',
  'settings.skills.contentLabel': 'Or paste SKILL.md markdown directly',
  'settings.skills.contentPlaceholder':
    '---\nname: my-skill\ndescription: When to use this skill\n---\n\n# Instructions\n...',
  'settings.skills.import': 'Import skill',
  'settings.skills.empty': 'No skills imported yet.',
  'settings.skills.enabled': 'Enabled',
  'settings.skills.disabled': 'Disabled',
  'settings.skills.delete': 'Delete',
  'settings.loading': 'Loading settings…',
  'settings.retry': 'Retry',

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
  'settings.asr.customRepoPlaceholder':
    'e.g. csukuangfj/sherpa-onnx-... or C:\\models\\sensevoice',
  'settings.asr.autoDownload':
    'Automatically download missing speech model on startup',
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
  'settings.wakeWord': 'Only start a task when I say the wake name first',
  'settings.wakeNames': 'Custom wake names (aliases)',
  'settings.wakeNames.placeholder':
    'e.g. Jarvis, Assistant, Buddy (separate with commas)',
  'settings.wakeNames.help':
    'Call ClearSky by any of these names in addition to “ClearSky” / “Sky” / “晴空” / “小天”. Once a conversation starts, follow-ups do not need the wake name until you start a new chat.',
  'settings.userTitle': 'How ClearSky addresses you',
  'settings.userTitle.placeholder': 'e.g. Sir, Boss, Captain, Alex',
  'settings.userTitle.help':
    'Optional title or nickname ClearSky uses when replying or speaking to you.',
  'settings.persistentMode':
    'Persistent mode (ongoing tasks auto-continue after reporting progress)',
  'settings.persistentInterval': 'Persistent check interval (seconds)',
  'settings.persistentMaxRounds': 'Persistent max rounds (safety cap)',
  'settings.intentFilter':
    'Experimental: Distinguish commands to ClearSky from side-chat with others',
  'settings.intentFilterModel':
    'Optional fast model for intent filter (leave blank to reuse main model)',
  'settings.intentFilterModel.placeholder': 'e.g. gpt-4o-mini / qwen2.5:1.5b',
  'settings.ghostPill':
    'Ghost pill mode (working floating bar is translucent and click-through)',
  'bar.persistent.title': 'Persistent mode (auto-continue ongoing tasks)',
  'settings.voiceprint.section': 'Voiceprint (saved locally)',
  'settings.voiceprint.enable':
    'Only respond to my voice (local voiceprint verification)',
  'settings.voiceprint.enroll': 'Record voice sample',
  'settings.voiceprint.enrollMore': 'Add another sample',
  'settings.voiceprint.cancel': 'Cancel',
  'settings.voiceprint.clear': 'Clear voiceprint',
  'settings.voiceprint.threshold': 'Match strictness',
  'settings.voiceprint.threshold.loose': 'relaxed',
  'settings.voiceprint.threshold.medium': 'balanced',
  'settings.voiceprint.threshold.strict': 'strict',
  'settings.voiceprint.help':
    'Voiceprints are stored as compact numeric vectors in ~/.opensky/voiceprint.json (never raw audio, never uploaded).',
  'settings.voiceprint.status.empty': 'Not enrolled',
  'settings.voiceprint.status.enrolled': 'Enrolled ({n}/{max} samples)',
  'settings.voiceprint.status.enrolling': 'Listening… speak a 2–3 s phrase',
  'settings.voiceprint.msg.prompt':
    'Speak naturally for 2–3 seconds into your microphone to record a voiceprint sample…',
  'settings.voiceprint.msg.enrolled':
    'Voiceprint sample saved ({n}/{max}). Recording 2–3 samples improves accuracy.',
  'settings.voiceprint.msg.failed': 'Could not enroll voiceprint: ',
  'settings.voiceprint.msg.cancelled': 'Voiceprint recording cancelled.',
  'settings.voiceprint.msg.cleared': 'Local voiceprint cleared.',
  'settings.microphone': 'Microphone',
  'settings.microphone.help':
    'Empty means your system default. If the chosen microphone is unplugged, ClearSky falls back to the default.',
  'settings.microphone.default': 'System default',
  'settings.microphone.disconnected': ' (not connected)',
  'settings.microphone.refresh': 'Refresh',
  'settings.microphone.refreshing': 'Refreshing…',
  'settings.microphone.refreshed': 'Microphone list refreshed ({n}).',
  'settings.hotkey': 'Shortcut that opens the bar',
  'settings.hotkey.help':
    'Click the box, then press the keys you want. Press it again, or Esc twice, to stop a task. Use your mouse or keyboard and ClearSky pauses until you are done.',

  // Voice output
  'settings.section.voice': 'Text to speech (TTS)',
  'settings.speakCaptions': 'Say captions out loud',
  'settings.speakMissing':
    'Install the voice first: pip install "opensky[speak]", then restart ClearSky.',
  'settings.voicesLegend': 'Click a name to hear it',

  // Instructions & memory
  'settings.section.instructions': 'System prompt & instructions',
  'settings.systemPromptLabel': 'System prompt (leave blank to use default)',
  'settings.systemPromptHelp':
    'Supports {assistant_name} placeholder; screen coordinate rules are added automatically.',
  'settings.systemPromptLoadDefault': 'Load default',
  'settings.systemPromptReset': 'Reset to default',
  'settings.instructionsLabel': 'Additional rules on every task',
  'settings.instructionsPlaceholder':
    'For example: answer in Chinese. Use Chrome for anything on the web.',
  'settings.memoryHelp':
    'ClearSky remembers the conversation until you start a new one.',
  'settings.forget': 'Forget the conversation',

  // Footer & status messages
  'settings.close': 'Close',
  'settings.save': 'Save',
  'settings.msg.pickProvider': 'Pick a provider and save to get started.',
  'settings.msg.hotkeyInvalid':
    'Hold Ctrl, Alt, Shift or Win and press a letter, number, F-key or Space.',
  'settings.msg.hotkeyNew': 'New shortcut. Save to use it.',
  'settings.msg.fetchingModels': 'Asking the provider for its models…',
  'settings.msg.modelsCount': '{n} models. Start typing to pick one.',
  'settings.msg.modelsEmpty': 'The provider listed no models.',
  'settings.msg.modelsError': 'Could not list models: ',
  'settings.msg.saving': 'Saving…',
  'settings.msg.savedReady':
    'Saved. Press the hotkey and tell ClearSky what to do.',
  'settings.msg.savedPlan':
    'Saved. Install the tool and sign in, then it is ready.',
  'settings.msg.savedNeedKey': 'Saved, but this provider still needs a key.',
  'settings.msg.forgotten':
    'Forgotten. The next task starts a new conversation.',
  'settings.msg.copied': 'Copied. Paste it in a terminal.',
  'settings.msg.engineDown': 'The engine is not answering: ',

  // History & Context window
  'history.title': 'History & Context',
  'history.subtitle':
    'Inspect every turn, executed actions, and the live model context.',
  'history.tab.timeline': 'Conversation',
  'history.tab.context': 'Model context',
  'history.refresh': 'Refresh',
  'history.newChat': 'New chat',
  'history.empty':
    'No conversation yet. Summon ClearSky or speak a command to begin.',
  'history.contextEmpty': 'The model context is currently empty.',
  'history.actionsCount': 'Executed {n} actions',
  'history.actionsSingle': 'Executed 1 action',
  'history.noActions': 'Answered directly (no actions)',
  'history.running': 'Running…',
  'history.stopped': 'Stopped',
  'history.failed': 'Error',
  'history.done': 'Done',
  'history.duration': '{s}s',
  'history.kind.tool': 'Action',
  'history.kind.say': 'Note',
  'history.kind.status': 'Status',
  'history.kind.steer': 'Steer',
  'history.kind.error': 'Error',
  'history.screenshot': 'Screenshot attached',
  'history.windowTag': 'Window: {name}',
  'history.selectionTag': 'Selected text attached',
  'history.role.system': 'System',
  'history.role.user': 'User',
  'history.role.assistant': 'Assistant',
  'history.role.tool': 'Tool',
  'history.loading': 'Loading conversation…',
  'history.error': 'Could not load history: ',
} as const;

export type MessageKey = keyof typeof en;

const zh: Record<MessageKey, string> = {
  // Tray & window titles
  'app.name': 'ClearSky',
  'tray.open': '打开 ClearSky',
  'tray.history': '对话记录与上下文',
  'tray.settings': '设置',
  'tray.ghostPill': '幽灵穿透悬浮窗',
  'tray.autostart': '开机自动启动',
  'tray.quit': '退出 ClearSky',
  'settings.windowTitle': 'ClearSky 设置',
  'history.windowTitle': 'ClearSky 对话记录与上下文',
  'beacon.windowTitle': 'ClearSky 状态点',

  // Bar
  'bar.hint.listening': '说“晴空 / ClearSky”或“小天”，再说出你的需求',
  'bar.hint.listeningCustom': '说“{name}”，再说出你的需求',
  'bar.hint.muted': '麦克风已关闭',
  'bar.mic.on': '开启麦克风',
  'bar.mic.off': '关闭麦克风',
  'bar.settings': '设置',
  'bar.newChat': '新对话',
  'bar.perm.approve': '需批准',
  'bar.perm.auto': '自动审查',
  'bar.perm.full': '完全权限',
  'bar.perm.unrestricted': '无限制',
  'bar.perm.title': '权限模式（点击切换本次应用所有对话权限）',
  'bar.confirm.hint': '可以说“是 / 允许”或“不要 / 取消”',
  'bar.confirm.deny': '拒绝',
  'bar.confirm.allow': '允许',
  'bar.answer.newChat': '开始新对话',
  'bar.pill.aria': 'ClearSky 正在执行',
  'bar.pill.looking': '正在查看屏幕',
  'bar.pill.stop': '停止',
  'bar.pill.continue': '继续',
  'bar.pill.stopTitle': '暂停 / 继续执行',
  'bar.pill.end': '结束',
  'bar.pill.endTitle': '立即强制停止当前任务',
  'bar.pill.pausedStatus': '已暂停 — 可点击继续或结束',

  // Beacon
  'beacon.aria': 'ClearSky：打开浮条',
  'beacon.working': 'ClearSky 正在执行任务',
  'beacon.listening': 'ClearSky 正在聆听',
  'beacon.muted': 'ClearSky：麦克风已关闭',

  // Settings header & providers
  'settings.title': '设置',
  'settings.subtitle':
    '选择驱动 ClearSky 的模型。API 密钥保存在系统凭据管理器中。',
  'settings.group.plan': '已有订阅方案',
  'settings.group.api': 'API 密钥',
  'settings.group.local': '本地模型',
  'settings.lead.plan':
    '通过官方命令行工具使用已有订阅，无需 API 密钥和额外费用，但单步速度略慢。',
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
  'settings.apiKey.placeholderSaved':
    '已保存到系统凭据库，粘贴新密钥即可替换。',
  'settings.apiKey.placeholderNew': '粘贴你的密钥',
  'settings.apiKey.getAt': '获取密钥：',
  'settings.model': '模型',
  'settings.model.defaultPlaceholder': '默认模型',
  'settings.model.fetch': '拉取模型列表',
  'settings.model.test': '测试响应',
  'settings.model.testing': '正在测试连接与延迟…',
  'settings.model.testOk':
    '响应正常 · 首字 {ttft} ms · 总耗时 {total} ms · 回复：{reply}',
  'settings.model.testError': '测试失败：',
  'settings.customEndpoint': '自定义接口地址',
  'settings.baseUrl': 'Base URL',

  // Interface language & appearance
  'settings.section.language': '语言与外观',
  'settings.uiLanguage': '显示语言',
  'settings.uiLanguage.auto': '跟随系统',
  'settings.uiLanguage.zhCN': '简体中文',
  'settings.uiLanguage.enUS': 'English',
  'settings.theme': '界面主题',
  'settings.theme.auto': '跟随系统',
  'settings.theme.light': '浅色模式',
  'settings.theme.dark': '夜间模式',
  'settings.opacity': '悬浮窗透明度',
  'settings.opacity.help': '调整悬浮栏与状态点的透明度（40%–100%）。',
  'settings.nav.general': '通用设置',
  'settings.nav.appearance': '外观',
  'settings.nav.permissions': '权限',
  'settings.nav.memory': '记忆',
  'settings.nav.skills': '技能',
  'settings.nav.asr': '语音识别（ASR）',
  'settings.nav.tts': '语音合成（TTS）',
  'settings.nav.llm': 'LLM 大模型',
  'settings.permissions.mode': '默认权限模式',
  'settings.permissions.mode.approve': '需要批准（每次操作都确认）',
  'settings.permissions.mode.auto': '自动审查（推荐）',
  'settings.permissions.mode.full': '完全权限（仍拦截风险词）',
  'settings.permissions.mode.unrestricted': '无限制模式（无视风险词）',
  'settings.permissions.mode.help':
    '可在悬浮栏切换权限模式。Shell 命令、浏览器标签列表和外部 MCP 工具始终需要在当前桌面确认卡上选择允许或拒绝。',
  'settings.permissions.riskyWords': '风险词列表',
  'settings.permissions.riskyWords.placeholder':
    '输入风险词，例如：转账、删除全部…',
  'settings.permissions.riskyWords.help':
    '默认风险词右侧带有锁图标，点击解锁后可编辑或删除；也可以自行添加新行。在“自动审查”与“完全权限”模式下生效，“无限制模式”会无视所有风险词。',
  'settings.permissions.addWord': '+ 添加风险词',
  'settings.permissions.defaultBadge': '默认',
  'settings.permissions.lock': '默认风险词已锁定（点击解锁）',
  'settings.permissions.unlock': '已解锁（点击重新锁定）',
  'settings.permissions.deleteWord': '删除',
  'settings.section.dnd': '勿扰模式',
  'settings.dnd.enabled': '启用勿扰时段（时段内不主动打扰）',
  'settings.dnd.start': '开始时间',
  'settings.dnd.end': '结束时间',
  'settings.dnd.fullscreen': '当全屏应用运行时不主动打扰（游戏/演示/全屏视频）',
  'settings.dnd.help':
    '勿扰生效期间将暂停被动语音唤醒与主动语音播报；手动通过快捷键或点击呼出仍可正常使用。',
  'settings.memory.enabled': '开启自动记忆（记住偏好与重要信息）',
  'settings.memory.help':
    '开启后，ClearSky 会自动记录你在对话中提到的长期偏好与重要事实；点击下方任意记忆条目可展开查看详细内容。',
  'settings.memory.empty': '暂未保存任何记忆点。',
  'settings.memory.clearAll': '清空全部',
  'settings.memory.delete': '删除',
  'settings.skills.lead':
    '支持导入本地 SKILL.md 技能，或复制导入提示词交给其他 Agent（如 Claude Code、Cursor、Gemini CLI、Codex）直接帮你将技能写入 ClearSky。',
  'settings.skills.refresh': '热刷新技能',
  'settings.skills.refreshed': '已热刷新技能（共 {n} 个）。',
  'settings.skills.copyPrompt': '复制提示词（让其他 Agent 帮忙导入）',
  'settings.skills.copied': '已复制提示词，粘贴给其他 Agent 即可自动导入技能。',
  'settings.skills.pathLabel': '从本地文件夹或 SKILL.md 路径导入',
  'settings.skills.pathPlaceholder': '例如：C:\\path\\to\\my-skill 或 SKILL.md',
  'settings.skills.contentLabel': '或直接粘贴 SKILL.md 内容',
  'settings.skills.contentPlaceholder':
    '---\nname: my-skill\ndescription: 触发场景说明\n---\n\n# 使用步骤\n...',
  'settings.skills.import': '导入技能',
  'settings.skills.empty': '暂未导入任何技能。',
  'settings.skills.enabled': '已启用',
  'settings.skills.disabled': '已停用',
  'settings.skills.delete': '删除',
  'settings.loading': '正在加载设置…',
  'settings.retry': '重试',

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
  'settings.asr.customRepoPlaceholder':
    '例如 csukuangfj/sherpa-onnx-... 或 C:\\models\\sensevoice',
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
  'settings.wakeWord': '仅在说出唤醒称呼后才开始任务',
  'settings.wakeNames': '自定义称呼（唤醒词别名）',
  'settings.wakeNames.placeholder':
    '例如：贾维斯, 小助手, 旺财（多个用逗号分隔）',
  'settings.wakeNames.help':
    '除默认的“晴空 / ClearSky / Sky / 小天”外，也可以用这些称呼唤醒或停止它。开启对话后，在点击「新对话」前后续追问无需重复呼唤。',
  'settings.userTitle': '对我的称呼',
  'settings.userTitle.placeholder': '例如：先生、老板、船长、小李',
  'settings.userTitle.help':
    '设置后，ClearSky 在回复和语音播报中会自然地用这个称呼来称呼你。',
  'settings.persistentMode':
    '持久模式（持续性任务回复进度后自动继续，直到完成或手动停止）',
  'settings.persistentInterval': '持久模式续跑间隔（秒）',
  'settings.persistentMaxRounds': '持久模式最大续跑轮次（防超额上限）',
  'settings.intentFilter':
    '实验性：智能分辨是在命令 ClearSky 还是在和旁人闲聊（过滤无关对话）',
  'settings.intentFilterModel':
    '意图过滤独立轻量模型（留空则复用主模型，填轻量模型更快更省）',
  'settings.intentFilterModel.placeholder': '例如：gpt-4o-mini / qwen2.5:1.5b',
  'settings.ghostPill':
    '幽灵模式（工作时底部悬浮窗半透明且全程鼠标穿透，可通过托盘/顶部状态灯操作）',
  'bar.persistent.title': '持久模式（持续性任务回复后自动继续）',
  'settings.voiceprint.section': '声纹识别（本地保存）',
  'settings.voiceprint.enable':
    '仅响应我的声音（本地声纹核验，抗他人/环境误唤醒）',
  'settings.voiceprint.enroll': '录入声纹样本',
  'settings.voiceprint.enrollMore': '再录一条样本',
  'settings.voiceprint.cancel': '取消录入',
  'settings.voiceprint.clear': '清空声纹',
  'settings.voiceprint.threshold': '声纹匹配严格度',
  'settings.voiceprint.threshold.loose': '宽松',
  'settings.voiceprint.threshold.medium': '标准',
  'settings.voiceprint.threshold.strict': '严格',
  'settings.voiceprint.help':
    '声纹仅以精简数值向量保存在本地 ~/.opensky/voiceprint.json（不保存原始录音，不上传云端）。建议录入 2–3 条自然说话样本以提高识别率。',
  'settings.voiceprint.status.empty': '未录入声纹',
  'settings.voiceprint.status.enrolled': '已录入（{n}/{max} 条样本）',
  'settings.voiceprint.status.enrolling': '正在聆听… 请自然说一句 2–3 秒的话',
  'settings.voiceprint.msg.prompt':
    '请对着麦克风自然说一句 2–3 秒的话（例如“你好晴空，帮我打开浏览器”）…',
  'settings.voiceprint.msg.enrolled':
    '已保存第 {n}/{max} 条声纹样本。录入 2–3 条可进一步提高识别率。',
  'settings.voiceprint.msg.failed': '声纹录入失败：',
  'settings.voiceprint.msg.cancelled': '已取消声纹录入。',
  'settings.voiceprint.msg.cleared': '已清空本地声纹。',
  'settings.microphone': '麦克风',
  'settings.microphone.help':
    '留空表示使用系统默认麦克风；若所选设备被拔出，将自动回退到默认设备。',
  'settings.microphone.default': '系统默认',
  'settings.microphone.disconnected': '（未连接）',
  'settings.microphone.refresh': '刷新',
  'settings.microphone.refreshing': '刷新中…',
  'settings.microphone.refreshed': '已刷新麦克风列表（共 {n} 个）。',
  'settings.hotkey': '呼出快捷键',
  'settings.hotkey.help':
    '点击输入框后按下组合键。再按一次或连按两次 Esc 可停止任务；移动鼠标或敲键盘时 ClearSky 会自动暂停。',

  // Voice output
  'settings.section.voice': '语音播报（TTS）',
  'settings.speakCaptions': '朗读屏幕字幕',
  'settings.speakMissing':
    '请先安装语音播报依赖：pip install "opensky[speak]"，然后重启 ClearSky。',
  'settings.voicesLegend': '点击音色名称试听',

  // Instructions & memory
  'settings.section.instructions': '系统提示词与自定义指令',
  'settings.systemPromptLabel': '系统提示词（留空则使用默认提示词）',
  'settings.systemPromptHelp':
    '支持 {assistant_name} 占位符（自动替换为你设定的助手称呼），屏幕坐标规则会自动附加。',
  'settings.systemPromptLoadDefault': '载入默认提示词',
  'settings.systemPromptReset': '恢复默认',
  'settings.instructionsLabel': '附加规则（每次执行任务都会遵守）',
  'settings.instructionsPlaceholder':
    '例如：始终使用中文回答；网页操作优先使用 Chrome。',
  'settings.memoryHelp': 'ClearSky 会记住当前对话上下文，直到你手动重置。',
  'settings.forget': '清空对话记忆',

  // Footer & status messages
  'settings.close': '关闭',
  'settings.save': '保存',
  'settings.msg.pickProvider': '请选择模型服务商并保存以开始使用。',
  'settings.msg.hotkeyInvalid':
    '请按住 Ctrl、Alt、Shift 或 Win，再按字母、数字、功能键或空格。',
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

  // History & Context window
  'history.title': '对话记录与上下文',
  'history.subtitle': '查看每轮对话、已执行的操作步骤以及当前模型上下文。',
  'history.tab.timeline': '对话记录',
  'history.tab.context': '模型上下文',
  'history.refresh': '刷新',
  'history.newChat': '新对话',
  'history.empty':
    '暂无对话记录。唤起 ClearSky 或说出指令后，这里会实时显示每轮操作与回答。',
  'history.contextEmpty': '当前模型上下文为空。',
  'history.actionsCount': '执行了 {n} 项操作',
  'history.actionsSingle': '执行了 1 项操作',
  'history.noActions': '直接回答（未执行操作）',
  'history.running': '执行中…',
  'history.stopped': '已停止',
  'history.failed': '执行出错',
  'history.done': '已完成',
  'history.duration': '{s} 秒',
  'history.kind.tool': '操作',
  'history.kind.say': '说明',
  'history.kind.status': '状态',
  'history.kind.steer': '插话',
  'history.kind.error': '错误',
  'history.screenshot': '附带屏幕截图',
  'history.windowTag': '窗口：{name}',
  'history.selectionTag': '附带选中文本',
  'history.role.system': '系统提示',
  'history.role.user': '用户',
  'history.role.assistant': '助手',
  'history.role.tool': '工具返回',
  'history.loading': '正在加载对话记录…',
  'history.error': '无法加载对话记录：',
};

const TABLES: Record<Locale, Record<MessageKey, string>> = {
  'en-US': en,
  'zh-CN': zh,
};

export function t(
  locale: Locale,
  key: MessageKey,
  params?: Record<string, string | number>,
): string {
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
  for (const el of root.querySelectorAll<HTMLElement>(
    '[data-i18n-placeholder]',
  )) {
    const key = el.dataset.i18nPlaceholder as MessageKey | undefined;
    if (key && key in en && 'placeholder' in el) {
      (el as HTMLInputElement | HTMLTextAreaElement).placeholder = t(
        locale,
        key,
      );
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
