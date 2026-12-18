// The one contract between the main process, the preload and the windows.

export const CHANNELS = {
  request: 'engine:request', // renderer -> main, answered by the engine
  command: 'engine:command', // renderer -> main, fire and forget
  event: 'engine:event', // main -> renderer
  layout: 'bar:layout', // bar -> main: its mode and the height it needs
  ui: 'ui:action', // renderer -> main: window actions
} as const;

export const ENGINE_REQUESTS = [
  'hello',
  'settings.get',
  'settings.save',
  'models.list',
  'model.test',
  'microphones.list',
  'asr.models',
  'tts.download',
  'tts.cancel',
  'tts.delete',
  'asr.download',
  'asr.cancel',
  'asr.delete',
  'voiceprint.status',
  'voiceprint.enroll',
  'voiceprint.cancel',
  'voiceprint.clear',
  'chat.history',
] as const;
export const ENGINE_COMMANDS = [
  'task.run',
  'task.stop',
  'task.confirm',
  'chat.new',
  'voice.start',
  'voice.stop',
  'voice.cancel',
  'voice.preview',
  'voice.hush',
] as const;
export const UI_ACTIONS = [
  'bar:show',
  'bar:hide',
  'settings:open',
  'history:open',
  'history:close',
  'beacon:menu',
  'beacon:hint-show',
  'beacon:hint-hide',
  'beacon:settings',
  'settings:close',
] as const;
export const BAR_MODES = ['idle', 'working', 'confirm', 'done'] as const;

export type EngineRequest = (typeof ENGINE_REQUESTS)[number];
export type EngineCommand = (typeof ENGINE_COMMANDS)[number];
export type UiAction = (typeof UI_ACTIONS)[number];
export type BarMode = (typeof BAR_MODES)[number];

export type Payload = Record<string, string | number | boolean | null>;
export type EngineEvent = { type: string; [field: string]: unknown };

export interface Provider {
  id: string;
  label: string;
  kind: 'plan' | 'api' | 'local';
  default_model: string;
  base_url?: string;
  installed: boolean;
  sign_in: string;
  help: string;
  has_key: boolean;
}

export interface AsrModel {
  id: string;
  name: string;
  engine: string;
  size_mb: number;
  languages: string[];
  installed: boolean;
  runtime_available: boolean;
  recommended: boolean;
  downloading: boolean;
  path: string;
}

export interface VoiceprintStatus {
  enrolled: boolean;
  sample_count: number;
  max_samples: number;
  path: string;
  enrolling: boolean;
}

export interface TtsModel {
  voice: string;
  size: number;
  installed: boolean;
  runtime: boolean;
  downloading: boolean;
  lang?: string;
  recommended?: boolean;
  label_zh?: string;
  label_en?: string;
}

export interface Settings {
  config: {
    provider: string;
    model: string | null;
    base_url: string | null;
    mouse_speed: number;
    confirm_all_actions: boolean;
    grab_selection: boolean;
    wake_word: boolean;
    wake_names: string;
    voiceprint_enabled: boolean;
    voiceprint_threshold: number;
    instructions: string;
    microphone: string;
    speak_captions: boolean;
    speaker_voice: string;
    edge_tts_consent?: boolean;
    ui_language: string;
    ui_theme?: string;
    speech_model: string;
    asr_source: string;
    asr_language: string;
    asr_custom_repo: string;
    auto_download_asr: boolean;
  };
  hotkey: string;
  can_speak: boolean;
  voices: string[];
  asr_models: AsrModel[];
  edge_tts_ready?: boolean;
  tts_models?: TtsModel[];
  voiceprint: VoiceprintStatus;
  providers: Provider[];
  ready: boolean;
}

export interface HistoryAction {
  kind: 'tool' | 'say' | 'status' | 'error' | 'steer';
  text: string;
}

export interface HistoryTurn {
  id: number;
  timestamp: string;
  user: string;
  context: { window?: string; selection?: string };
  actions: HistoryAction[];
  answer: string;
  duration_s: number | null;
  status: 'running' | 'done' | 'error' | 'stopped';
}

export interface ContextMessageSummary {
  role: string;
  text: string;
  has_image: boolean;
  tool_calls?: { name: string; arguments: string }[];
  tool_call_id?: string;
}

export interface ChatHistoryPayload {
  turns: HistoryTurn[];
  context_messages: ContextMessageSummary[];
  running: boolean;
}

export interface ModelTestResult {
  ok: boolean;
  model: string;
  ttft_ms: number;
  total_ms: number;
  reply: string;
}

export interface OpenSkyApi {
  request(type: EngineRequest, payload?: Payload): Promise<unknown>;
  command(type: EngineCommand, payload?: Payload): void;
  layout(mode: BarMode, height: number): void;
  ui(action: UiAction): void;
  onEvent(callback: (event: EngineEvent) => void): () => void;
}

export const includes = <T extends string>(
  list: readonly T[],
  value: unknown,
): value is T =>
  typeof value === 'string' && (list as readonly string[]).includes(value);
