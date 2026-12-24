const $ = id => document.getElementById(id);
function createChatSessionId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `chat-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const TTS_SPEED_OPTIONS = [1, 1.12, 1.25];
function loadSavedTtsRate() {
  try {
    const raw = Number(window.localStorage?.getItem('energyos_tts_rate'));
    if (TTS_SPEED_OPTIONS.includes(raw)) return raw;
  } catch (_) { /* ignore */ }
  return 1.12;
}

const state = { measurements: [], alerts: [], alertCursor: null, alertsHasMore: false, alertsInitialized: false, alertsLoading: false, alertReadVersion: 0, unreadCount: 0, summary: null, aiInfo: null, daily: [], cost: null, selectedDayKey: null, rangeStart: '', rangeEnd: '', rangeSet: false, rangeInitialized: false, schedules: [], recurringRules: [], editingRuleId: null, filter: 'all', priceTouched: false, pendingCommand: null, chatSessionId: createChatSessionId(), chatSending: false, chatLastMessage: '', chatHasMessages: false, chatScrollTop: 0, chatWasNearBottom: true, chatAddedInVoice: false, chatProviderLabel: 'Sẵn sàng', lastTtsText: '', lastPlaybackRate: 1.12, ttsRate: loadSavedTtsRate(), voiceOutput: true };
const fmt = (v, digits = 2) => v == null || Number.isNaN(Number(v)) ? '—' : Number(v).toFixed(digits);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[ch]));
const dateFmt = value => value ? new Date(value).toLocaleString('vi-VN', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' }) : '—';
const timeFmt = value => value ? new Date(value).toLocaleTimeString('vi-VN', { hour:'2-digit', minute:'2-digit' }) : '—';

function setText(id, value) { const node = $(id); if (node) node.textContent = value; }
function toast(message) { const node = $('toast'); node.textContent = message; node.classList.add('show'); clearTimeout(toast.timer); toast.timer = setTimeout(() => node.classList.remove('show'), 3200); }

const CLOUD_MASCOT_SVG = '<svg class="cloud-mascot-svg" viewBox="0 0 100 84" aria-hidden="true"><path class="cloud-body" d="M28 69h44c11.8 0 21-8.8 21-19.8 0-9.6-7.1-17.8-16.7-19.4C73.7 17.8 63 9 50 9c-11.2 0-20.8 6.8-24.6 16.5C15.1 26.8 7 35.4 7 46c0 12.7 9.4 23 21 23z"/><path class="cloud-shade" d="M16 58c4.4 6.6 11.7 11 20 11h36c10.3 0 18.8-6.8 20.6-16-4.5 6.8-12.5 11.2-21.8 11.2H31.5c-6.2 0-11.7-2.4-15.5-6.2z"/><path class="cloud-highlight" d="M34.5 22c4.8-5.6 13.5-8.4 21.5-6.3-5.6 1.5-10.8 4.4-14.6 8.3-2.6 2.7-6.1 2.1-6.9-2z"/><g class="cloud-eyes"><rect class="cloud-eye-shape left" x="35.5" y="38.5" width="7.2" height="14.5" rx="3.6"/><rect class="cloud-eye-shape right" x="57.3" y="38.5" width="7.2" height="14.5" rx="3.6"/></g></svg>';
const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition || null;
const onDeviceSpeechCtor = [window.SpeechRecognition, window.webkitSpeechRecognition]
  .find(ctor => typeof ctor?.available === 'function' && 'processLocally' in ctor.prototype);
const vietnameseSpeechPack = { langs: ['vi-VN'], processLocally: true };
let vietnamesePackStatus = 'unknown';

async function checkVietnamesePack() {
  if (!onDeviceSpeechCtor) return;
  try {
    vietnamesePackStatus = await onDeviceSpeechCtor.available(vietnameseSpeechPack);
  } catch (_) {
    vietnamesePackStatus = 'unknown';
  }
}


function createCloudMascotElement(variant = 'avatar', mascotState = 'static') {
  const wrap = document.createElement('div');
  wrap.className = `cloud-mascot cloud-mascot--${variant}`;
  wrap.dataset.mascotState = mascotState;
  wrap.setAttribute('aria-hidden', 'true');
  wrap.innerHTML = `<span class="cloud-mascot-badge"><span class="cloud-mascot-rim"></span><span class="cloud-mascot-specular"></span><span class="cloud-mascot-figure">${CLOUD_MASCOT_SVG}</span></span>`;
  return wrap;
}

let pendingChatRow = null;
const activeDraftPollers = new Set();

let remoteTtsAudio = null;
let remoteTtsAbort = null;
let remoteTtsRun = 0;
let localVoiceAttempt = null;
let warmVoiceWorker = null;
let warmVoiceTimer;
let preferLocalVoice = false;
let localVoiceBundle;
const voicePreferenceKey = 'energyos_voice_engine';

function rememberVoiceEngine(local) {
  preferLocalVoice = local;
  try {
    localStorage.setItem(voicePreferenceKey, local ? 'device' : 'browser');
  } catch (_) { /* This tab can still remember the selection. */ }
}

async function restoreVoiceEngine() {
  try {
    const choice = localStorage.getItem(voicePreferenceKey);
    if (choice) {
      preferLocalVoice = choice === 'device';
      return;
    }
    // The previous version only left a model cache after an explicit download.
    if (!await window.caches?.has('energyos-voice-model')) return;
    const cache = await caches.open('energyos-voice-model');
    const paths = (await cache.keys()).map(request => new URL(request.url).pathname);
    const files = ['encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt'];
    if (files.every(file => paths.some(path => path.endsWith('/streaming/int8/' + file))) &&
        !localStorage.getItem(voicePreferenceKey)) rememberVoiceEngine(true);
  } catch (_) { /* Storage can be restricted in private browsing. */ }
}
restoreVoiceEngine();

const voiceSession = {
  viewActive: false,
  state: 'idle',
  id: 0,
  recognition: null,
  recognitionActive: false,
  manualCancel: false,
  submitted: false,
  finalTranscript: '',
  interimTranscript: '',
  lastTranscript: '',
  lastReply: '',
  lastTtsText: '',
  lastAction: null,
  lastDraft: null,
  errorContext: 'mic',
  chatAbort: null,
};

function isCoarseOrPhoneViewport() {
  return window.matchMedia('(pointer: coarse)').matches || window.innerWidth <= 650;
}

function announceAssistant(message) {
  const node = $('assistantLiveAnnouncer');
  if (!node || !message) return;
  node.textContent = '';
  requestAnimationFrame(() => { node.textContent = message; });
}

function setAssistantHeaderStatus(label, voiceAttr = null) {
  setText('chatProvider', label);
  const panel = $('assistantPanel');
  if (panel && voiceAttr !== null) panel.dataset.voice = voiceAttr;
}

function syncChatEmptyState() {
  const empty = $('chatEmptyState');
  const list = $('chatMessages');
  if (empty) empty.hidden = state.chatHasMessages;
  if (list) list.hidden = !state.chatHasMessages;
}

function saveChatScrollPosition() {
  const area = $('chatScrollArea');
  if (!area) return;
  state.chatScrollTop = area.scrollTop;
  const distanceFromBottom = area.scrollHeight - area.clientHeight - area.scrollTop;
  state.chatWasNearBottom = distanceFromBottom <= 36;
}

function restoreChatScrollPosition() {
  const area = $('chatScrollArea');
  if (!area) return;
  requestAnimationFrame(() => {
    if (state.chatAddedInVoice && state.chatWasNearBottom) {
      area.scrollTop = area.scrollHeight;
    } else {
      area.scrollTop = state.chatScrollTop;
    }
    state.chatAddedInVoice = false;
  });
}

function scrollChatToBottom() {
  const area = $('chatScrollArea');
  if (!area) return;
  requestAnimationFrame(() => { area.scrollTop = area.scrollHeight; });
}

function buildRelayConfirmButton(action, promptMessage, onConfirm) {
  const button = document.createElement('button');
  button.className = 'chat-confirm';
  button.type = 'button';
  button.textContent = action.relay_on ? '✓ Xác nhận BẬT relay' : '✓ Xác nhận TẮT relay';
  button.addEventListener('click', () => {
    button.disabled = true;
    button.textContent = 'Đang gửi lệnh…';
    onConfirm(promptMessage, button);
  });
  return button;
}

function stopAllDraftPollers() {
  activeDraftPollers.forEach(timerId => clearTimeout(timerId));
  activeDraftPollers.clear();
}

function setDraftCardStatus(statusEl, stateName, text) {
  if (!statusEl) return;
  statusEl.hidden = !text;
  if (stateName) statusEl.dataset.state = stateName;
  else delete statusEl.dataset.state;
  const textNode = statusEl.querySelector('.chat-draft-status-text');
  if (textNode) textNode.textContent = text || '';
}

function pollChatDraftAck(commandId, deviceId, targetOn, displayName, statusEl, sessionSnapshot) {
  const expiresAt = Date.now() + 9000;
  const step = async () => {
    if (sessionSnapshot !== state.chatSessionId) return;
    if (Date.now() >= expiresAt) {
      setDraftCardStatus(statusEl, 'timeout', `Hết thời gian chờ ${displayName} xác nhận (ACK) — trạng thái relay chưa đổi.`);
      toast('Hết thời gian chờ ổ cắm xác nhận.');
      return;
    }
    try {
      const url = `/api/commands/${encodeURIComponent(commandId)}?device_id=${encodeURIComponent(deviceId)}`;
      const res = await fetch(url);
      if (sessionSnapshot !== state.chatSessionId) return;
      if (res.ok) {
        const ack = await res.json();
        if (ack.acked && ack.device_id === deviceId) {
          if (ack.accepted) {
            const label = ack.relay_on ? 'bật (ON)' : 'tắt (OFF)';
            setDraftCardStatus(statusEl, 'accepted', `Đã ${label} ${displayName} thành công (ổ cắm đã xác nhận ACK).`);
            toast(`Ổ cắm xác nhận: ${displayName} ${ack.relay_on ? 'ON' : 'OFF'}.`);
            refresh();
          } else {
            const reasonText = formatAckReason(ack.reason);
            setDraftCardStatus(statusEl, 'rejected', `Bị từ chối: ${reasonText}.`);
            toast(`Lệnh bị từ chối: ${reasonText}`);
          }
          return;
        }
      }
    } catch (_) {
      // Keep polling until expiry
    }
    const timer = setTimeout(() => {
      activeDraftPollers.delete(timer);
      step();
    }, 520);
    activeDraftPollers.add(timer);
  };
  const first = setTimeout(() => {
    activeDraftPollers.delete(first);
    step();
  }, 420);
  activeDraftPollers.add(first);
}

function buildChatDraftCard(draft) {
  const card = document.createElement('div');
  card.className = 'chat-draft-card';
  card.dataset.draftId = draft.draft_id;
  card.dataset.kind = draft.kind;
  const payload = draft.payload || {};
  const sessionSnapshot = state.chatSessionId;
  let locked = false;

  const statusEl = document.createElement('div');
  statusEl.className = 'chat-draft-status';
  statusEl.setAttribute('role', 'status');
  statusEl.setAttribute('aria-live', 'polite');
  statusEl.hidden = true;
  statusEl.innerHTML = '<span class="cmd-spinner" aria-hidden="true"></span><span class="chat-draft-status-text"></span>';

  if (draft.kind === 'relay') {
    const isOn = Boolean(payload.relay_on);
    const displayName = payload.display_name || payload.device_id || 'Thiết bị';
    card.innerHTML = `
      <div class="chat-draft-head">
        <strong>${esc(displayName)}</strong>
        <span class="chat-draft-kind ${isOn ? 'is-relay-on' : 'is-relay-off'}">${isOn ? 'BẬT RELAY' : 'TẮT RELAY'}</span>
      </div>
      <div class="chat-draft-meta">
        <div><span>Thao tác</span><b>${isOn ? 'Bật cấp tải (ON)' : 'Tắt ngắt tải (OFF)'}</b></div>
        <div><span>Cơ chế</span><b>Chờ ACK từ ESP32</b></div>
      </div>
      ${isOn && payload.auto_trip_latched ? '<p class="chat-draft-warn">Thiết bị đang khóa tự ngắt quá tải; hãy kiểm tra tải rồi chọn Đặt lại bảo vệ trong Điều khiển tải.</p>' : ''}
      ${payload.web_control_enabled === false ? '<p class="chat-draft-warn">Điều khiển Web hiện đang tắt trong cấu hình server.</p>' : ''}
    `;

    const actions = document.createElement('div');
    actions.className = 'chat-draft-actions';
    const confirmBtn = document.createElement('button');
    confirmBtn.type = 'button';
    confirmBtn.className = `chat-draft-btn ${isOn ? 'primary' : 'danger'}`;
    confirmBtn.textContent = isOn ? '✓ Xác nhận BẬT' : '✓ Xác nhận TẮT';
    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'chat-draft-btn secondary';
    cancelBtn.textContent = 'Hủy';

    const disableAll = () => {
      locked = true;
      confirmBtn.disabled = true;
      cancelBtn.disabled = true;
    };

    confirmBtn.addEventListener('click', async () => {
      if (locked) return;
      disableAll();
      setDraftCardStatus(statusEl, 'waiting', 'Đang gửi lệnh và chờ ổ cắm xác nhận…');
      try {
        const res = await controlFetch(`/api/chat/drafts/${encodeURIComponent(draft.draft_id)}/confirm`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionSnapshot }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Không thể gửi lệnh điều khiển');
        setDraftCardStatus(statusEl, 'waiting', 'Đang chờ ổ cắm xác nhận…');
        pollChatDraftAck(data.command_id, data.device_id, Boolean(data.relay_on), data.display_name || displayName, statusEl, sessionSnapshot);
      } catch (error) {
        setDraftCardStatus(statusEl, 'rejected', error.message || 'Không gửi được lệnh.');
        toast(error.message || 'Không gửi được lệnh.');
      }
    });

    cancelBtn.addEventListener('click', async () => {
      if (locked) return;
      disableAll();
      try {
        await fetch(`/api/chat/drafts/${encodeURIComponent(draft.draft_id)}/cancel`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionSnapshot }),
        });
      } catch (_) { /* ignore */ }
      setDraftCardStatus(statusEl, 'cancelled', 'Đã hủy yêu cầu điều khiển.');
    });

    actions.append(confirmBtn, cancelBtn);
    card.append(actions, statusEl);
    return card;
  }

  // Recurring Schedule Preview & Inline Editor Card
  const stateDraft = {
    name: String(payload.name || 'Kịch bản tự động'),
    on_time: String(payload.on_time || '19:00'),
    off_time: String(payload.off_time || '22:00'),
    weekdays: Array.isArray(payload.weekdays) ? [...payload.weekdays] : [0, 1, 2, 3, 4],
    display_name: String(payload.display_name || payload.device_id || 'Thiết bị'),
    timezone_label: String(payload.timezone_label || 'Giờ Việt Nam (UTC+7)'),
  };

  const formatDaysLabel = days => {
    const clean = [...new Set(days)].sort((a, b) => a - b);
    if (clean.length === 7) return 'Hằng ngày (T2–CN)';
    if (clean.join(',') === '0,1,2,3,4') return 'Thứ 2 đến Thứ 6';
    if (clean.join(',') === '5,6') return 'Cuối tuần (T7, CN)';
    const labels = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
    return clean.map(d => labels[d] || d).join(' · ') || 'Chưa chọn';
  };

  const head = document.createElement('div');
  head.className = 'chat-draft-head';
  head.innerHTML = `<strong class="draft-title-text">${esc(stateDraft.name)}</strong><span class="chat-draft-kind">XEM TRƯỚC LỊCH</span>`;

  const meta = document.createElement('div');
  meta.className = 'chat-draft-meta';
  const renderMeta = () => {
    head.querySelector('.draft-title-text').textContent = stateDraft.name;
    meta.innerHTML = `
      <div><span>Thiết bị</span><b>${esc(stateDraft.display_name)}</b></div>
      <div><span>Múi giờ</span><b>${esc(stateDraft.timezone_label)}</b></div>
      <div><span>Bật lúc</span><b>${esc(stateDraft.on_time)}</b></div>
      <div><span>Tắt lúc</span><b>${esc(stateDraft.off_time)}</b></div>
      <div class="span-2"><span>Ngày lặp</span><b>${esc(formatDaysLabel(stateDraft.weekdays))}</b></div>
    `;
  };
  renderMeta();

  const editBox = document.createElement('div');
  editBox.className = 'chat-draft-edit';
  editBox.hidden = true;
  const dayNames = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
  editBox.innerHTML = `
    <label>Tên kịch bản<input type="text" class="draft-edit-name" maxlength="80" value="${esc(stateDraft.name)}"></label>
    <div class="chat-draft-time-row">
      <label>Bật lúc (24h)<input type="text" class="draft-edit-on" inputmode="numeric" maxlength="5" placeholder="HH:mm" value="${esc(stateDraft.on_time)}"></label>
      <label>Tắt lúc (24h)<input type="text" class="draft-edit-off" inputmode="numeric" maxlength="5" placeholder="HH:mm" value="${esc(stateDraft.off_time)}"></label>
    </div>
    <div class="chat-draft-days" role="group" aria-label="Chọn ngày lặp">
      ${dayNames.map((lbl, idx) => `<label><input type="checkbox" value="${idx}" ${stateDraft.weekdays.includes(idx) ? 'checked' : ''}><span>${lbl}</span></label>`).join('')}
    </div>
  `;

  const syncFromEditor = () => {
    const n = editBox.querySelector('.draft-edit-name').value.trim();
    const onT = editBox.querySelector('.draft-edit-on').value.trim();
    const offT = editBox.querySelector('.draft-edit-off').value.trim();
    const days = [...editBox.querySelectorAll('.chat-draft-days input:checked')].map(el => Number(el.value));
    if (!n) return 'Tên kịch bản không được để trống.';
    if (!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(onT) || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(offT)) {
      return 'Giờ bật và giờ tắt phải có dạng HH:mm (00:00–23:59).';
    }
    if (onT === offT) return 'Giờ bật và giờ tắt không được trùng nhau.';
    if (!days.length) return 'Hãy chọn ít nhất một thứ trong tuần.';
    stateDraft.name = n;
    stateDraft.on_time = onT;
    stateDraft.off_time = offT;
    stateDraft.weekdays = days;
    renderMeta();
    return '';
  };

  const actions = document.createElement('div');
  actions.className = 'chat-draft-actions';
  const saveBtn = document.createElement('button');
  saveBtn.type = 'button';
  saveBtn.className = 'chat-draft-btn primary';
  saveBtn.textContent = '✓ Lưu lịch';
  const editBtn = document.createElement('button');
  editBtn.type = 'button';
  editBtn.className = 'chat-draft-btn secondary';
  editBtn.textContent = 'Sửa';
  const cancelBtn = document.createElement('button');
  cancelBtn.type = 'button';
  cancelBtn.className = 'chat-draft-btn secondary';
  cancelBtn.textContent = 'Hủy';

  const disableAll = () => {
    locked = true;
    saveBtn.disabled = true;
    editBtn.disabled = true;
    cancelBtn.disabled = true;
  };

  editBtn.addEventListener('click', () => {
    if (locked) return;
    if (editBox.hidden) {
      editBox.hidden = false;
      editBtn.textContent = 'Xong sửa';
      setDraftCardStatus(statusEl, '', '');
    } else {
      const err = syncFromEditor();
      if (err) {
        setDraftCardStatus(statusEl, 'rejected', err);
        return;
      }
      editBox.hidden = true;
      editBtn.textContent = 'Sửa';
      setDraftCardStatus(statusEl, '', '');
    }
  });

  saveBtn.addEventListener('click', async () => {
    if (locked) return;
    if (!editBox.hidden) {
      const err = syncFromEditor();
      if (err) {
        setDraftCardStatus(statusEl, 'rejected', err);
        return;
      }
      editBox.hidden = true;
      editBtn.textContent = 'Sửa';
    }
    disableAll();
    setDraftCardStatus(statusEl, 'waiting', 'Đang lưu kịch bản…');
    try {
      const res = await controlFetch(`/api/chat/drafts/${encodeURIComponent(draft.draft_id)}/confirm`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: sessionSnapshot,
          overrides: {
            name: stateDraft.name,
            on_time: stateDraft.on_time,
            off_time: stateDraft.off_time,
            weekdays: stateDraft.weekdays,
          },
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Không lưu được kịch bản');
      setDraftCardStatus(statusEl, 'accepted', data.message || 'Đã lưu lịch bật/tắt thành công.');
      toast('Đã lưu lịch bật/tắt mới.');
      loadRecurringRules();
    } catch (error) {
      locked = false;
      saveBtn.disabled = false;
      editBtn.disabled = false;
      cancelBtn.disabled = false;
      setDraftCardStatus(statusEl, 'rejected', error.message || 'Không lưu được kịch bản.');
      toast(error.message || 'Không lưu được kịch bản.');
    }
  });

  cancelBtn.addEventListener('click', async () => {
    if (locked) return;
    disableAll();
    editBox.hidden = true;
    try {
      await fetch(`/api/chat/drafts/${encodeURIComponent(draft.draft_id)}/cancel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionSnapshot }),
      });
    } catch (_) { /* ignore */ }
    setDraftCardStatus(statusEl, 'cancelled', 'Đã hủy bản nháp lịch.');
  });

  actions.append(saveBtn, editBtn, cancelBtn);
  card.append(head, meta, editBox, actions, statusEl);
  return card;
}

function removePendingChatMessage() {
  if (pendingChatRow) {
    pendingChatRow.remove();
    pendingChatRow = null;
  }
}

function showPendingChatMessage() {
  const body = $('chatMessages');
  if (!body) return;
  removePendingChatMessage();
  state.chatHasMessages = true;
  syncChatEmptyState();

  const row = document.createElement('div');
  row.className = 'chat-message assistant is-pending';
  row.appendChild(createCloudMascotElement('avatar', 'static'));

  const bubble = document.createElement('div');
  bubble.className = 'chat-bubble';
  bubble.setAttribute('role', 'status');
  bubble.setAttribute('aria-label', 'Đang trả lời');
  bubble.innerHTML = '<span class="chat-typing-dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="sr-only">Đang trả lời…</span>';

  row.appendChild(bubble);
  body.appendChild(row);
  pendingChatRow = row;
  if (!voiceSession.viewActive) scrollChatToBottom();
}

function addChatMessage(role, message, action = null, sourcePrompt = '', draft = null) {
  const body = $('chatMessages');
  if (!body) return;
  state.chatHasMessages = true;
  syncChatEmptyState();

  const row = document.createElement('div');
  row.className = `chat-message ${role}`;

  if (role === 'assistant') {
    row.appendChild(createCloudMascotElement('avatar', 'static'));
  }

  const bubble = document.createElement('div');
  bubble.className = 'chat-bubble';
  bubble.textContent = message;

  if (draft && draft.draft_id) {
    bubble.appendChild(buildChatDraftCard(draft));
  } else if (action) {
    const promptToConfirm = sourcePrompt || state.chatLastMessage;
    const confirmWrap = document.createElement('div');
    confirmWrap.appendChild(buildRelayConfirmButton(action, promptToConfirm, (msg) => {
      sendChatMessage(msg, true, false);
    }));
    bubble.appendChild(confirmWrap);
  }

  row.appendChild(bubble);
  body.appendChild(row);

  if (voiceSession.viewActive) {
    state.chatAddedInVoice = true;
  } else {
    scrollChatToBottom();
  }
}

function normalizeVietnameseSpeech(message) {
  let text = String(message || '').trim();
  if (!text) return '';
  text = text.replace(/```[\s\S]*?```/g, ' ');
  text = text.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1');
  text = text.replace(/https?:\/\/\S+|www\.\S+/gi, '');
  text = text.replace(/`([^`]*)`/g, '$1');
  text = text.replace(/\*\*|__|~~/g, '');
  text = text.replace(/\s*·\s*/g, ', ');
  text = text.replace(/(?<!\w)(-?\d+(?:[.,]\d+)?)\s*kWh(?![a-zA-ZÀ-ỹ0-9_])/gi, (_, n) => `${n.replace(',', ' phẩy ')} kilôoát giờ`);
  text = text.replace(/(?<!\w)(-?\d+(?:[.,]\d+)?)\s*kW(?![a-zA-ZÀ-ỹ0-9_])/gi, (_, n) => `${n.replace(',', ' phẩy ')} kilôoát`);
  text = text.replace(/(?<!\w)(-?\d+(?:[.,]\d+)?)\s*W(?![a-zA-ZÀ-ỹ0-9_])/gi, (_, n) => `${n.replace(',', ' phẩy ')} oát`);
  text = text.replace(/(?<!\w)(-?\d+(?:[.,]\d+)?)\s*V(?![a-zA-ZÀ-ỹ0-9_])/gi, (_, n) => `${n.replace(',', ' phẩy ')} vôn`);
  text = text.replace(/(?<!\w)(-?\d+(?:[.,]\d+)?)\s*A(?![a-zA-ZÀ-ỹ0-9_])/gi, (_, n) => `${n.replace(',', ' phẩy ')} ampe`);
  text = text.replace(/(?<!\w)(-?\d[\d.,]*)\s*(?:VND|VNĐ|₫|đ)(?![a-zA-ZÀ-ỹ0-9_])/gi, '$1 đồng');
  text = text.replace(/(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)/g, (_, h, m) => (m === '00' ? `${Number(h)} giờ` : `${Number(h)} giờ ${Number(m)}`));
  text = text.replace(/\brelay\s+(?:đang\s+)?ON\b/gi, 'rơ le đang bật');
  text = text.replace(/\brelay\s+(?:đang\s+)?OFF\b/gi, 'rơ le đang tắt');
  text = text.replace(/\brelay\b/gi, 'rơ le');
  text = text.replace(/\bPF\b/g, 'hệ số công suất');
  text = text.replace(/\bAI\b/g, 'A I');
  text = text.replace(/\bMQTT\b/gi, 'M Q T T');
  text = text.replace(/\bPZEM\b/gi, 'P Z E M');
  text = text.replace(/\bESP32\b/gi, 'E S P 32');
  text = text.replace(/auto_trip/gi, 'tự ngắt quá tải');
  text = text.replace(/command_ack/gi, 'xác nhận từ ổ cắm');
  return text.replace(/\s{2,}/g, ' ').trim();
}

function setChatStopSpeakVisible(visible) {
  const btn = $('chatStopSpeakBtn');
  if (btn) btn.hidden = !visible;
}

function stopChatAudio() {
  remoteTtsRun += 1;
  if (remoteTtsAbort) {
    try { remoteTtsAbort.abort(); } catch (_) { /* ignore */ }
    remoteTtsAbort = null;
  }
  if (remoteTtsAudio) {
    const audio = remoteTtsAudio;
    remoteTtsAudio = null;
    audio.onplaying = null;
    audio.onended = null;
    audio.onerror = null;
    try { audio.pause(); } catch (_) { /* ignore */ }
  }
  setChatStopSpeakVisible(false);
}

function formatTtsRateLabel(rate) {
  return `${String(rate).replace('.', ',')}×`;
}

function applyAudioPlaybackRate(audio, rate) {
  if (!audio) return;
  const safeRate = TTS_SPEED_OPTIONS.includes(Number(rate)) ? Number(rate) : 1.12;
  try { audio.defaultPlaybackRate = safeRate; } catch (_) { /* ignore */ }
  try { audio.playbackRate = safeRate; } catch (_) { /* ignore */ }
  try { if ('preservesPitch' in audio) audio.preservesPitch = true; } catch (_) { /* ignore */ }
  try { if ('webkitPreservesPitch' in audio) audio.webkitPreservesPitch = true; } catch (_) { /* ignore */ }
  try { if ('mozPreservesPitch' in audio) audio.mozPreservesPitch = true; } catch (_) { /* ignore */ }
  state.lastPlaybackRate = audio.playbackRate || safeRate;
}

function syncTtsSpeedButton() {
  const btn = $('voiceSpeedBtn');
  if (!btn) return;
  const label = formatTtsRateLabel(state.ttsRate);
  btn.textContent = label;
  btn.dataset.rate = String(state.ttsRate);
  btn.title = `Tốc độ đọc: ${label} (bấm để đổi 1× / 1,12× / 1,25×)`;
  btn.setAttribute('aria-label', `Tốc độ đọc giọng nói: ${label}`);
}

function splitSpeechChunks(spoken, maxLen = 170) {
  const sentences = spoken.split(/(?<=[.!?])\s+/).map(s => s.trim()).filter(Boolean);
  const chunks = [];
  let current = '';
  const pushWordByWord = (segment) => {
    for (const word of segment.split(/\s+/).filter(Boolean)) {
      if ((current + ' ' + word).length > maxLen && current) {
        chunks.push(current);
        current = '';
      }
      current += (current ? ' ' : '') + word;
    }
  };
  for (const sentence of sentences) {
    if (sentence.length > maxLen) {
      if (current) { chunks.push(current); current = ''; }
      pushWordByWord(sentence);
    } else if ((current + ' ' + sentence).length > maxLen && current) {
      chunks.push(current);
      current = sentence;
    } else {
      current += (current ? ' ' : '') + sentence;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

async function speakRemoteVietnamese(message, callbacks = {}, preNormalizedText = '', userInitiated = false) {
  const spoken = String(preNormalizedText || '').trim() || normalizeVietnameseSpeech(message);
  state.lastTtsText = spoken;
  const chunks = splitSpeechChunks(spoken, 170);
  if (!chunks.length) {
    callbacks.onEnded?.();
    return;
  }

  stopChatAudio();
  const run = remoteTtsRun;
  const controller = new AbortController();
  remoteTtsAbort = controller;
  let startedPlaying = false;

  const fetchChunkUrl = async (text) => {
    const response = await fetch('/api/tts/vi?text=' + encodeURIComponent(text), { signal: controller.signal });
    if (!response.ok) throw new Error('tts_unavailable');
    const blob = await response.blob();
    if (!blob.type.startsWith('audio/') || !blob.size) throw new Error('invalid_audio');
    return URL.createObjectURL(blob);
  };

  // A tap can authorize playback only while its handler is still running.
  // On retry, set the endpoint as the first source and call play before awaiting.
  let nextPromise = userInitiated ? null : fetchChunkUrl(chunks[0]);

  for (let i = 0; i < chunks.length; i += 1) {
    if (run !== remoteTtsRun) {
      nextPromise?.then(u => URL.revokeObjectURL(u)).catch(() => {});
      return;
    }
    const direct = userInitiated && i === 0;
    const url = direct ? '/api/tts/vi?text=' + encodeURIComponent(chunks[0]) : await nextPromise;
    if (run !== remoteTtsRun) {
      if (!direct) URL.revokeObjectURL(url);
      return;
    }
    // Pre-fetch next chunk concurrently while current chunk plays to minimize pauses
    if (i + 1 < chunks.length) {
      nextPromise = fetchChunkUrl(chunks[i + 1]);
      nextPromise.catch(() => {});
    }
    try {
      const audio = new Audio(url);
      applyAudioPlaybackRate(audio, state.ttsRate);
      remoteTtsAudio = audio;
      await new Promise((resolve, reject) => {
        audio.onloadedmetadata = () => applyAudioPlaybackRate(audio, state.ttsRate);
        audio.onplaying = () => {
          if (run !== remoteTtsRun) return;
          applyAudioPlaybackRate(audio, state.ttsRate);
          if (!startedPlaying) {
            startedPlaying = true;
            callbacks.onPlaying?.();
          }
        };
        audio.onended = resolve;
        audio.onerror = () => reject(new Error('audio_playback_failed'));
        audio.play().catch(reject);
      });
    } finally {
      if (!direct) URL.revokeObjectURL(url);
      if (run === remoteTtsRun) remoteTtsAudio = null;
    }
  }

  if (run === remoteTtsRun) {
    remoteTtsAbort = null;
    callbacks.onEnded?.();
  }
}

function speakChatInTextMode(message, ttsText = '') {
  if (!state.voiceOutput || !message || voiceSession.viewActive) return;
  const panel = $('assistantPanel');
  if (panel?.hidden) return;
  const runBefore = remoteTtsRun + 1;
  speakRemoteVietnamese(message, {
    onPlaying: () => {
      if (voiceSession.viewActive || $('assistantPanel')?.hidden) {
        stopChatAudio();
        return;
      }
      setChatStopSpeakVisible(true);
      setAssistantHeaderStatus('Đang đọc…', 'speaking');
      announceAssistant('Đang đọc câu trả lời');
    },
    onEnded: () => {
      setChatStopSpeakVisible(false);
      if (!voiceSession.viewActive) {
        setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
      }
    },
  }, ttsText).catch((error) => {
    if (error?.name === 'AbortError') return;
    if (remoteTtsRun === runBefore && !voiceSession.viewActive) {
      setChatStopSpeakVisible(false);
      setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
      toast('Không phát được giọng Việt');
    }
  });
}

function formatProviderLabel(provider) {
  if (provider === 'gemini') return 'Gemini';
  if (provider === 'ollama') return 'Ollama local';
  if (provider === 'local-rules') return 'Trợ lý cục bộ';
  return 'Sẵn sàng';
}

async function startNewChatSession() {
  const prevSid = state.chatSessionId;
  stopAllDraftPollers();
  if (voiceSession.viewActive) {
    exitVoiceMode({ focusInput: false });
  } else {
    stopAllVoiceAndAudio();
  }
  removePendingChatMessage();

  state.chatSessionId = createChatSessionId();
  state.chatHasMessages = false;
  state.chatLastMessage = '';
  state.chatScrollTop = 0;
  state.chatWasNearBottom = true;
  state.chatAddedInVoice = false;
  state.chatProviderLabel = 'Sẵn sàng';
  voiceSession.lastTranscript = '';
  voiceSession.lastReply = '';
  voiceSession.lastTtsText = '';
  voiceSession.lastAction = null;
  voiceSession.lastDraft = null;

  const list = $('chatMessages');
  if (list) list.innerHTML = '';
  syncChatEmptyState();
  setAssistantHeaderStatus('Sẵn sàng', 'idle');
  announceAssistant('Đã bắt đầu cuộc trò chuyện mới');

  if (prevSid) {
    fetch('/api/chat/reset', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: prevSid }),
    }).catch(() => { /* ignore network errors during reset */ });
  }
}

async function sendChatMessage(message, confirm = false, showUser = true) {
  const value = String(message || '').trim();
  if (!value || state.chatSending) return;
  state.chatSending = true;
  const sessionSnapshot = state.chatSessionId;
  state.chatLastMessage = value;
  if (showUser) addChatMessage('user', value);

  const input = $('chatInput');
  const send = $('chatSendBtn');
  if (input) input.disabled = true;
  if (send) send.disabled = true;
  stopChatAudio();
  setAssistantHeaderStatus('Đang trả lời…', 'processing');
  showPendingChatMessage();

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: value,
        confirm,
        session_id: sessionSnapshot,
        ui_device_id: currentDevice(),
        input_mode: 'text',
      }),
    });
    const data = await response.json();
    if (sessionSnapshot !== state.chatSessionId) return;
    if (!response.ok) throw new Error(data.detail || 'Chatbot không phản hồi');

    if (data.session_id) state.chatSessionId = data.session_id;
    removePendingChatMessage();
    const reply = data.reply || 'Chưa có câu trả lời.';
    const ttsText = data.tts_text || '';
    const action = data.requires_confirmation ? data.action : null;
    const draft = data.requires_confirmation ? data.draft : null;
    addChatMessage('assistant', reply, action, value, draft);

    state.chatProviderLabel = formatProviderLabel(data.provider);
    setAssistantHeaderStatus(state.chatProviderLabel, 'idle');

    if (data.command_sent) toast(`${reply} Mã lệnh: ${data.command_id}`);
    if (state.voiceOutput && !voiceSession.viewActive && !$('assistantPanel')?.hidden) {
      speakChatInTextMode(reply, ttsText);
    }
  } catch (error) {
    if (sessionSnapshot !== state.chatSessionId) return;
    removePendingChatMessage();
    addChatMessage('assistant', `Không thể xử lý: ${error.message}`);
    setAssistantHeaderStatus('Lỗi kết nối', 'error');
  } finally {
    state.chatSending = false;
    removePendingChatMessage();
    if (input) input.disabled = false;
    if (send) send.disabled = false;
    if (input && !voiceSession.viewActive && !$('assistantPanel')?.hidden && !isCoarseOrPhoneViewport()) {
      input.focus({ preventScroll: true });
    }
  }
}

function renderVoiceView(nextState, options = {}) {
  const view = $('voiceView');
  const panel = $('assistantPanel');
  const voiceBtn = $('voiceBtn');
  if (!view || !panel) return;

  voiceSession.state = nextState;
  view.dataset.voiceState = nextState;
  panel.dataset.voice = nextState;
  const mascot = $('voiceMascot');
  if (mascot) mascot.dataset.mascotState = nextState;
  const thinkingDots = $('voiceThinkingDots');
  if (thinkingDots) thinkingDots.hidden = nextState !== 'processing';

  const hasReply = Boolean(options.reply);
  view.dataset.hasReply = String(hasReply);

  const statusLabels = {
    idle: options.status || 'Đã dừng nghe',
    opening: options.status || 'Đang mở micro…',
    listening: options.status || 'Đang nghe…',
    processing: options.status || 'Đang trả lời…',
    speaking: options.status || 'Đang đọc câu trả lời',
    done: options.status || 'Đã xong',
    error: options.status || 'Không thể dùng giọng nói',
  };
  const statusText = statusLabels[nextState] || 'Sẵn sàng nghe';
  setText('voiceStatus', statusText);

  const headerStatusMap = {
    idle: 'Chế độ giọng nói',
    opening: 'Đang mở micro…',
    listening: 'Đang nghe…',
    processing: 'Đang xử lý…',
    speaking: 'Đang đọc…',
    done: state.chatProviderLabel,
    error: 'Có lỗi giọng nói',
  };
  if (voiceSession.viewActive) {
    setAssistantHeaderStatus(headerStatusMap[nextState] || 'Chế độ giọng nói', nextState);
  }

  const interimEl = $('voiceInterim');
  if (interimEl) {
    const interimText = nextState === 'listening' ? String(options.interim || '').trim() : '';
    interimEl.textContent = interimText;
    interimEl.hidden = !interimText;
  }

  const promptEl = $('voiceUserPrompt');
  if (promptEl) {
    const promptText = ['processing', 'speaking', 'done', 'error'].includes(nextState)
      ? String(options.prompt || '').trim()
      : '';
    promptEl.textContent = promptText ? `“${promptText}”` : '';
    promptEl.hidden = !promptText;
  }

  const replyCard = $('voiceReplyCard');
  const replyTextEl = $('voiceReplyText');
  const replyActionsEl = $('voiceReplyActions');
  if (replyCard && replyTextEl && replyActionsEl) {
    const replyText = ['speaking', 'done', 'error'].includes(nextState) ? String(options.reply || '').trim() : '';
    replyTextEl.textContent = replyText;
    replyCard.hidden = !replyText;
    replyActionsEl.innerHTML = '';
    if (replyText && options.draft && options.draft.draft_id) {
      replyActionsEl.appendChild(buildChatDraftCard(options.draft));
      replyActionsEl.hidden = false;
    } else if (replyText && options.action) {
      const promptToConfirm = options.prompt || voiceSession.lastTranscript || state.chatLastMessage;
      const confirmBtn = buildRelayConfirmButton(options.action, promptToConfirm, (msg) => {
        submitVoiceTranscript(voiceSession.id, msg, true, false);
      });
      replyActionsEl.appendChild(confirmBtn);
      replyActionsEl.hidden = false;
    } else {
      replyActionsEl.hidden = true;
    }
  }

  const errorEl = $('voiceErrorText');
  if (errorEl) {
    const detail = nextState === 'error' ? String(options.errorDetail || '').trim() : '';
    errorEl.textContent = detail;
    errorEl.hidden = !detail;
  }
  const retry = $('voiceRetryBtn');
  if (retry) {
    retry.hidden = nextState === 'error' && voiceSession.errorContext === 'unsupported';
    retry.textContent = voiceSession.errorContext === 'tts' ? 'Phát câu trả lời'
      : voiceSession.errorContext === 'install-vi' ? 'Tải gói tiếng Việt' : 'Thử lại';
  }
  const local = $('voiceLocalBtn');
  if (local) local.hidden = nextState !== 'error' || !options.offerLocalVoice;

  const ctrlGroups = {
    voiceCtrlOpening: nextState === 'opening',
    voiceCtrlListening: nextState === 'listening',
    voiceCtrlProcessing: nextState === 'processing',
    voiceCtrlSpeaking: nextState === 'speaking',
    voiceCtrlDone: nextState === 'done' || nextState === 'idle',
    voiceCtrlError: nextState === 'error',
  };
  Object.entries(ctrlGroups).forEach(([id, visible]) => {
    const node = $(id);
    if (node) node.hidden = !visible;
  });

  if (voiceBtn) {
    const micActive = nextState === 'opening' || nextState === 'listening';
    voiceBtn.setAttribute('aria-pressed', String(micActive));
  }

  if (options.announce !== false) {
    announceAssistant(statusText);
  }
}

function clearVoiceTimers() {
  if (voiceSession.openTimer) {
    clearTimeout(voiceSession.openTimer);
    voiceSession.openTimer = null;
  }
  if (voiceSession.listenTimer) {
    clearTimeout(voiceSession.listenTimer);
    voiceSession.listenTimer = null;
  }
}

function abortVoiceRecognition() {
  voiceSession.manualCancel = true;
  clearVoiceTimers();
  releaseLocalVoice();
  const rec = voiceSession.recognition;
  voiceSession.recognition = null;
  if (rec) {
    rec.onstart = null;
    rec.onaudiostart = null;
    rec.onspeechstart = null;
    rec.onresult = null;
    rec.onerror = null;
    rec.onend = null;
    if (voiceSession.recognitionActive) {
      try { rec.abort(); } catch (_) { /* ignore */ }
    }
  }
  voiceSession.recognitionActive = false;
}

function cancelPendingVoiceChat() {
  if (voiceSession.chatAbort) {
    try { voiceSession.chatAbort.abort(); } catch (_) { /* ignore */ }
    voiceSession.chatAbort = null;
  }
}

function stopAllVoiceAndAudio() {
  voiceSession.id += 1;
  abortVoiceRecognition();
  cancelPendingVoiceChat();
  stopChatAudio();
  const voiceBtn = $('voiceBtn');
  if (voiceBtn) voiceBtn.setAttribute('aria-pressed', 'false');
}

function speakVoiceReply(sid, prompt, reply, action, draft = null, ttsText = '', userInitiated = false) {
  if (sid !== voiceSession.id || !voiceSession.viewActive) return;
  if (!state.voiceOutput) {
    renderVoiceView('done', { prompt, reply, action, draft });
    return;
  }
  renderVoiceView('processing', {
    status: 'Đang chuẩn bị giọng đọc…',
    prompt,
    announce: false,
  });
  speakRemoteVietnamese(reply, {
    onPlaying: () => {
      if (sid !== voiceSession.id || !voiceSession.viewActive) {
        stopChatAudio();
        return;
      }
      renderVoiceView('speaking', { prompt, reply, action, draft });
    },
    onEnded: () => {
      if (sid !== voiceSession.id || !voiceSession.viewActive) return;
      renderVoiceView('done', { prompt, reply, action, draft });
    },
  }, ttsText, userInitiated).catch((error) => {
    if (error?.name === 'AbortError') return;
    if (sid !== voiceSession.id || !voiceSession.viewActive) return;
    voiceSession.errorContext = 'tts';
    renderVoiceView('error', {
      status: 'Không phát được giọng Việt',
      errorDetail: error?.name === 'NotAllowedError' ? 'Trình duyệt chặn tự phát âm thanh. Bấm Phát câu trả lời để nghe.' : 'Bấm Phát câu trả lời để thử lại.',
      prompt,
      reply,
      action,
      draft,
    });
  });
}

// Only a new, final microphone result can use the direct lamp shortcut.
let lastLampVoiceSession = null;
function lampIntent(text) {
  // Match a complete imperative, never a substring of a question or schedule.
  const phrase = text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/g, 'd').replace(/[,!\.]+/g, ' ').trim().replace(/\s+/g, ' ')
    .replace(/^(?:(?:hey |chao )?(?:energy ?os|tro ly|ban) oi |hey energy ?os )/, '')
    .replace(/^(?:(?:ban |hay |vui long |lam on |giup (?:toi|minh|em) ))+/, '')
    .replace(/(?: (?:di|nhe|nha|a|ngay|luon|ho toi|ho minh|cho toi|cho minh|cho em|giup toi|giup minh|giup em|gium toi|gium minh|dum toi|dum minh|giup|gium|dum))+$/, '')
    .replace(/ (?:cho|giup|ho|gium|dum) (?:toi|minh|em) /, ' ');
  const match = /^(bat|mo|tat|ngat|on|off) (?:(?:cai|chiec) )?(?:(?:bong |cai )?den(?: led)?|ro le|ro-le|role|relay|re lay|ri lay|cong tac|o cam|tai|dien)(?: hien tai)?(?: len| xuong| ra| lai| di)?$/.exec(phrase);
  return match ? ['bat','mo','on'].includes(match[1]) : null;
}

async function submitVoiceTranscript(sid, transcript, confirm = false, showUser = true, finalMic = false) {
  const value = String(transcript || '').trim();
  if (!value || sid !== voiceSession.id) return;

  const intent = finalMic && !confirm ? lampIntent(value) : null;
  if (intent !== null) {
    if (!voiceSession.viewActive || voiceSession.manualCancel || lastLampVoiceSession === sid) return;
    lastLampVoiceSession = sid;
  }
  const sessionSnapshot = state.chatSessionId;
  voiceSession.submitted = true;
  voiceSession.lastTranscript = value;
  voiceSession.lastReply = '';
  voiceSession.lastTtsText = '';
  voiceSession.lastAction = null;
  voiceSession.lastDraft = null;
  state.chatLastMessage = value;

  if (showUser) addChatMessage('user', value);

  renderVoiceView('processing', {
    status: confirm ? 'Đang gửi lệnh…' : 'Đang trả lời…',
    prompt: value,
  });

  cancelPendingVoiceChat();
  const controller = new AbortController();
  voiceSession.chatAbort = controller;

  try {
    if (intent !== null) {
      const meter = state.summary?.devices?.find(d => d.device_id === defaultLamp);
      let reply;
      if (currentDevice() !== defaultLamp || controlDevice() !== defaultLamp ||
          meter?.profile?.device_type !== 'light' || state.summary?.fan?.active) {
        reply = 'Hãy chọn ổ ESP32 trước khi nói lệnh.';
      } else if (!controlKey) {
        reply = 'Bạn hãy mở khóa điều khiển rồi nói lại lệnh.';
        openControlDialog();
      } else if (state.pendingCommand) {
        reply = 'Đang chờ phản hồi của lệnh trước.';
      } else {
        const sent = await sendCommand(intent);
        reply = sent ? 'Đã gửi lệnh ' + (intent ? 'bật' : 'tắt') + ' đèn. Đang chờ ổ cắm phản hồi.' : 'Chưa xác nhận được lệnh. Bạn kiểm tra trạng thái ổ cắm nhé.';
      }
      if (sid !== voiceSession.id || sessionSnapshot !== state.chatSessionId) return;
      voiceSession.lastReply = reply;
      addChatMessage('assistant', reply, null, value, null);
      if (!voiceSession.viewActive) return;
      if (state.voiceOutput) speakVoiceReply(sid, value, reply, null, null, reply);
      else renderVoiceView('done', {prompt:value, reply});
      return;
    }
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: value,
        confirm,
        session_id: sessionSnapshot,
        ui_device_id: currentDevice(),
        input_mode: 'voice',
      }),
      signal: controller.signal,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Chatbot không phản hồi');
    if (sid !== voiceSession.id || sessionSnapshot !== state.chatSessionId) return;

    if (data.session_id) state.chatSessionId = data.session_id;
    const repeatRelay = !confirm && data.requires_confirmation &&
      (data.draft?.kind === 'relay' || (!data.draft && data.action?.type === 'relay'));
    const reply = repeatRelay ? 'Bạn nói lại “bật đèn” hoặc “tắt đèn” nhé. Mình chưa gửi lệnh.' : data.reply || 'Chưa có câu trả lời.';
    const ttsText = repeatRelay ? reply : data.tts_text || '';
    const action = !repeatRelay && data.requires_confirmation ? data.action : null;
    const draft = !repeatRelay && data.requires_confirmation ? data.draft : null;
    voiceSession.lastReply = reply;
    voiceSession.lastTtsText = ttsText;
    voiceSession.lastAction = action;
    voiceSession.lastDraft = draft;
    state.chatProviderLabel = formatProviderLabel(data.provider);

    addChatMessage('assistant', reply, action, value, draft);
    if (data.command_sent) toast(`${reply} Mã lệnh: ${data.command_id}`);

    if (!voiceSession.viewActive) return;

    if (!state.voiceOutput) {
      renderVoiceView('done', { prompt: value, reply, action, draft });
      return;
    }

    speakVoiceReply(sid, value, reply, action, draft, ttsText);
  } catch (error) {
    if (error?.name === 'AbortError' || sid !== voiceSession.id) return;
    voiceSession.errorContext = 'chat';
    renderVoiceView('error', {
      status: 'Không thể kết nối trợ lý',
      errorDetail: error.message || 'Vui lòng thử lại hoặc nhập bằng bàn phím.',
      prompt: value,
    });
  } finally {
    if (voiceSession.chatAbort === controller) voiceSession.chatAbort = null;
  }
}

function mapSpeechErrorMessage(code) {
  return ({
    'not-allowed': 'Chưa có quyền dùng micro',
    'service-not-allowed': 'Trình duyệt chặn dịch vụ nhận giọng nói',
    'audio-capture': 'Không tìm thấy micro',
    'no-speech': 'Chưa nghe thấy giọng nói',
    network: 'Không kết nối được dịch vụ nhận giọng nói',
    'open-timeout': 'Không kết nối được dịch vụ nhận giọng nói',
    'insecure-context': 'Cần mở qua HTTPS để dùng micro',
  })[code] || 'Không nhận được giọng nói';
}

function mapSpeechErrorDetail(code) {
  return ({
    'not-allowed': /Android/i.test(navigator.userAgent)
      ? 'Trong Chrome, chạm biểu tượng bên trái địa chỉ → Quyền → Micrô → Cho phép. Nếu vẫn bị chặn, mở Cài đặt điện thoại → Ứng dụng → Chrome → Quyền → Micrô, rồi bấm Thử lại.'
      : 'Cho phép trang EnergyOS dùng micro trong cài đặt trang và kiểm tra quyền micro của trình duyệt trong cài đặt thiết bị. Sau đó bấm Thử lại.',
    'service-not-allowed': 'Hãy mở trực tiếp EnergyOS bằng Chrome hoặc Safari thay vì trình duyệt tích hợp trong ứng dụng (Zalo, Messenger, Facebook).',
    'audio-capture': 'Kiểm tra thiết bị có micro hoạt động và không bị ứng dụng khác chiếm dụng, sau đó bấm Thử lại.',
    'no-speech': 'Bấm Thử lại và nói rõ, gần micro hơn (ví dụ: “Công suất hiện tại bao nhiêu?”).',
    network: 'Đường nhận giọng của trình duyệt (Web Speech API) không kết nối được — Dashboard vẫn hoạt động bình thường. Hãy mở trực tiếp bằng Chrome/Safari có mạng ổn định, hoặc bấm Nhập bằng bàn phím và dùng nút micro trên bàn phím điện thoại.',
    'open-timeout': 'Trình duyệt không khởi động được dịch vụ nhận giọng trong thời gian chờ. Mở trực tiếp bằng Chrome/Safari hoặc bấm Nhập bằng bàn phím để dùng đọc chính tả trên bàn phím điện thoại.',
    'insecure-context': 'Hãy truy cập qua địa chỉ HTTPS để trình duyệt cho phép dùng micro.',
  })[code] || 'Thử lại trên Chrome/Safari mở trực tiếp, hoặc bấm Nhập bằng bàn phím và dùng micro trên bàn phím điện thoại.';
}

async function renderVoiceFailure(sid, code, useDeviceVoice) {
  if (code === 'not-allowed') {
    let permission;
    try {
      permission = (await navigator.permissions.query({ name: 'microphone' })).state;
    } catch (_) { /* Some browsers only report permission through getUserMedia. */ }
    if (sid !== voiceSession.id || !voiceSession.viewActive) return;
    if (permission !== 'denied') {
      const offerLocalVoice = await hasLocalVoiceBundle();
      if (sid !== voiceSession.id || !voiceSession.viewActive) return;
      if (offerLocalVoice) {
        renderVoiceView('error', {
          status: 'Trình duyệt chưa mở được nhận giọng',
          errorDetail: 'Chọn Nhận giọng trên thiết bị và cho phép dùng micro khi được hỏi. Bộ tiếng Việt cần khoảng 100 MB ở lần tải đầu.',
          offerLocalVoice: true,
        });
        return;
      }
    }
  }
  const status = mapSpeechErrorMessage(code);
  renderVoiceView('error', { status, errorDetail: mapSpeechErrorDetail(code) });
  if (!['network', 'open-timeout', 'service-not-allowed', 'no-speech', 'unsupported', 'ctor-failed'].includes(code)) return;
  const packCheck = useDeviceVoice || !onDeviceSpeechCtor ? null : checkVietnamesePack();
  Promise.all([packCheck, hasLocalVoiceBundle()]).then(([, offerLocalVoice]) => {
    if (sid !== voiceSession.id || !voiceSession.viewActive || voiceSession.state !== 'error') return;
    let errorDetail = mapSpeechErrorDetail(code);
    if (!useDeviceVoice && vietnamesePackStatus === 'downloadable' && typeof onDeviceSpeechCtor?.install === 'function') {
      voiceSession.errorContext = 'install-vi';
      errorDetail = 'Chrome có gói tiếng Việt riêng. Bấm Tải gói tiếng Việt để dùng gói của Chrome.';
    }
    if (offerLocalVoice) {
      const description = 'Nhận giọng trên thiết bị tải bộ tiếng Việt khoảng 100 MB ở lần đầu. Âm thanh micro được xử lý ngay trong trang.';
      errorDetail = voiceSession.errorContext === 'install-vi' ? `${errorDetail} ${description}` : description;
    }
    renderVoiceView('error', { status, errorDetail, offerLocalVoice });
  });
}

function hasLocalVoiceBundle() {
  if (!window.isSecureContext || !window.Worker || !window.AudioContext ||
      !window.AudioWorkletNode || !navigator.mediaDevices?.getUserMedia) return Promise.resolve(false);
  localVoiceBundle ??= fetch('/static/voice-asr/index.js', { method: 'HEAD' })
    .then(res => res.ok && /javascript/i.test(res.headers.get('content-type') || ''))
    .catch(() => false);
  return localVoiceBundle;
}

function discardWarmVoice() {
  clearTimeout(warmVoiceTimer);
  warmVoiceWorker?.terminate();
  warmVoiceWorker = null;
}

function releaseLocalVoice(reuse = true) {
  if (!localVoiceAttempt) return;
  const { worker, context, input, microphone, worklet, ready, sid } = localVoiceAttempt;
  localVoiceAttempt = null;
  if (worker && ready && reuse) {
    worker.onmessage = null;
    worker.onerror = discardWarmVoice;
    worker.postMessage({ type: 'stop', session: sid });
    warmVoiceWorker = worker;
    warmVoiceTimer = setTimeout(discardWarmVoice, 90000);
  } else {
    worker?.terminate();
  }
  input?.disconnect();
  worklet?.disconnect();
  worklet?.port.close();
  microphone?.getTracks().forEach(track => track.stop());
  context?.close().catch(() => {});
}

async function startLocalVoice() {
  const sid = voiceSession.id;
  const attempt = { sid };
  localVoiceAttempt = attempt;
  const active = () => sid === voiceSession.id && localVoiceAttempt === attempt && voiceSession.viewActive;
  const fail = (code) => {
    if (!active()) return;
    clearVoiceTimers();
    releaseLocalVoice(false);
    const microphoneError = code === 'not-allowed' || code === 'audio-capture';
    if (!microphoneError) rememberVoiceEngine(false);
    renderVoiceView('error', {
      status: microphoneError ? mapSpeechErrorMessage(code) : 'Chưa mở được bộ nhận giọng trên thiết bị',
      errorDetail: microphoneError ? mapSpeechErrorDetail(code) : 'Bấm Thử lại để dùng nhận giọng của trình duyệt hoặc chọn Nhận giọng trên thiết bị để mở lại bộ tiếng Việt.',
      offerLocalVoice: !microphoneError,
    });
  };

  renderVoiceView('opening', { status: 'Đang mở micro…' });
  try {
    attempt.context = new AudioContext();
    const resumed = attempt.context.resume().then(() => true, () => false);
    // Request permission in the tap handler, before any network or WASM work.
    const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (!active()) {
      microphone.getTracks().forEach(track => track.stop());
      return;
    }
    attempt.microphone = microphone;
    const track = microphone.getAudioTracks()[0];
    track.enabled = false;
    track.onended = () => fail('audio-capture');
    voiceSession.openTimer = setTimeout(() => fail(), 120000);
    const context = attempt.context;
    await context.audioWorklet.addModule('/static/voice-local-mic.js');
    if (!await resumed) throw new Error('AudioContext unavailable');
    if (!active()) return;
    clearTimeout(warmVoiceTimer);
    const worker = warmVoiceWorker || new Worker('/static/voice-local-worker.js?v=2', { type: 'module' });
    warmVoiceWorker = null;
    attempt.worker = worker;
    setText('voiceStatus', 'Đang mở bộ tiếng Việt…');
    worker.onerror = () => fail();
    worker.onmessage = ({ data }) => {
      if (!active() || data.session !== sid) return;
      if (data.type === 'download') {
        setText('voiceStatus', `Đang tải bộ tiếng Việt (${data.index}/${data.total})…`);
      } else if (data.type === 'initializing') {
        setText('voiceStatus', 'Đang khởi động nhận giọng…');
        clearVoiceTimers();
        voiceSession.openTimer = setTimeout(() => fail(), 30000);
      } else if (data.type === 'ready') {
        try {
          attempt.ready = true;
          track.enabled = true;
          const input = context.createMediaStreamSource(microphone);
          const worklet = new AudioWorkletNode(context, 'energy-voice-mic');
          attempt.input = input;
          attempt.worklet = worklet;
          worklet.onprocessorerror = () => fail();
          worklet.port.onmessage = ({ data: pcm }) => {
            if (active()) worker.postMessage({ type: 'samples', session: sid, rate: context.sampleRate, pcm }, [pcm.buffer]);
          };
          input.connect(worklet);
          worklet.connect(context.destination);
          clearVoiceTimers();
          renderVoiceView('listening', { status: 'Đang nghe trên thiết bị…' });
          voiceSession.listenTimer = setTimeout(() => fail(), 35000);
        } catch (_) {
          fail('audio-capture');
        }
      } else if (data.type === 'partial') {
        voiceSession.interimTranscript = data.text;
        renderVoiceView('listening', { status: 'Đang nghe trên thiết bị…', interim: data.text });
      } else if (data.type === 'final') {
        clearVoiceTimers();
        releaseLocalVoice();
        if (data.transcript) {
          submitVoiceTranscript(sid, data.transcript, false, true, true);
        } else {
          renderVoiceView('error', {
            status: mapSpeechErrorMessage('no-speech'),
            errorDetail: mapSpeechErrorDetail('no-speech'),
          });
        }
      } else if (data.type === 'error') {
        fail();
      }
    };
    worker.postMessage({ type: 'start', session: sid });
  } catch (error) {
    const micCode = { NotAllowedError: 'not-allowed', NotFoundError: 'audio-capture', NotReadableError: 'audio-capture' }[error.name];
    fail(micCode);
  }
}

window.addEventListener('pagehide', () => {
  if (localVoiceAttempt) {
    stopAllVoiceAndAudio();
    renderVoiceView('idle', { status: 'Đã dừng nghe' });
  }
  discardWarmVoice();
});

async function installVietnamesePack() {
  const sid = voiceSession.id;
  renderVoiceView('opening', { status: 'Đang tải gói tiếng Việt…' });
  let installed = false;
  try {
    installed = await onDeviceSpeechCtor.install(vietnameseSpeechPack);
    await checkVietnamesePack();
  } catch (_) { /* Chrome rejected or could not download the pack. */ }
  if (sid !== voiceSession.id || !voiceSession.viewActive) return;
  voiceSession.errorContext = 'mic';
  if (installed && vietnamesePackStatus === 'available') {
    renderVoiceView('idle', { status: 'Đã có gói tiếng Việt. Bấm Nói tiếp để dùng micro.' });
  } else {
    hasLocalVoiceBundle().then(offerLocalVoice => {
      if (sid !== voiceSession.id || !voiceSession.viewActive) return;
      renderVoiceView('error', {
        status: 'Chưa tải được gói tiếng Việt của Chrome',
        errorDetail: offerLocalVoice ? 'Bạn có thể thử lại hoặc dùng bộ nhận giọng của EnergyOS trên thiết bị (khoảng 100 MB lần đầu).'
          : 'Bạn có thể thử lại hoặc dùng nút micro trên bàn phím điện thoại.',
        offerLocalVoice,
      });
    });
  }
}

function startVoiceListening() {
  stopAllVoiceAndAudio();
  const sid = voiceSession.id;

  voiceSession.manualCancel = false;
  voiceSession.submitted = false;
  voiceSession.finalTranscript = '';
  voiceSession.interimTranscript = '';
  voiceSession.errorContext = 'mic';
  voiceSession.lastDiag = {
    sid,
    secure: Boolean(window.isSecureContext),
    inIframe: window.self !== window.top,
    events: [],
    errorCode: null,
  };

  if (!window.isSecureContext) {
    voiceSession.errorContext = 'unsupported';
    voiceSession.lastDiag.errorCode = 'insecure-context';
    renderVoiceView('error', {
      status: mapSpeechErrorMessage('insecure-context'),
      errorDetail: mapSpeechErrorDetail('insecure-context'),
    });
    return;
  }

  if (preferLocalVoice) {
    startLocalVoice();
    return;
  }

  if (!SpeechRecognitionCtor) {
    voiceSession.errorContext = 'unsupported';
    voiceSession.lastDiag.errorCode = 'unsupported';
    renderVoiceFailure(sid, 'unsupported', false);
    return;
  }

  const useDeviceVoice = vietnamesePackStatus === 'available' && Boolean(onDeviceSpeechCtor);
  let recognition;
  try {
    recognition = useDeviceVoice ? new onDeviceSpeechCtor() : new SpeechRecognitionCtor();
    if (useDeviceVoice) recognition.processLocally = true;
  } catch (_) {
    voiceSession.lastDiag.errorCode = 'ctor-failed';
    renderVoiceFailure(sid, 'ctor-failed', useDeviceVoice);
    return;
  }

  recognition.lang = 'vi-VN';
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;
  voiceSession.recognition = recognition;

  let failureCode = '';
  let started = false;

  const recordDiag = (evName) => {
    if (voiceSession.lastDiag?.sid === sid) {
      voiceSession.lastDiag.events.push(evName);
    }
  };

  recognition.onstart = () => {
    if (sid !== voiceSession.id || !voiceSession.viewActive || voiceSession.manualCancel) {
      try { recognition.abort(); } catch (_) { /* ignore */ }
      return;
    }
    started = true;
    clearVoiceTimers();
    recordDiag('start');
    voiceSession.recognitionActive = true;
    renderVoiceView('listening', {
      status: useDeviceVoice ? 'Đang nghe tiếng Việt trên thiết bị…' : 'Đang nghe…',
    });
    voiceSession.listenTimer = setTimeout(() => {
      if (sid !== voiceSession.id || voiceSession.submitted || !voiceSession.recognitionActive) return;
      if (voiceSession.interimTranscript) {
        // Let the recognizer finalize the utterance instead of sending a provisional guess.
        try { recognition.stop(); } catch (_) { abortVoiceRecognition(); }
        return;
      }
      failureCode = 'no-speech';
      voiceSession.lastDiag.errorCode = 'no-speech';
      abortVoiceRecognition();
      voiceSession.errorContext = 'mic';
      renderVoiceFailure(sid, 'no-speech', useDeviceVoice);
    }, 15000);
  };

  recognition.onaudiostart = () => {
    if (sid === voiceSession.id) recordDiag('audiostart');
  };

  recognition.onspeechstart = () => {
    if (sid === voiceSession.id) recordDiag('speechstart');
  };

  recognition.onresult = (event) => {
    if (sid !== voiceSession.id || voiceSession.manualCancel || voiceSession.submitted) return;
    recordDiag('result');
    let finalText = '';
    let interimText = '';
    for (let i = 0; i < event.results.length; i += 1) {
      const result = event.results[i];
      const text = result?.[0]?.transcript || '';
      if (result.isFinal) finalText += text;
      else interimText += text;
    }
    voiceSession.finalTranscript = finalText.trim();
    voiceSession.interimTranscript = interimText.trim();

    const preview = `${finalText} ${interimText}`.replace(/\s+/g, ' ').trim();
    if (voiceSession.finalTranscript && !voiceSession.submitted) {
      clearVoiceTimers();
      voiceSession.recognitionActive = false;
      try { recognition.stop(); } catch (_) { /* ignore */ }
      submitVoiceTranscript(sid, voiceSession.finalTranscript, false, true, true);
      return;
    }
    if (preview && voiceSession.state === 'listening') {
      const interimEl = $('voiceInterim');
      if (interimEl) {
        interimEl.textContent = preview;
        interimEl.hidden = false;
      }
    }
  };

  recognition.onerror = (event) => {
    if (sid !== voiceSession.id) return;
    clearVoiceTimers();
    voiceSession.recognitionActive = false;
    const code = String(event?.error || 'unknown');
    recordDiag(`error:${code}`);
    if (code === 'aborted' && voiceSession.manualCancel) return;
    failureCode = code;
    if (voiceSession.lastDiag?.sid === sid) voiceSession.lastDiag.errorCode = code;
    voiceSession.errorContext = 'mic';
    renderVoiceFailure(sid, code, useDeviceVoice);
  };

  recognition.onend = () => {
    if (sid !== voiceSession.id || !voiceSession.viewActive) return;
    clearVoiceTimers();
    recordDiag('end');
    voiceSession.recognitionActive = false;
    if (voiceSession.recognition === recognition) voiceSession.recognition = null;
    if (voiceSession.submitted || failureCode) return;
    if (voiceSession.manualCancel) {
      renderVoiceView('idle', { status: 'Đã dừng nghe' });
      return;
    }
    if (voiceSession.finalTranscript) {
      submitVoiceTranscript(sid, voiceSession.finalTranscript, false, true, true);
      return;
    }
    voiceSession.errorContext = 'mic';
    renderVoiceFailure(sid, 'no-speech', useDeviceVoice);
  };

  renderVoiceView('opening', { status: 'Đang mở micro…' });
  voiceSession.openTimer = setTimeout(() => {
    if (sid !== voiceSession.id || started || voiceSession.submitted || failureCode || voiceSession.manualCancel) return;
    failureCode = 'open-timeout';
    if (voiceSession.lastDiag?.sid === sid) voiceSession.lastDiag.errorCode = 'open-timeout';
    abortVoiceRecognition();
    voiceSession.errorContext = 'mic';
    renderVoiceFailure(sid, 'open-timeout', useDeviceVoice);
  }, 5500);

  try {
    voiceSession.recognitionActive = true;
    recognition.start();
  } catch (error) {
    clearVoiceTimers();
    voiceSession.recognitionActive = false;
    voiceSession.recognition = null;
    voiceSession.errorContext = 'mic';
    renderVoiceFailure(sid, error.name === 'NotAllowedError' ? 'not-allowed' : 'ctor-failed', useDeviceVoice);
  }
}

function enterVoiceMode() {
  const panel = $('assistantPanel');
  const chatView = $('chatView');
  const voiceView = $('voiceView');
  const backHeaderBtn = $('voiceBackHeaderBtn');
  if (!panel || !chatView || !voiceView) return;

  if (!voiceSession.viewActive) {
    saveChatScrollPosition();
  }
  stopChatAudio();

  voiceSession.viewActive = true;
  panel.dataset.view = 'voice';
  chatView.hidden = true;
  voiceView.hidden = false;
  if (backHeaderBtn) backHeaderBtn.hidden = false;

  startVoiceListening();
}

function exitVoiceMode({ focusInput = false, preserveDraft = false } = {}) {
  const panel = $('assistantPanel');
  const chatView = $('chatView');
  const voiceView = $('voiceView');
  const backHeaderBtn = $('voiceBackHeaderBtn');
  if (!panel || !chatView || !voiceView) return;

  const unsentDraft = !voiceSession.submitted
    ? `${voiceSession.finalTranscript || ''} ${voiceSession.interimTranscript || ''}`.replace(/\s+/g, ' ').trim()
    : '';

  stopAllVoiceAndAudio();
  voiceSession.viewActive = false;
  voiceSession.state = 'idle';
  panel.dataset.view = 'chat';
  panel.dataset.voice = 'idle';
  voiceView.dataset.voiceState = 'idle';
  const mascot = $('voiceMascot');
  if (mascot) mascot.dataset.mascotState = 'idle';
  const thinkingDots = $('voiceThinkingDots');
  if (thinkingDots) thinkingDots.hidden = true;
  voiceView.hidden = true;
  chatView.hidden = false;
  if (backHeaderBtn) backHeaderBtn.hidden = true;

  setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
  restoreChatScrollPosition();

  const input = $('chatInput');
  if (preserveDraft && unsentDraft && input && !input.value.trim()) {
    input.value = unsentDraft;
  }
  if (focusInput && input) {
    input.focus();
  }
}

function setupVoiceInput() {
  checkVietnamesePack();
  const voiceBtn = $('voiceBtn');
  voiceBtn?.addEventListener('click', () => enterVoiceMode());

  $('chatStopSpeakBtn')?.addEventListener('click', () => {
    stopChatAudio();
    setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
    announceAssistant('Đã dừng đọc');
  });

  $('voiceStopListenBtn')?.addEventListener('click', () => {
    stopAllVoiceAndAudio();
    renderVoiceView('idle', { status: 'Đã dừng nghe' });
  });

  $('voiceStopSpeakBtn')?.addEventListener('click', () => {
    stopChatAudio();
    renderVoiceView('done', {
      status: 'Đã dừng đọc',
      prompt: voiceSession.lastTranscript,
      reply: voiceSession.lastReply,
      action: voiceSession.lastAction,
      draft: voiceSession.lastDraft,
    });
  });

  $('voiceContinueBtn')?.addEventListener('click', () => {
    stopChatAudio();
    startVoiceListening();
  });

  $('voiceRetryBtn')?.addEventListener('click', () => {
    stopChatAudio();
    if (voiceSession.errorContext === 'install-vi') {
      installVietnamesePack();
      return;
    }
    if (voiceSession.errorContext === 'tts' && voiceSession.lastReply) {
      voiceSession.id += 1;
      speakVoiceReply(voiceSession.id, voiceSession.lastTranscript, voiceSession.lastReply, voiceSession.lastAction, voiceSession.lastDraft, voiceSession.lastTtsText, true);
      return;
    }
    if (voiceSession.errorContext === 'chat' && voiceSession.lastTranscript) {
      voiceSession.id += 1;
      voiceSession.submitted = false;
      submitVoiceTranscript(voiceSession.id, voiceSession.lastTranscript, false, false);
      return;
    }
    startVoiceListening();
  });

  $('voiceLocalBtn')?.addEventListener('click', () => {
    rememberVoiceEngine(true);
    startVoiceListening();
  });

  $('newChatBtn')?.addEventListener('click', () => startNewChatSession());
  syncTtsSpeedButton();
  $('voiceSpeedBtn')?.addEventListener('click', () => {
    const idx = TTS_SPEED_OPTIONS.indexOf(state.ttsRate);
    state.ttsRate = TTS_SPEED_OPTIONS[(idx + 1) % TTS_SPEED_OPTIONS.length];
    try { window.localStorage?.setItem('energyos_tts_rate', String(state.ttsRate)); } catch (_) { /* ignore */ }
    syncTtsSpeedButton();
    if (remoteTtsAudio) applyAudioPlaybackRate(remoteTtsAudio, state.ttsRate);
    announceAssistant(`Tốc độ đọc ${formatTtsRateLabel(state.ttsRate)}`);
  });

  $('voiceKeyboardBtn')?.addEventListener('click', () => exitVoiceMode({ focusInput: true, preserveDraft: true }));
  $('voiceBackHeaderBtn')?.addEventListener('click', () => exitVoiceMode({ focusInput: false }));

  document.querySelectorAll('[data-voice-action="back-to-chat"]').forEach(btn => {
    btn.addEventListener('click', () => exitVoiceMode({ focusInput: false }));
  });
  document.querySelectorAll('[data-voice-action="cancel-listen"]').forEach(btn => {
    btn.addEventListener('click', () => {
      stopAllVoiceAndAudio();
      renderVoiceView('idle', { status: 'Đã dừng nghe' });
    });
  });
}
function currentDevice() { return $('deviceSelect').value; }
function currentRows() { const id = currentDevice(); return id ? state.measurements.filter(row => row.device_id === id) : state.measurements; }
function updateUnreadBadge(count) { const badge = $('alertCount'); state.unreadCount = Math.max(0, Number(count) || 0); badge.textContent = state.unreadCount; badge.hidden = state.unreadCount === 0; badge.setAttribute('aria-label', `${state.unreadCount} cảnh báo chưa đọc`); }

function mergeAlerts(items, preserveLocalReads = false) {
  const byId = new Map(state.alerts.map(alert => [alert.alert_id, alert]));
  (items || []).forEach(alert => { const existing = byId.get(alert.alert_id); const merged = { ...existing, ...alert }; if (preserveLocalReads && existing?.read) merged.read = true; byId.set(alert.alert_id, merged); });
  state.alerts = [...byId.values()].sort((a, b) => Number(b.id || 0) - Number(a.id || 0));
  state.alertCursor = state.alerts.length ? state.alerts.at(-1).id : null;
}

async function loadLatestAlerts(reset = false) {
  if (state.alertsLoading) return;
  state.alertsLoading = true;
  const readVersionAtRequest = state.alertReadVersion;
  try {
    const page = await fetch('/api/alerts?limit=20').then(response => { if (!response.ok) throw new Error('Không thể tải cảnh báo'); return response.json(); });
    if (reset) { state.alerts = []; state.alertCursor = null; }
    if (!page.items?.length && Number(page.unread_count) === 0) { state.alerts = []; state.alertCursor = null; state.alertsHasMore = false; }
    const staleReadResponse = readVersionAtRequest !== state.alertReadVersion;
    mergeAlerts(page.items, staleReadResponse);
    notifyTrip(page.items).catch(()=>{});
    state.alertsInitialized = true;
    if (reset) state.alertsHasMore = Boolean(page.has_more);
    else if (!state.alertsHasMore && page.has_more) state.alertsHasMore = !state.alerts.some(alert => Number(alert.id) === Number(page.next_before_id));
    if (!staleReadResponse) updateUnreadBadge(page.unread_count);
  } finally {
    state.alertsLoading = false;
  }
}

async function loadMoreAlerts() {
  if (state.alertsLoading || !state.alertsHasMore || state.alertCursor == null) return;
  state.alertsLoading = true;
  const readVersionAtRequest = state.alertReadVersion;
  const button = $('loadMoreAlerts');
  button.disabled = true;
  try {
    const page = await fetch(`/api/alerts?limit=20&before_id=${encodeURIComponent(state.alertCursor)}`).then(response => { if (!response.ok) throw new Error('Không thể tải thêm cảnh báo'); return response.json(); });
    const beforeLength = state.alerts.length;
    const staleReadResponse = readVersionAtRequest !== state.alertReadVersion;
    mergeAlerts(page.items, staleReadResponse);
    notifyTrip(page.items).catch(()=>{});
    state.alertsHasMore = Boolean(page.has_more);
    state.alertsInitialized = true;
    if (!staleReadResponse) updateUnreadBadge(page.unread_count);
    if (state.alerts.length === beforeLength && page.has_more) state.alertsHasMore = false;
    renderAlerts();
  } catch (error) {
    toast(error.message);
  } finally {
    state.alertsLoading = false;
    button.disabled = false;
  }
}

async function markAllAlertsRead() {
  if (state.unreadCount === 0) return;
  try {
    const response = await fetch('/api/alerts/read-all', { method: 'POST' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Không thể đánh dấu cảnh báo');
    state.alerts.forEach(alert => { alert.read = true; });
    state.alertReadVersion += 1;
    updateUnreadBadge(data.unread_count);
    renderAlerts();
    toast('Đã đánh dấu toàn bộ cảnh báo là đã xem.');
  } catch (error) {
    toast(error.message);
  }
}

async function clearAlertLog() {
  if (!window.confirm('Xóa toàn bộ lịch sử cảnh báo? Thao tác này không xóa mẫu đo, tiền điện hoặc trạng thái relay.')) return;
  try {
    const response = await fetch('/api/alerts/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: 'CLEAR_ALERTS' }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Không thể xóa lịch sử cảnh báo');
    state.alerts = []; state.alertCursor = null; state.alertsHasMore = false; state.alertsInitialized = true; state.alertReadVersion += 1;
    updateUnreadBadge(0); renderAlerts();
    toast(`Đã xóa ${data.alerts || 0} cảnh báo khỏi lịch sử.`);
  } catch (error) {
    toast(error.message);
  }
}

const chartState = { powerPoints: [], powerHoverIndex: -1, dailyBars: [], dailyHoverIndex: -1 };

function cssVar(name, fallback = '') {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function setMetricText(id, value) {
  const node = $(id);
  if (!node) return;
  const next = String(value);
  const prev = node.textContent;
  node.textContent = next;
  if (prev && prev !== '—' && prev !== next) {
    node.classList.remove('value-updated');
    void node.offsetWidth;
    node.classList.add('value-updated');
  }
}

function resizeCanvas(canvas, cssHeight) {
  const ratio = window.devicePixelRatio || 1;
  const width = Math.max(canvas.clientWidth || 300, 260);
  canvas.width = width * ratio; canvas.height = cssHeight * ratio;
  const ctx = canvas.getContext('2d'); ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  return { ctx, width, height: cssHeight };
}

function drawSparkline(rows) {
  const canvas = $('sparkline'), { ctx, width, height } = resizeCanvas(canvas, 58);
  ctx.clearRect(0, 0, width, height); const values = rows.slice(-30).map(row => Number(row.power_w) || 0);
  if (!values.length) return;
  const stroke = cssVar('--chart-power', '#c3aaff');
  const fillTop = cssVar('--chart-power-fill', 'rgba(195,170,255,0.28)');
  const fillEnd = cssVar('--chart-power-fade', 'rgba(130,173,255,0)');
  const max = Math.max(1, ...values), min = Math.min(0, ...values), range = max - min || 1;
  const points = values.map((v, i) => [i * (width - 6) / Math.max(1, values.length - 1) + 3, height - 5 - ((v - min) / range) * (height - 11)]);
  const fill = ctx.createLinearGradient(0, 0, 0, height); fill.addColorStop(0, fillTop); fill.addColorStop(1, fillEnd);
  ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.lineTo(width - 3, height); ctx.lineTo(3, height); ctx.closePath(); ctx.fillStyle = fill; ctx.fill();
  ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.strokeStyle = stroke; ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.stroke();
}

let recentPower = true;
$('powerWindow').addEventListener('click', () => {
  recentPower = !recentPower;
  setText('powerWindow', recentPower ? 'Xem toàn bộ' : 'Xem 20 mẫu cuối');
  $('chartTooltip').hidden = true;
  drawPowerChart(currentRows(), -1);
});

function drawPowerChart(rows, hoverIndex = chartState.powerHoverIndex) {
  // One line must represent one device, even in the combined dashboard.
  const latest = rows.slice().reverse().find(r => !r.simulation && !r.device_id?.includes('-sim-')) || rows.at(-1);
  rows = rows.filter(r => r.device_id === latest?.device_id && r.power_w != null && Number.isFinite(Number(r.power_w)));
  if (recentPower) rows = rows.slice(-20);
  setText('chartRange', rows.length + ' mẫu gần nhất');
  setText('chartDataLabel', 'Chưa có dữ liệu');
  const wrap = $('chart').parentElement; wrap.classList.toggle('empty', !rows.length); const canvas = $('chart');
  const { ctx, width, height } = resizeCanvas(canvas, window.innerWidth < 650 ? 230 : 300); ctx.clearRect(0, 0, width, height);
  const gridColor = cssVar('--chart-grid', 'rgba(195,170,255,0.12)');
  const axisColor = cssVar('--chart-axis', '#9b92bd');
  const limitColor = cssVar('--chart-limit', 'rgba(241,191,112,0.72)');
  const lineColor = cssVar('--chart-power', '#c3aaff');
  const fillTop = cssVar('--chart-power-fill', 'rgba(195,170,255,0.28)');
  const fillEnd = cssVar('--chart-power-fade', 'rgba(130,173,255,0)');
  const cursorColor = cssVar('--chart-cursor', 'rgba(216,200,255,0.48)');

  const pad = { left: 46, right: 14, top: 16, bottom: 30 }; const values = rows.map(row => Number(row.power_w) || 0); const peak = Math.max(0, ...values);
  const low = Math.min(...values);
  const span = Math.max(0.4, peak - low, peak * 0.05);
  const min = low > span && peak > low ? Math.max(0, Math.floor((low - span * 0.15) * 10) / 10) : 0;
  const rawStep = Math.max(0.1, (peak - min) * 1.12 / 4);
  const unit = 10 ** Math.floor(Math.log10(rawStep));
  const step = Math.ceil(rawStep / unit * 2) * unit / 2;
  const max = min + 4 * step;
  const yRatio = value => (max - value) / (max - min);
  const chartW = width - pad.left - pad.right; const chartH = height - pad.top - pad.bottom;
  ctx.font = '10.5px "DM Mono", monospace'; ctx.lineWidth = 1; ctx.strokeStyle = gridColor; ctx.fillStyle = axisColor;
  for (let i = 0; i <= 4; i++) { const y = pad.top + chartH * i / 4; ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(width - pad.right, y); ctx.stroke(); ctx.fillText(`${Number((max - step * i).toFixed(2))}`, 3, y + 4); }
  const savedLimit=limitReport().limit_w;
  $('powerLimit').hidden = !(min <= savedLimit && max >= savedLimit);
  if (min <= savedLimit && max >= savedLimit) { const limitY = pad.top + chartH * yRatio(savedLimit); ctx.setLineDash([5, 4]); ctx.strokeStyle = limitColor; ctx.beginPath(); ctx.moveTo(pad.left, limitY); ctx.lineTo(width - pad.right, limitY); ctx.stroke(); ctx.setLineDash([]); }
  chartState.powerPoints = [];
  if (!values.length) return;

  const points = values.map((value, i) => [pad.left + i * chartW / Math.max(1, values.length - 1), pad.top + chartH * yRatio(value)]);
  chartState.powerPoints = points.map(([x, y], i) => ({ x, y, row: rows[i] }));

  if (points.length === 1) { ctx.fillStyle = lineColor; ctx.beginPath(); ctx.arc(...points[0], 3, 0, Math.PI * 2); ctx.fill(); }
  const gradient = ctx.createLinearGradient(0, pad.top, 0, pad.top + chartH); gradient.addColorStop(0, fillTop); gradient.addColorStop(1, fillEnd);
  ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.lineTo(points.at(-1)[0], pad.top + chartH); ctx.lineTo(points[0][0], pad.top + chartH); ctx.closePath(); ctx.fillStyle = gradient; ctx.fill();
  ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.strokeStyle = lineColor; ctx.lineWidth = 2.2; ctx.lineJoin = 'round'; ctx.stroke();

  if (hoverIndex >= 0 && hoverIndex < chartState.powerPoints.length) {
    const pt = chartState.powerPoints[hoverIndex];
    ctx.save();
    ctx.strokeStyle = cursorColor;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(pt.x, pad.top); ctx.lineTo(pt.x, pad.top + chartH); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = fillTop;
    ctx.beginPath(); ctx.arc(pt.x, pt.y, 8, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = lineColor;
    ctx.beginPath(); ctx.arc(pt.x, pt.y, 4, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  const labels = [rows[0], rows[Math.floor(rows.length / 2)], rows.at(-1)];
  labels.forEach((row, i) => {
    const x = pad.left + (width - pad.left - pad.right) * i / 2;
    ctx.fillStyle = axisColor;
    ctx.textAlign = i === 0 ? 'left' : i === 2 ? 'right' : 'center';
    ctx.fillText(timeFmt(row.measured_at || row.received_at), x, height - 8);
  });
  ctx.textAlign = 'left';
  setText('chartDataLabel', `${latest.device_id} · ${+min.toFixed(2)}–${+max.toFixed(2)} W · cập nhật ${timeFmt(rows.at(-1).received_at)}`); setText('chartRange', `${rows.length} mẫu gần nhất`);
}

function drawDailyChart(rows, hoverIndex = chartState.dailyHoverIndex) {
  const canvas = $('dailyChart'), { ctx, width, height } = resizeCanvas(canvas, window.innerWidth < 650 ? 195 : 220); ctx.clearRect(0, 0, width, height);
  const axisColor = cssVar('--chart-axis', '#9b92bd');
  const barTop = cssVar('--chart-bar-top', '#f1bf70');
  const barBottom = cssVar('--chart-bar-bottom', 'rgba(241,191,112,0.24)');
  const accent = cssVar('--chart-power', '#c3aaff');

  chartState.dailyBars = [];
  if (!rows.length) { ctx.fillStyle = axisColor; ctx.font = '12px Manrope, sans-serif'; ctx.fillText('Chưa có dữ liệu ngày', 12, 45); $('dailySummary').innerHTML = '<strong>—</strong><span>Tổng 7 ngày gần nhất</span>'; setText('todayEnergy', '— kWh'); return; }
  const max = Math.max(0.001, ...rows.map(row => Number(row.energy_kwh) || 0)); const chartH = height - 42; const slot = width / rows.length;
  rows.forEach((row, i) => {
    const value = Number(row.energy_kwh) || 0; const barH = Math.max(4, value / max * chartH);
    const x = i * slot + slot * .22; const w = slot * .56; const y = chartH - barH + 14;
    const active = i === hoverIndex;
    const grad = ctx.createLinearGradient(0, y, 0, chartH + 14);
    grad.addColorStop(0, active ? accent : barTop);
    grad.addColorStop(1, active ? 'rgba(195,170,255,0.28)' : barBottom);
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.roundRect(x, y, w, barH, [6, 6, 2, 2]); ctx.fill();
    chartState.dailyBars.push({ x, y, w, h: barH, row });
    ctx.fillStyle = active ? cssVar('--ink', '#f4f0ff') : axisColor;
    ctx.font = '10px "DM Mono", monospace'; ctx.textAlign = 'center';
    ctx.fillText(row.day.slice(5), x + w / 2, height - 8);
  });
  ctx.textAlign = 'left';
  const total = rows.reduce((sum, row) => sum + (Number(row.energy_kwh) || 0), 0);
  $('dailySummary').innerHTML = `<strong>${fmt(total, 3)} kWh</strong><span>Tổng ${rows.length} ngày gần nhất</span>`;
  setMetricText('todayEnergy', `${fmt(rows.at(-1)?.energy_kwh, 3)} kWh`);
}

function setupChartInteractions() {
  const powerCanvas = $('chart');
  const powerTip = $('chartTooltip');
  if (powerCanvas && powerTip) {
    const showPowerAt = (clientX) => {
      if (!chartState.powerPoints.length) return;
      const rect = powerCanvas.getBoundingClientRect();
      const relX = clientX - rect.left;
      let nearestIdx = 0; let best = Infinity;
      chartState.powerPoints.forEach((pt, idx) => {
        const dist = Math.abs(pt.x - relX);
        if (dist < best) { best = dist; nearestIdx = idx; }
      });
      const pt = chartState.powerPoints[nearestIdx];
      chartState.powerHoverIndex = nearestIdx;
      drawPowerChart(currentRows(), nearestIdx);
      powerTip.innerHTML = `<strong>${fmt(pt.row.power_w, 1)} W</strong><span>${fmt(pt.row.voltage_v, 1)} V · ${fmt(pt.row.current_a, 2)} A · PF ${fmt(pt.row.pf, 2)}</span><span>${dateFmt(pt.row.measured_at || pt.row.received_at)}</span>`;
      powerTip.hidden = false;
      const tipW = powerTip.offsetWidth || 150;
      const left = Math.max(8, Math.min(rect.width - tipW - 8, pt.x - tipW / 2));
      const top = Math.max(8, pt.y - 68);
      powerTip.style.transform = `translate(${left}px, ${top}px)`;
    };
    powerCanvas.addEventListener('pointermove', e => showPowerAt(e.clientX));
    powerCanvas.addEventListener('click', e => showPowerAt(e.clientX));
    powerCanvas.addEventListener('pointerleave', () => {
      chartState.powerHoverIndex = -1;
      powerTip.hidden = true;
      drawPowerChart(currentRows(), -1);
    });
  }

  const dailyCanvas = $('dailyChart');
  const dailyTip = $('dailyTooltip');
  if (dailyCanvas && dailyTip) {
    const showDailyAt = (clientX) => {
      if (!chartState.dailyBars.length) return;
      const rect = dailyCanvas.getBoundingClientRect();
      const relX = clientX - rect.left;
      let idx = chartState.dailyBars.findIndex(bar => relX >= bar.x - 8 && relX <= bar.x + bar.w + 8);
      if (idx < 0) {
        let best = Infinity;
        chartState.dailyBars.forEach((bar, i) => {
          const d = Math.abs((bar.x + bar.w / 2) - relX);
          if (d < best) { best = d; idx = i; }
        });
      }
      const bar = chartState.dailyBars[idx];
      chartState.dailyHoverIndex = idx;
      drawDailyChart(state.daily, idx);
      dailyTip.innerHTML = `<strong>${fmt(bar.row.energy_kwh, 3)} kWh</strong><span>Ngày ${esc(bar.row.day)}</span>`;
      dailyTip.hidden = false;
      const tipW = dailyTip.offsetWidth || 130;
      const left = Math.max(6, Math.min(rect.width - tipW - 6, bar.x + bar.w / 2 - tipW / 2));
      const top = Math.max(6, bar.y - 50);
      dailyTip.style.transform = `translate(${left}px, ${top}px)`;
    };
    dailyCanvas.addEventListener('pointermove', e => showDailyAt(e.clientX));
    dailyCanvas.addEventListener('click', e => showDailyAt(e.clientX));
    dailyCanvas.addEventListener('pointerleave', () => {
      chartState.dailyHoverIndex = -1;
      dailyTip.hidden = true;
      drawDailyChart(state.daily, -1);
    });
  }
}

function updateConnection(latest, devices) {
  const badge = $('connectionBadge'), dot = badge.querySelector('.status-dot');
  const sbDot = $('sidebarStatusDot');
  badge.classList.remove('live', 'warning', 'stale'); dot.classList.remove('live', 'warning', 'danger');
  sbDot?.classList.remove('live', 'warning', 'danger');
  if (!latest) {
    badge.classList.add('stale'); dot.classList.add('danger');
    sbDot?.classList.add('warning');
    setText('connectionText', 'Offline · Chưa có dữ liệu');
    setText('sidebarStatusTitle', 'Chế độ chờ dữ liệu');
    setText('sidebarStatusSub', 'Chưa nhận mẫu từ ESP32');
    setText('controlConnection', 'Offline / chưa xác nhận');
    return;
  }
  const age = Math.max(0, (Date.now() - new Date(latest.received_at).getTime()) / 1000);
  const backfill = Boolean(latest.is_backfill);
  const live = age < 30 && !backfill;
  badge.classList.add(live ? 'live' : 'warning');
  dot.classList.add(live ? 'live' : 'warning');
  sbDot?.classList.add(live ? 'live' : 'warning');
  setText('connectionText', live ? 'Đang kết nối' : backfill ? 'Dữ liệu gửi bù' : 'Offline · Chậm cập nhật');
  setText('sidebarStatusTitle', live ? 'ESP32 Online' : 'Chế độ mô phỏng / Offline');
  setText('sidebarStatusSub', live ? `Cập nhật lúc ${timeFmt(latest.received_at)}` : `Gần nhất ${dateFmt(latest.received_at)}`);
  setText('freshness', `${backfill ? 'Mẫu lịch sử' : 'Cập nhật'} ${dateFmt(latest.received_at)}`);
  const device = (devices || []).find(item => item.device_id === latest.device_id); let deviceState = {};
  try { deviceState = JSON.parse(device?.last_state_json || '{}'); } catch (_) { /* keep empty */ }
  setText('controlConnection', live ? `MQTT Online · cập nhật ${timeFmt(latest.received_at)}` : `Offline · gần nhất ${dateFmt(latest.received_at)}`);
  setText('relayConnection', deviceState.connection || (live ? 'MQTT đang hoạt động' : 'Offline / dữ liệu lịch sử'));
}

function updateConfirmedRelayBadge(relayOn, known = true) {
  const badge = $('manualRelayBadge');
  if (!badge) return;
  badge.classList.remove('on', 'off');
  if (!known) {
    badge.textContent = 'Chưa xác nhận';
    return;
  }
  badge.textContent = relayOn ? 'ON · Đang cấp tải' : 'OFF · Đã ngắt tải';
  badge.classList.add(relayOn ? 'on' : 'off');
}

function renderSummary() {
  const latest = state.summary?.latest; const rows = currentRows(); const last = latest && (!currentDevice() || latest.device_id === currentDevice()) ? latest : rows.at(-1);
  if (!last) {
    ['voltage','current','power','energy','pf','relay'].forEach(id => setText(id, '—'));
    setText('powerCaption', 'Chưa có mẫu đo'); setText('relayDetail', 'Chưa xác nhận'); setText('freshness', 'Chưa nhận dữ liệu');
    setText('relayMini', 'Relay —'); $('relayMini').classList.remove('off');
    updateConfirmedRelayBadge(false, false);
    drawSparkline(rows); drawPowerChart(rows); updateConnection(null, state.summary?.devices);
    return;
  }
  setMetricText('voltage', fmt(last.voltage_v, 1)); setMetricText('current', fmt(last.current_a, 2));
  setMetricText('power', fmt(last.power_w, 1)); setMetricText('energy', fmt(last.energy_kwh, 3)); setMetricText('pf', fmt(last.pf, 2));
  const device = (state.summary?.devices || []).find(item => item.device_id === last.device_id);
  let liveState = null;
  try { liveState = JSON.parse(device?.last_state_json || 'null'); } catch (_) { /* use measurement */ }
  const stateIsNewer = liveState && device?.last_received_at && new Date(device.last_received_at) > new Date(last.received_at);
  const relayOn = stateIsNewer ? Boolean(liveState.relay_on) : Boolean(last.relay_on);

  setMetricText('relay', relayOn ? 'ON' : 'OFF'); setText('relayDetail', relayOn ? 'Đang cấp tải (đã xác nhận)' : 'Đã ngắt tải (đã xác nhận)');
  setText('relayMini', `Relay ${relayOn ? 'ON' : 'OFF'}`); $('relayMini').classList.toggle('off', !relayOn);
  $('relayIcon').textContent = relayOn ? 'ON' : 'OFF';
  $('relayIcon').classList.toggle('green', relayOn); $('relayIcon').classList.toggle('red', !relayOn); $('relayIcon').classList.remove('violet');
  $('relayDot').classList.toggle('live', relayOn);
  updateConfirmedRelayBadge(relayOn, true);

  $('voltageBar').style.width = `${Math.min(100, Math.max(0, Number(last.voltage_v || 0) / 250 * 100))}%`;
  $('currentBar').style.width = `${Math.min(100, Math.max(0, Number(last.current_a || 0) / 16 * 100))}%`;
  setText('pfCaption', Number(last.pf) >= .9 ? 'Hiệu suất tốt' : Number(last.pf) >= .7 ? 'Cần theo dõi' : 'PF thấp');
  const dots = [...document.querySelectorAll('.pf-dots i')];
  dots.forEach((dot, i) => dot.classList.toggle('on', i < Math.round(Math.min(1, Number(last.pf || 0)) * dots.length)));
  setText('powerCaption', last.is_backfill ? 'Mẫu gửi bù · không realtime' : `Mẫu ${last.sequence_no || '—'} · ${dateFmt(last.measured_at || last.received_at)}`);
  drawSparkline(rows); drawPowerChart(rows); updateConnection(last, state.summary.devices);
  const previous = rows.at(-2); const delta = previous ? Number(last.power_w) - Number(previous.power_w) : 0;
  setText('powerTrend', previous ? `${delta >= 0 ? '↑' : '↓'} ${Math.abs(delta).toFixed(0)} W` : '—');
  $('powerTrend').className = `trend ${delta > 2 ? 'up' : delta < -2 ? 'down' : 'neutral'}`;
}

let limitEdit = false, limitPending = null;
function limitReport() {
  const device = state.summary?.devices?.find(d => d.device_id === 'esp32-meter-02');
  if (controlDevice() !== 'esp32-meter-02') return {};
  try { return JSON.parse(device?.last_state_json || '{}') || {}; } catch { return {}; }
}
let resettingTrip = false;
function renderTrip() {
  const d = limitReport();
  const btn = $('resetTrip');
  $('tripPanel').hidden = !d.auto_trip_latched && !resettingTrip;
  const fresh = Math.abs(Date.now()-Date.parse(d.created_at)) < 20000;
  const ready = fresh && d.auto_trip_latched && d.reset_supported && d.reset_ready &&
    d.trip_id && d.relay_on === false && state.summary?.web_control_enabled;
  btn.disabled = !ready || resettingTrip || !!state.pendingCommand || !!limitPending;
  setText('tripStatus', resettingTrip ? 'Đang chờ ESP32 xác nhận…' :
    !d.reset_supported ? 'Relay đã khóa. Cần nạp firmware ESP32 mới để đặt lại trên web.' :
    !fresh ? 'Chờ ESP32 cập nhật trạng thái.' :
    !d.reset_ready ? 'Chờ PZEM xác nhận tải đã tắt (0 W và 0 A).' :
    'Đã khóa do quá tải. Kiểm tra nguyên nhân trước khi đặt lại. Relay sẽ giữ OFF và ngưỡng vẫn là '+d.limit_w+' W.');
  syncManualControlButtons();
}
$('resetTrip').onclick = async () => {
  const d = limitReport(), device = controlDevice();
  if (resettingTrip || $('resetTrip').disabled || !d.trip_id || !device) return;
  if (!controlKey) return openControlDialog();
  resettingTrip = true;
  renderTrip();
  try {
    const res = await controlFetch('/api/commands/'+encodeURIComponent(device), {
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'RESET_PROTECTION',trip_id:d.trip_id})
    });
    const sent = await res.json();
    if (!res.ok || !sent.command_id) throw Error(sent.detail || 'Không gửi được yêu cầu đặt lại.');
    for(let i=0;i<12;i++){
      await new Promise(resolve=>setTimeout(resolve,900));
      const response=await fetch('/api/commands/'+encodeURIComponent(sent.command_id)+'?device_id='+encodeURIComponent(device),{cache:'no-store'});
      if (!response.ok) continue;
      const ack=await response.json();
      if (!ack.acked || ack.command_id!==sent.command_id || ack.device_id!==device) continue;
      if (!ack.accepted || ack.relay_on!==false || ack.reason!=='reset_off')
        throw Error('ESP32 chưa xác nhận đặt lại. Kiểm tra trạng thái tải.');
      const message='Đã đặt lại bảo vệ. Relay vẫn OFF.';
      setCommandFeedback('success',message);
      toast(message);
      return;
    }
    throw Error('Chưa nhận được xác nhận đặt lại từ ESP32.');
  } catch(e) {
    toast(e.message);
  } finally {
    await refresh();
    resettingTrip=false;
    renderTrip();
  }
};
const applianceButtons = Array.from(document.querySelectorAll('[data-appliance]'));
const applianceNames = Object.fromEntries(applianceButtons.map(b=>[b.dataset.appliance,b.textContent]));
let applianceChoice='', profilePending=false, seenChoice='';
function renderAppliance(){
  const d=limitReport(), input=$('ratedWatts');
  const online=Math.abs(Date.now()-Date.parse(d.created_at))<35000;
  const supported=online && d.profiles && d.auto_limit && state.summary?.web_control_enabled;
  const editable=supported && d.relay_on===false && !d.auto_trip_latched && !profilePending && !limitPending;
  if (seenChoice!==d.selected_kind) {
    seenChoice=d.selected_kind;
    applianceChoice=d.selected_kind || '';
    input.value=d.selected_w || '';
  }
  for(const b of applianceButtons){
    b.setAttribute('aria-pressed',String(b.dataset.appliance===applianceChoice));
    b.disabled=profilePending;
  }
  input.disabled=!applianceChoice || profilePending;
  const watts=Number(input.value);
  const valid=Number.isInteger(watts) && watts>0 && watts+50<=Math.min(d.hard_w||2500,2500);
  $('applyAppliance').disabled=!editable || !valid || !applianceChoice;
  $('clearAppliance').hidden=!d.selected_kind || d.relay_on;
  $('clearAppliance').disabled=!editable;
  setText('appliancePreview',!applianceChoice ? 'Chọn thiết bị và nhập công suất đầu vào tối đa.' :
    !valid ? 'Nhập số W nguyên dương sao cho cộng 50 W vẫn trong giới hạn firmware.' :
    applianceNames[applianceChoice]+' · '+watts+' + 50 = '+(watts+50)+' W');
  setText('applyAppliance',valid && applianceChoice ? 'Áp dụng '+(watts+50)+' W' : 'Áp dụng');
  setText('applianceStatus',profilePending ? 'Đang chờ xác nhận…' :
    !online ? 'Chờ ổ ESP32 kết nối.' : !d.profiles ? 'Cần nạp firmware hỗ trợ tải gia dụng.' :
    !d.auto_limit ? 'Bật tự động theo tải trước khi áp dụng.' :
    d.auto_trip_latched ? 'Relay đang khóa bảo vệ.' :
    d.selected_kind ? applianceNames[d.selected_kind]+' · '+(d.relay_on ?
       (d.learning?'Đang chờ 3 mẫu ổn định để lưu trên ESP32.':'Đã lưu mẫu. Tắt relay để kết thúc phiên.') :
       'Đã chọn, relay OFF. Lựa chọn hết hạn sau 2 phút nếu chưa bật.') :
    d.relay_on ? 'Tắt relay trước khi chọn tải khác.' :
    'Áp dụng không bật relay. ESP32 ưu tiên mẫu đã lưu khi tự nhận diện.');
}
for(const b of applianceButtons) b.onclick=()=>{
  applianceChoice=b.dataset.appliance;
  $('ratedWatts').value=limitReport().profiles?.[applianceChoice] || '';
  renderAppliance();
};
$('ratedWatts').oninput=renderAppliance;
async function applyProfile(profile,rated_w){
  if(profilePending || !limitReport().profiles) return;
  profilePending=true;renderAI();
  try{
    const res=await controlFetch('/api/commands/esp32-meter-02',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'SET_PROFILE',profile,rated_w})});
    const sent=await res.json();
    if(!res.ok || !sent.command_id) throw Error(sent.detail || 'Không thể lưu lựa chọn');
    for(let n=0;n<11;n++){
      await new Promise(resolve=>setTimeout(resolve,900));
      const response=await fetch('/api/commands/'+encodeURIComponent(sent.command_id)+'?device_id=esp32-meter-02',{cache:'no-store'});
      if(!response.ok) continue;
      const ack=await response.json();
      if(!ack.acked || ack.command_id!==sent.command_id || ack.device_id!=='esp32-meter-02') continue;
      if(!ack.accepted || ack.relay_on!==false) throw Error('ESP32 từ chối. Kiểm tra trạng thái relay.');
      toast(profile?'Đã chọn '+applianceNames[profile]+'. Relay vẫn OFF.':'Đã hủy lựa chọn.');
      return;
    }
    throw Error('Chưa nhận được xác nhận từ ESP32.');
  }catch(e){toast(e.message);}
  finally{await refresh();profilePending=false;renderAI();}
}
$('applyAppliance').onclick=()=>applyProfile(applianceChoice,Number($('ratedWatts').value));
$('clearAppliance').onclick=()=>applyProfile('',0);
async function readDemoCeiling(value) {
  const endpoint = '/api/demo/ceiling';
  const response = value === undefined
    ? await fetch(endpoint, {cache:'no-store'})
    : await fetch(endpoint + '?value=' + encodeURIComponent(value), {method:'POST'});
  if (!response.ok) throw Error('Không kết nối được với thiết bị mô phỏng.');
  const d = await response.json();
  setText('demoCeilingStatus', 'Trần ' + d.ceiling_w + ' W · Ngưỡng áp dụng ' + d.limit_w + ' W · ' +
    (d.tripped ? 'Relay OFF · Đã tự ngắt' : 'Relay ON') + ' · ' + d.over_count + '/10 mẫu vượt ngưỡng');
}
$('demoCeiling').onsubmit = async event => {
  event.preventDefault();
  try { await readDemoCeiling(Number($('demoCeilingWatts').value)); }
  catch (error) { setText('demoCeilingStatus', error.message); }
};
function renderAI() {
  const simSelected = currentDevice() === 'esp32-meter-sim-02';
  $('demoCeiling').hidden = !simSelected;
  if (simSelected) readDemoCeiling().catch(error => setText('demoCeilingStatus', error.message));

  renderAppliance();
  renderTrip();
  const info = state.aiInfo, f = info?.forecast;
  setText('loadGuess', info?.recognition || 'Đang chờ dữ liệu');
  setText('futureMonth', 'DỰ BÁO THÁNG ' + (f?.month || 'TỚI'));
  setText('futureEnergy', f?.kwh == null ? 'Chưa đủ dữ liệu' : fmt(f.kwh, 3)+' kWh · '+fmt(f.cost,0)+' đ');
  setText('futureCost', !f ? 'Đang chờ máy chủ' : f.kwh == null ?
    f.days+' ngày đủ dữ liệu trong 60 ngày qua. Cần ít nhất 7 ngày, có dữ liệu trong tuần gần nhất.' :
    (info.device_id === 'esp32-meter-sim-02' ? 'Dữ liệu mô phỏng · ' : '') +
    (f.avg_power_w == null ? '' : 'Công suất trung bình '+fmt(f.avg_power_w,1)+' W · ') +
    'Từ '+f.days+' ngày, theo đơn giá ở mục Ước tính tiền điện.');
  const d = limitReport(), range = $('limitRange'), number = $('limitNumber');
  const fresh = Math.abs(Date.now()-Date.parse(d.created_at)) < 45000;
  const supported = !!d.hard_w && !!d.limit_w;
  const enabled = fresh && supported && state.summary?.web_control_enabled;
  const auto=d.auto_limit===true;
  const modeSupported=typeof d.auto_limit==='boolean';
  if (limitPending && auto===limitPending.auto && (d.manual_w ?? d.limit_w)===limitPending.value && fresh) {
    limitPending = null; limitEdit = false; toast('ESP32 đã áp dụng ngưỡng.');
  } else if (limitPending && Date.now()>limitPending.until) {
    limitPending = null; toast('Chưa nhận được xác nhận từ ESP32.');
  }
  if (supported) {
    range.max = number.max = d.hard_w;
    if (!limitEdit) range.value = number.value = auto ? d.manual_w : d.limit_w;
  }
  const modeBtn=$('toggleAutoLimit');
  modeBtn.disabled=!!d.selected_kind || profilePending || !enabled || !modeSupported || !!limitPending || resettingTrip || !!d.auto_trip_latched || d.relay_on!==false;
  modeBtn.setAttribute('aria-pressed',String(auto));
  modeBtn.hidden = auto;
  modeBtn.textContent = 'Bật tự động theo tải';
  const levels=d.lamp_limit_w && d.fan_limit_w ?
    'Mức tham khảo: Đèn '+d.lamp_limit_w+' W · Quạt '+d.fan_limit_w+' W' : 'Chờ thông số từ firmware mới';
  const rfName=applianceNames[d.load_kind];
  const rfNote=d.rf_version && auto ? (rfName && fresh && d.relay_on && d.pzem_status==='ok'
    ? (d.rf_score ? 'AI dự đoán ' : 'Mẫu đã lưu · ')+rfName+' · '+d.limit_w+' W. '
    : 'Tự nhận diện 6 loại gia dụng. ')+'Ngưỡng tham khảo cộng 50 W, tối đa '+d.manual_w+' W. ' : '';
  setText('limitFieldLabel', auto ? 'Mức trần tự động' : 'Ngưỡng thủ công');
  setText('capHint', auto ? (!d.auto_cap_edit ? 'Cần nạp firmware mới để chỉnh mức trần ngay trong chế độ tự động.' :
    d.auto_cap_live ? 'Có thể lưu mức trần khi relay đang ON.' : 'Tắt relay trước khi lưu mức trần mới.') : '');
  const guide=auto ? rfNote + 'Tự động · '+levels+'. Khi chưa rõ tải dùng '+Math.min(d.manual_w,25)+' W.' :
    'Thủ công. Nếu bật tự động, ngưỡng sau nhận diện sẽ là '+levels+'.';
  setText('modeNote',d.selected_kind ? 'Ngưỡng theo tải đã chọn · '+d.limit_w+' W.' : !supported ? 'Chọn ổ thật và chờ kết nối.' : !modeSupported ? 'Cần nạp firmware nhận diện tải.' :
    guide + (d.relay_on || d.auto_trip_latched ? ' Chỉ đổi chế độ khi relay OFF và không bị khóa.' : ' Đổi tải khi relay OFF.'));
  range.disabled = number.disabled = !enabled || !!limitPending || (auto && (!d.auto_cap_edit || (d.relay_on !== false && !d.auto_cap_live) || d.auto_trip_latched || !!d.selected_kind));
  $('saveLimit').disabled = range.disabled || !number.value || !number.validity.valid || Number(number.value)===(auto ? d.manual_w : d.limit_w);
  setText('limitStatus', controlDevice() !== 'esp32-meter-02' ? 'Chọn ổ ESP32 thật để đặt ngưỡng.' :
    !supported ? 'Chờ ESP32 kết nối với firmware hỗ trợ đặt ngưỡng.' :
    !fresh ? 'Mất kết nối · Lần cuối '+d.limit_w+' W' :
    limitPending ? 'Chờ ESP32 xác nhận…' : d.auto_trip_latched ? 'Đã khóa relay · '+d.trip_reason :
    'Đang áp dụng '+d.limit_w+' W · '+d.over_count+'/10 mẫu vượt ngưỡng');
  setText('hardLimits', supported ? 'Giới hạn firmware '+d.hard_w+' W hoặc '+d.hard_a+' A. Vượt một trong hai sẽ ngắt ngay ở mẫu đo đó. Đây không phải định mức an toàn của toàn bộ ổ.' : '');
}
for (const id of ['limitRange','limitNumber']) $(id).addEventListener('input', e=>{
  limitEdit = true;
  if (id==='limitRange') $('limitNumber').value=e.target.value;
  else if (e.target.validity.valid) $('limitRange').value=e.target.value;
  renderAI();
});
$('saveLimit').onclick = ()=>saveMode(Number($('limitNumber').value),limitReport().auto_limit===true);
$('toggleAutoLimit').onclick = ()=>{
  const d=limitReport();
  if ($('toggleAutoLimit').disabled || typeof d.auto_limit!=='boolean') return;
  if (!d.auto_limit) saveMode(d.manual_w,true);
};
async function saveMode(value,auto){
  if (limitPending || !limitReport().hard_w || !Number.isInteger(value) || value<1 || value>limitReport().hard_w) return;
  limitPending={value,auto,until:Date.now()+20000}; renderAI();
  try {
    const res=await controlFetch('/api/commands/esp32-meter-02',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'SET_LIMIT',limit_w:value,auto_limit:auto})});
    if(!res.ok) throw Error((await res.json()).detail || 'Lưu ngưỡng thất bại');
    setTimeout(refresh,1200);
  } catch(e) {limitPending=null;renderAI();toast(e.message);}
};
let tripWorker;
if ('serviceWorker' in navigator && 'Notification' in window)
  tripWorker=navigator.serviceWorker.register('/static/trip-worker.js').catch(()=>null);
$('allowAlerts').onclick = async ()=>{
  try {
    if (await Notification.requestPermission()!=='granted') throw Error();
    setText('notifyHelp','Đã cho phép thông báo khi web đang mở.');
  } catch {setText('notifyHelp','Trình duyệt chưa cấp quyền. Trang vẫn hiển thị cảnh báo tự ngắt.');}
};
async function notifyTrip(items) {
  const trip=items?.find(a=>a.alert_type==='auto_trip' && a.device_id==='esp32-meter-02' && !a.historical);
  if (!trip || Math.abs(Date.now()-Date.parse(trip.created_at))>120000 || localStorage.getItem('lastTrip')===trip.alert_id) return;
  localStorage.setItem('lastTrip',trip.alert_id);
  toast('Ổ đã tự ngắt · '+trip.message);
  if (window.Notification?.permission!=='granted') return;
  const worker=await tripWorker;
  const opts={body:trip.message,tag:trip.alert_id,icon:'/static/cloud.png'};
  if(worker?.active) await worker.showNotification('EnergyOS · Đã tự ngắt',opts);
  else new Notification('EnergyOS · Đã tự ngắt',opts);
}

function renderAlerts() {
  const rows = state.filter === 'all' ? state.alerts : state.alerts.filter(alert => alert.alert_type === state.filter);
  updateUnreadBadge(state.unreadCount);
  const more = $('loadMoreAlerts'); if (more) { more.hidden = !state.alertsHasMore; more.disabled = state.alertsLoading; }
  const markAll = $('markAllAlertsRead'); if (markAll) markAll.disabled = state.unreadCount === 0;
  const clearLog = $('clearAlertLog'); if (clearLog) clearLog.disabled = state.alerts.length === 0 && state.unreadCount === 0;
  const body = $('alertsTable'); if (!rows.length) { body.innerHTML = '<div class="table-empty">Chưa có cảnh báo thuộc bộ lọc này.</div>'; return; }
  const typeMeta = {
    ai_anomaly: { label: 'Cảnh báo AI', icon: '✦', cls: 'ai' },
    threshold: { label: 'Vượt ngưỡng', icon: '▲', cls: 'threshold' },
    auto_trip: { label: 'Đã tự ngắt', icon: '⊘', cls: 'trip' },
  };
  body.innerHTML = `<div class="alert-row header"><span>Loại</span><span>Mức độ</span><span>Nội dung</span><span>Thời gian</span><span>Trạng thái</span><span>Thao tác</span></div>` + rows.map(alert => {
    const meta = typeMeta[alert.alert_type] || { label: 'Cảnh báo', icon: '!', cls: 'threshold' };
    const readClass = alert.read ? 'read' : 'unread';
    return `<div class="alert-row ${readClass}" data-alert-id="${esc(alert.alert_id)}"><span class="alert-type-badge ${meta.cls}"><span aria-hidden="true">${meta.icon}</span><span>${meta.label}</span></span><span class="alert-severity">${esc(alert.severity || 'warning')}</span><span class="alert-message">${!alert.read ? '<i class="unread-dot" aria-hidden="true"></i><span class="unread-tag">Mới</span>' : ''}<span>${esc(alert.message)}</span></span><span class="alert-time">${dateFmt(alert.measured_at || alert.created_at)}</span><span class="${alert.historical ? 'history-tag' : 'type-text'}">${alert.historical ? 'Lịch sử' : 'Đang theo dõi'}</span><button class="alert-open" data-alert-id="${esc(alert.alert_id)}" type="button">Chi tiết</button></div>`;
  }).join('');
  body.querySelectorAll('.alert-open').forEach(button => button.addEventListener('click', () => openAlert(button.dataset.alertId)));
  body.querySelectorAll('.alert-row[data-alert-id]').forEach(row => row.addEventListener('click', event => { if (!event.target.closest('.alert-open')) openAlert(row.dataset.alertId); }));
}

let lastAlertTrigger = null;
function showAlertModal(alert) {
  lastAlertTrigger = document.activeElement;
  setText('alertModalType', alert.alert_type === 'ai_anomaly' ? '✦ CẢNH BÁO AI' : alert.alert_type === 'auto_trip' ? '⊘ TỰ NGẮT' : '▲ VƯỢT NGƯỠNG');
  setText('alertModalTitle', alert.message || 'Chi tiết cảnh báo');
  setText('alertModalMessage', alert.read ? 'Cảnh báo này đã được đánh dấu đã đọc.' : '');
  setText('alertModalMeta', `${alert.severity || 'warning'} · ${dateFmt(alert.measured_at || alert.created_at)}${alert.historical ? ' · Lịch sử' : ''}`);
  $('alertModal').hidden = false;
  requestAnimationFrame(() => $('closeAlertModal')?.focus({ preventScroll: true }));
}

function closeAlertModal() {
  $('alertModal').hidden = true;
  if (lastAlertTrigger && typeof lastAlertTrigger.focus === 'function') {
    lastAlertTrigger.focus({ preventScroll: true });
    lastAlertTrigger = null;
  }
}

async function openAlert(alertId) {
  const alert = state.alerts.find(item => item.alert_id === alertId);
  if (!alert) return;
  if (!alert.read) {
    try {
      const response = await fetch(`/api/alerts/${encodeURIComponent(alertId)}/read`, { method: 'POST' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Không thể lưu trạng thái đã đọc');
      alert.read = true;
      state.alertReadVersion += 1;
      updateUnreadBadge(data.unread_count);
      renderAlerts();
    } catch (error) {
      toast(error.message);
      return;
    }
  }
  showAlertModal(alert);
}

function formatIsoDateVn(isoDate) {
  const m = String(isoDate || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—';
}

function syncCostRangeTrigger() {
  const trigger = $('costRangeTrigger');
  if (!trigger) return;
  const valEl = trigger.querySelector('.lg-picker-value');
  if (state.rangeStart && state.rangeEnd) {
    const label = state.rangeStart === state.rangeEnd
      ? formatIsoDateVn(state.rangeStart)
      : `${formatIsoDateVn(state.rangeStart)} – ${formatIsoDateVn(state.rangeEnd)}`;
    if (valEl) valEl.textContent = label;
    trigger.classList.remove('is-placeholder');
    trigger.setAttribute('aria-label', `Khoảng ngày ước tính tiền điện: ${label}`);
  } else {
    if (valEl) valEl.textContent = 'Chọn khoảng ngày';
    trigger.classList.add('is-placeholder');
  }
}

function renderSelectedDayFocus(days) {
  const picked = (days || []).find(d => d.day === state.selectedDayKey) || (days || []).at(-1) || null;
  if (picked) state.selectedDayKey = picked.day;
  setText('selectedDayLabel', picked?.day ? formatIsoDateVn(picked.day) : '—');
  setMetricText('selectedDayEnergy', picked ? `${fmt(picked.energy_kwh, 3)} kWh` : 'Chưa có dữ liệu');
  setMetricText('selectedDayCost', picked ? `${Number(picked.cost_vnd || 0).toLocaleString('vi-VN')} đ` : '—');
}

function renderCost() {
  const cost = state.cost;
  if (!cost) return;
  if (!state.priceTouched && cost.unit_price_vnd_per_kwh) $('priceInput').value = Math.round(cost.unit_price_vnd_per_kwh);

  const hasData = Boolean(cost.has_data);
  if (!hasData) {
    setMetricText('rangeEnergy', 'Chưa có dữ liệu');
    setMetricText('rangeCost', '—');
    setText('dailyCostAverage', 'Không có mẫu');
    $('dailyCostList').innerHTML = '<span>Chưa có dữ liệu đo trong khoảng ngày này.</span>';
    renderSelectedDayFocus([]);
    return;
  }

  setMetricText('rangeEnergy', `${fmt(cost.energy_kwh, 3)} kWh`);
  setMetricText('rangeCost', `${Number(cost.cost_vnd || 0).toLocaleString('vi-VN')} đ`);
  const days = cost.days || [];
  const price = Number(cost.unit_price_vnd_per_kwh || 0);
  const maxEnergy = Math.max(0.001, ...days.map(day => Number(day.energy_kwh) || 0));
  const average = days.length ? Number(cost.cost_vnd || 0) / days.length : 0;
  setText('dailyCostAverage', days.length ? `TB ${Math.round(average).toLocaleString('vi-VN')} đ/ngày (${days.length} ngày có mẫu)` : '—');

  if (!days.some(d => d.day === state.selectedDayKey)) {
    state.selectedDayKey = days.at(-1)?.day || null;
  }

  const list = $('dailyCostList');
  list.innerHTML = days.length
    ? days.map(day => {
        const energy = Number(day.energy_kwh) || 0;
        const amount = Number(day.cost_vnd ?? Math.round(energy * price));
        const selected = day.day === state.selectedDayKey;
        const barW = energy === 0 ? 2 : Math.max(4, (energy / maxEnergy) * 100);
        return `<div class="daily-cost-row is-clickable${selected ? ' is-selected' : ''}" role="button" tabindex="0" data-day="${esc(day.day)}"><span class="daily-cost-date">${esc(formatIsoDateVn(day.day).slice(0, 5))}</span><span class="daily-cost-bar"><i style="width:${barW}%"></i></span><span class="daily-cost-value">${amount.toLocaleString('vi-VN')} đ</span></div>`;
      }).join('')
    : '<span>Chưa có dữ liệu ngày.</span>';

  list.querySelectorAll('.daily-cost-row[data-day]').forEach(row => {
    const selectDay = () => {
      state.selectedDayKey = row.dataset.day;
      list.querySelectorAll('.daily-cost-row').forEach(el => el.classList.toggle('is-selected', el === row));
      renderSelectedDayFocus(days);
    };
    row.addEventListener('click', selectDay);
    row.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectDay(); }
    });
  });

  renderSelectedDayFocus(days);
}

function controlDevice() {
  const physical = (state.summary?.devices || []).filter(d => d.profile?.device_type !== 'simulation' && !d.device_id.includes('-sim-'));
  if (currentDevice()) return physical.find(d => d.device_id === currentDevice())?.device_id || '';
  return physical.length === 1 ? physical[0].device_id : '';
}

function renderControlState() {
  const id = controlDevice();
  const device = state.summary?.devices?.find(item => item.device_id === id);
  let reported;
  try { reported = JSON.parse(device?.last_state_json || 'null'); } catch { /* no status yet */ }
  const sample = state.measurements.findLast(row => row.device_id === id && !row.is_backfill);
  const statusTime = Date.parse(reported?.created_at) || 0;
  const sampleTime = Date.parse(sample?.measured_at) || 0;
  const latest = statusTime >= sampleTime ? reported : sample;
  const live = Boolean(id && latest && !latest.simulation && Date.now() - Math.max(statusTime, sampleTime) < 30000);
  updateConfirmedRelayBadge(Boolean(latest?.relay_on), live && latest?.relay_on != null);
  const label = !id ? 'Chọn một thiết bị thật để điều khiển' : !live ? 'Chờ ESP32 kết nối'
    : reported?.pzem_status === 'unavailable' ? 'MQTT online · Chưa có số đo PZEM' : 'MQTT online · ' + timeFmt(Math.max(statusTime, sampleTime));
  setText('controlConnection', label);
}
function renderDeviceProfile(devices) { const device = (devices || []).find(item => item.device_id === controlDevice()); const profile = device?.profile || {}; setText('controlDeviceName', device?.device_id==='esp32-meter-02' ? meterName(device) : profile.display_name ? `${profile.display_name} · ${profile.device_type || 'thiết bị'}` : 'Chưa chọn thiết bị'); }

// Only the open page holds the key. Never queue a physical command while unlocking.
let controlKey = '';
function resetControlKey() {
  controlKey = '';
  $('controlKey').value = '';
  setText('controlLock', 'Mở khóa');
}
function openControlDialog() {
  if ($('controlDialog').open) return;
  setText('controlError', '');
  $('controlDialog').showModal();
  $('controlKey').focus();
}
$('controlLock').addEventListener('click', () => {
  if (!controlKey) return openControlDialog();
  resetControlKey();
  toast('Đã khóa điều khiển.');
});
$('controlCancel').addEventListener('click', () => $('controlDialog').close());
$('controlDialog').addEventListener('close', () => { $('controlKey').value = ''; });
window.addEventListener('pagehide', resetControlKey);
$('controlForm').addEventListener('submit', async event => {
  event.preventDefault();
  const key = $('controlKey').value.trim();
  $('controlSubmit').disabled = true;
  try {
    const res = await fetch('/api/control/unlock', {
      method: 'POST', redirect: 'error', headers: { Authorization: 'Bearer ' + key }
    });
    if (!$('controlDialog').open || key !== $('controlKey').value.trim()) return;
    if (res.status === 429) {
      setText('controlError', 'Bạn đã nhập sai 5 lần. Thử lại sau ' + (res.headers.get('Retry-After') || 300) + ' giây.');
      return;
    }
    if (res.status !== 200) {
      setText('controlError', res.status === 401 ? 'Mã chưa đúng. Bạn hãy thử lại.' : 'Chưa mở được điều khiển trên máy chủ.');
      return;
    }
    const { token } = await res.json();
    if (!token || !$('controlDialog').open || key !== $('controlKey').value.trim()) return;
    controlKey = token;
    $('controlDialog').close();
    setText('controlLock', 'Khóa lại');
    setCommandFeedback('', '');
    toast('Đã mở khóa. Chọn thao tác bạn muốn thực hiện.');
  } catch {
    setText('controlError', 'Không kết nối được máy chủ.');
  } finally {
    $('controlSubmit').disabled = false;
  }
});

async function controlFetch(url, options) {
  if (!controlKey) {
    openControlDialog();
    throw new Error('Mở khóa rồi chọn lại thao tác.');
  }
  const response = await fetch(url, {
    ...options, redirect: 'error', mode: 'same-origin',
    headers: { ...options.headers, Authorization: 'Bearer ' + controlKey }
  });
  if (response.status === 401) {
    resetControlKey();
    openControlDialog();
  }
  return response;
}

function syncManualControlButtons() {
  const enabled = Boolean(state.summary?.web_control_enabled);
  $('controlLock').disabled = !enabled;
  const pending = state.pendingCommand;
  const onBtn = $('onBtn');
  const offBtn = $('offBtn');
  if (onBtn && offBtn) {
    const locked = !enabled || !controlDevice() || Boolean(pending);
    onBtn.disabled = locked || profilePending || resettingTrip || !!limitReport().auto_trip_latched;
    offBtn.disabled = locked;
    onBtn.classList.toggle('is-waiting', Boolean(pending && pending.targetOn === true));
    offBtn.classList.toggle('is-waiting', Boolean(pending && pending.targetOn === false));
    const onLabel = onBtn.querySelector('.btn-label');
    const offLabel = offBtn.querySelector('.btn-label');
    if (onLabel) onLabel.textContent = pending && pending.targetOn === true ? 'Đang chờ ESP32…' : 'Bật tải';
    if (offLabel) offLabel.textContent = pending && pending.targetOn === false ? 'Đang chờ ESP32…' : 'Tắt tải';
  }
  const schedBtn = $('scheduleBtn');
  if (schedBtn) schedBtn.disabled = !enabled || !controlDevice();
}

function setCommandFeedback(stateName, text) {
  const box = $('commandFeedback');
  const msg = $('commandFeedbackText');
  if (!box || !msg) return;
  if (!stateName || !text) {
    box.hidden = true;
    delete box.dataset.state;
    msg.textContent = '';
    return;
  }
  box.dataset.state = stateName;
  msg.textContent = text;
  box.hidden = false;
}

function formatAckReason(reason) {
  const map = {
    blocked_by_auto_trip_reset_required: 'Thiết bị đang khóa tự ngắt quá tải, hãy kiểm tra tải rồi chọn Đặt lại bảo vệ trong Điều khiển tải',
    expired: 'Lệnh đã quá hạn trước khi ESP32 nhận được',
    duplicate: 'Lệnh trùng lặp đã được bỏ qua',
    invalid_action: 'Hành động điều khiển không hợp lệ',
    hardware_fault: 'Lỗi phần cứng relay trên thiết bị',
  };
  return map[reason] || reason || 'Thiết bị từ chối thực thi';
}

function renderSchedules() {
  const enabled = Boolean(state.summary?.web_control_enabled);
  syncManualControlButtons();
  $('controlHint').innerHTML = enabled ? '<span>ⓘ</span> Lệnh/hẹn giờ đi tới relay trên ESP32 Meter và chỉ hiển thị hoàn tất sau command_ack đúng ID.' : '<span>ⓘ</span> Điều khiển Web và hẹn giờ đang tắt mặc định. Cần bật WEB_CONTROL_ENABLED và cấu hình xác thực trước khi dùng.';
  const list = $('scheduleList');
  if (!state.schedules.length) {
    list.innerHTML = '<span>Chưa có lịch tự tắt.</span>';
    return;
  }
  const names = {
    pending: 'Đang chờ',
    sent_waiting_ack: 'Đã gửi · Chờ ACK',
    completed: 'Đã tắt',
    rejected: 'Bị từ chối',
    cancelled: 'Đã hủy',
    failed: 'Thất bại',
  };
  list.innerHTML = state.schedules.map(item => {
    const st = item.status || 'pending';
    let actionHtml = '';
    if (st === 'pending' && enabled) {
      actionHtml = `<button class="schedule-action-btn cancel schedule-cancel" data-id="${item.id}" type="button" title="Hủy lịch tự tắt" aria-label="Hủy lịch tự tắt lúc ${esc(dateFmt(item.run_at))}">Hủy lịch</button>`;
    } else if (st === 'sent_waiting_ack') {
      actionHtml = '<span class="schedule-inflight-note">Đã gửi lệnh, không thể hủy</span>';
    } else if (enabled && ['completed', 'rejected', 'cancelled', 'failed'].includes(st)) {
      actionHtml = `<button class="schedule-action-btn remove schedule-remove" data-id="${item.id}" type="button" title="Xóa khỏi danh sách" aria-label="Xóa lịch lúc ${esc(dateFmt(item.run_at))} khỏi danh sách">Xóa</button>`;
    }
    return `<div class="schedule-item" data-schedule-id="${item.id}" data-status="${esc(st)}"><div class="schedule-item-main"><span>${dateFmt(item.run_at)}</span><span class="schedule-status ${esc(st)}">${names[st] || esc(st)}</span></div><div class="schedule-item-actions">${actionHtml}</div></div>`;
  }).join('');

  list.querySelectorAll('.schedule-cancel').forEach(button => button.addEventListener('click', async () => {
    if (!window.confirm('Bạn có chắc muốn hủy lịch tự tắt này? Lệnh sẽ không được gửi khi tới giờ.')) return;
    button.disabled = true;
    try {
      const response = await controlFetch(`/api/schedules/${button.dataset.id}/cancel`, { method: 'POST' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Không thể hủy lịch tự tắt');
      toast('Đã hủy lịch tự tắt.');
      refresh();
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }));

  list.querySelectorAll('.schedule-remove').forEach(button => button.addEventListener('click', async () => {
    if (!window.confirm('Xóa dòng lịch này khỏi danh sách hiển thị? Trạng thái relay và lịch sử ACK vẫn được giữ nguyên.')) return;
    button.disabled = true;
    try {
      const response = await controlFetch(`/api/schedules/${button.dataset.id}/remove`, { method: 'DELETE' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Không thể xóa dòng lịch');
      toast('Đã xóa khỏi danh sách hẹn giờ.');
      refresh();
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }));
}

const DEVICE_TYPE_BADGES = {
  light: { text: 'Đèn', sim: false },
  fan: { text: 'Quạt', sim: false },
  fridge: { text: 'Tủ lạnh', sim: false },
  tv: { text: 'Tivi', sim: false },
  washing_machine: { text: 'Máy giặt', sim: false },
  simulation: { text: 'Mô phỏng', sim: true },
};

const SELECT_CHEVRON_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
const SELECT_CHECK_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 13l4.5 4.5L19 7.5"/></svg>';

const deviceSelectUI = {
  mounted: false,
  open: false,
  options: [{ value: '', label: 'Tất cả thiết bị', tag: null }],
  signature: '',
  activeIndex: 0,
  trigger: null,
  menu: null,
  closeTimer: null,
};

function activeLoad(device) {
  let d = {};
  try { d=JSON.parse(device?.last_state_json || '{}') || {}; } catch {}
  const fresh=Math.abs(Date.now()-Date.parse(d.created_at))<35000;
  if (fresh && d.selected_kind) return d.selected_kind;
  if (fresh && d.relay_on === false) return '';
  if ('load_kind' in d) return fresh && d.pzem_status==='ok' ? d.load_kind : '';
  return state.aiInfo?.device_id===device?.device_id ? state.aiInfo?.load_kind : '';
}
function meterName(device) {
  const kind=activeLoad(device);
  return applianceNames[kind] || (kind==='fan' ? 'Quạt Senko L1638' : kind==='light' ? 'Đèn 18 W' : 'Ổ ESP32');
}
function buildDeviceOptionModels(devices) {
  const models = [{ value: '', label: 'Tất cả thiết bị', tag: null }];
  (devices || []).forEach(device => {
    const profile = device.profile || {};
    if (device.device_id === 'esp32-meter-02') {
      const kind=activeLoad(device);
      models.push({value:device.device_id,label:meterName(device),tag:kind ? {text:limitReport().selected_kind===kind ? 'Đã chọn':'Ước đoán',sim:false} : null});
      return;
    }
    const label = String(profile.display_name || device.device_id || 'Thiết bị').trim();
    const rawType = String(profile.device_type || '').trim().toLowerCase();
    let tag = null;
    if (rawType && rawType !== 'unknown') {
      tag = DEVICE_TYPE_BADGES[rawType] || { text: profile.device_type, sim: false };
    }
    models.push({ value: String(device.device_id || ''), label, tag });
  });
  return models;
}

function getSelectedDeviceOptionIndex() {
  const current = $('deviceSelect')?.value || '';
  const idx = deviceSelectUI.options.findIndex(item => item.value === current);
  return idx >= 0 ? idx : 0;
}

function syncDeviceTriggerDisplay() {
  if (!deviceSelectUI.mounted || !deviceSelectUI.trigger) return;
  const idx = getSelectedDeviceOptionIndex();
  const selected = deviceSelectUI.options[idx] || deviceSelectUI.options[0];
  const textEl = deviceSelectUI.trigger.querySelector('.lg-select-trigger-text');
  if (textEl) textEl.textContent = selected.label;
  deviceSelectUI.trigger.title = selected.tag ? `${selected.label} (${selected.tag.text})` : selected.label;

  if (deviceSelectUI.menu) {
    deviceSelectUI.menu.querySelectorAll('.lg-select-option').forEach((node, i) => {
      node.setAttribute('aria-selected', String(i === idx));
    });
  }
}

function setDeviceActiveIndex(index, { scroll = true } = {}) {
  if (!deviceSelectUI.mounted || !deviceSelectUI.menu || !deviceSelectUI.options.length) return;
  const len = deviceSelectUI.options.length;
  const normalized = ((index % len) + len) % len;
  deviceSelectUI.activeIndex = normalized;
  const nodes = [...deviceSelectUI.menu.querySelectorAll('.lg-select-option')];
  nodes.forEach((node, i) => node.classList.toggle('is-active', i === normalized));
  const activeNode = nodes[normalized];
  if (activeNode) {
    deviceSelectUI.trigger?.setAttribute('aria-activedescendant', activeNode.id);
    if (scroll) activeNode.scrollIntoView({ block: 'nearest' });
  }
}

function positionDeviceMenu() {
  if (!deviceSelectUI.mounted || !deviceSelectUI.trigger || !deviceSelectUI.menu) return;
  const trigger = deviceSelectUI.trigger;
  const menu = deviceSelectUI.menu;
  const rect = trigger.getBoundingClientRect();
  const bottomSafe = window.innerWidth <= 900 ? 94 : 16;
  const topSafe = 14;
  const gap = 6;
  const sideMargin = 12;

  const minW = Math.min(rect.width, window.innerWidth - sideMargin * 2);
  const maxW = Math.min(Math.max(rect.width + 64, 300), window.innerWidth - sideMargin * 2);
  menu.style.minWidth = `${Math.round(minW)}px`;
  menu.style.maxWidth = `${Math.round(maxW)}px`;

  const spaceBelow = window.innerHeight - rect.bottom - bottomSafe - gap;
  const spaceAbove = rect.top - topSafe - gap;
  const naturalH = Math.min(280, Math.max(56, menu.scrollHeight + 2));

  let placement = 'bottom';
  if (spaceBelow < Math.min(naturalH, 176) && spaceAbove > spaceBelow) {
    placement = 'top';
  }
  const maxH = Math.max(108, Math.min(280, placement === 'top' ? spaceAbove : spaceBelow));
  menu.style.maxHeight = `${Math.floor(maxH)}px`;

  const menuW = menu.offsetWidth || minW;
  const menuH = Math.min(menu.scrollHeight + 2, maxH);
  const preferRightAlign = rect.right > window.innerWidth * 0.55 && menuW > rect.width;
  const desiredLeft = preferRightAlign ? rect.right - menuW : rect.left;
  const left = Math.max(sideMargin, Math.min(window.innerWidth - menuW - sideMargin, desiredLeft));
  const top = placement === 'top'
    ? Math.max(topSafe, rect.top - menuH - gap)
    : Math.max(topSafe, Math.min(window.innerHeight - bottomSafe - menuH, rect.bottom + gap));

  menu.dataset.placement = placement;
  menu.style.left = `${Math.round(left)}px`;
  menu.style.top = `${Math.round(top)}px`;
}

function renderDeviceMenuOptions() {
  if (!deviceSelectUI.mounted || !deviceSelectUI.menu) return;
  const menu = deviceSelectUI.menu;
  const selectedIdx = getSelectedDeviceOptionIndex();
  menu.innerHTML = '';

  deviceSelectUI.options.forEach((item, index) => {
    const opt = document.createElement('div');
    opt.id = `deviceSelectOpt-${index}`;
    opt.className = 'lg-select-option';
    opt.setAttribute('role', 'option');
    opt.setAttribute('aria-selected', String(index === selectedIdx));
    opt.dataset.value = item.value;
    opt.dataset.index = String(index);
    opt.title = item.tag ? `${item.label} — ${item.tag.text}` : item.label;

    const tagHtml = item.tag
      ? `<span class="lg-select-opt-tag${item.tag.sim ? ' is-sim' : ''}">${esc(item.tag.text)}</span>`
      : '';
    opt.innerHTML = `<span class="lg-select-opt-copy"><span class="lg-select-opt-name">${esc(item.label)}</span>${tagHtml}</span><span class="lg-select-opt-check" aria-hidden="true">${SELECT_CHECK_SVG}</span>`;

    opt.addEventListener('pointerdown', event => {
      event.preventDefault();
    });
    opt.addEventListener('pointermove', event => {
      if (event.pointerType === 'mouse' && deviceSelectUI.open && deviceSelectUI.activeIndex !== index) {
        setDeviceActiveIndex(index, { scroll: false });
      }
    });
    opt.addEventListener('click', () => {
      commitDeviceSelection(index);
    });
    menu.appendChild(opt);
  });

  syncDeviceTriggerDisplay();
  if (deviceSelectUI.open) {
    setDeviceActiveIndex(Math.min(deviceSelectUI.activeIndex, deviceSelectUI.options.length - 1), { scroll: false });
    positionDeviceMenu();
  }
}

function openDeviceMenu() {
  if (!deviceSelectUI.mounted || !deviceSelectUI.trigger || !deviceSelectUI.menu) return;
  clearTimeout(deviceSelectUI.closeTimer);
  deviceSelectUI.open = true;
  deviceSelectUI.trigger.setAttribute('aria-expanded', 'true');
  deviceSelectUI.menu.hidden = false;
  setDeviceActiveIndex(getSelectedDeviceOptionIndex(), { scroll: true });
  positionDeviceMenu();

  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    deviceSelectUI.menu.classList.add('is-open');
  } else {
    void deviceSelectUI.menu.offsetWidth;
    requestAnimationFrame(() => {
      if (deviceSelectUI.open) deviceSelectUI.menu.classList.add('is-open');
    });
  }
}

function closeDeviceMenu({ restoreFocus = false } = {}) {
  if (!deviceSelectUI.mounted || !deviceSelectUI.open) return;
  clearTimeout(deviceSelectUI.closeTimer);
  deviceSelectUI.open = false;
  deviceSelectUI.trigger?.setAttribute('aria-expanded', 'false');
  deviceSelectUI.trigger?.removeAttribute('aria-activedescendant');
  deviceSelectUI.menu?.classList.remove('is-open');

  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    if (deviceSelectUI.menu) deviceSelectUI.menu.hidden = true;
  } else {
    deviceSelectUI.closeTimer = setTimeout(() => {
      if (!deviceSelectUI.open && deviceSelectUI.menu) deviceSelectUI.menu.hidden = true;
    }, 210);
  }
  if (restoreFocus) {
    deviceSelectUI.trigger?.focus({ preventScroll: true });
  }
}

function commitDeviceSelection(index) {
  const item = deviceSelectUI.options[index];
  const select = $('deviceSelect');
  if (!item || !select) return;
  const changed = select.value !== item.value;
  if (changed) {
    select.value = item.value;
  }
  syncDeviceTriggerDisplay();
  closeDeviceMenu({ restoreFocus: true });
  if (changed) {
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }
}

function setupDeviceSelector() {
  const select = $('deviceSelect');
  const wrap = $('deviceSelectWrap') || select?.parentElement;
  const label = $('deviceSelectLabel');
  if (!select || !wrap || deviceSelectUI.mounted) return;

  try {
    const trigger = document.createElement('button');
    trigger.id = 'deviceSelectTrigger';
    trigger.type = 'button';
    trigger.className = 'lg-select-trigger';
    trigger.setAttribute('role', 'combobox');
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-controls', 'deviceSelectListbox');
    if (label) trigger.setAttribute('aria-labelledby', 'deviceSelectLabel');
    trigger.innerHTML = `<span class="lg-select-trigger-text">Tất cả thiết bị</span><span class="lg-select-arrow" aria-hidden="true">${SELECT_CHEVRON_SVG}</span>`;

    const menu = document.createElement('div');
    menu.id = 'deviceSelectListbox';
    menu.className = 'lg-select-menu';
    menu.setAttribute('role', 'listbox');
    if (label) menu.setAttribute('aria-labelledby', 'deviceSelectLabel');
    menu.tabIndex = -1;
    menu.hidden = true;

    select.classList.add('lg-native-hidden');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');
    wrap.classList.add('has-custom-select');
    select.insertAdjacentElement('afterend', trigger);
    document.body.appendChild(menu);
    if (label) label.setAttribute('for', trigger.id);

    deviceSelectUI.mounted = true;
    deviceSelectUI.trigger = trigger;
    deviceSelectUI.menu = menu;
    renderDeviceMenuOptions();

    trigger.addEventListener('click', () => {
      if (deviceSelectUI.open) closeDeviceMenu({ restoreFocus: true });
      else openDeviceMenu();
    });

    trigger.addEventListener('keydown', event => {
      if (!deviceSelectUI.open) {
        if (['Enter', ' ', 'ArrowDown', 'ArrowUp'].includes(event.key)) {
          event.preventDefault();
          openDeviceMenu();
        }
        return;
      }
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        setDeviceActiveIndex(deviceSelectUI.activeIndex + 1);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setDeviceActiveIndex(deviceSelectUI.activeIndex - 1);
      } else if (event.key === 'Home') {
        event.preventDefault();
        setDeviceActiveIndex(0);
      } else if (event.key === 'End') {
        event.preventDefault();
        setDeviceActiveIndex(deviceSelectUI.options.length - 1);
      } else if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        commitDeviceSelection(deviceSelectUI.activeIndex);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeDeviceMenu({ restoreFocus: true });
      } else if (event.key === 'Tab') {
        closeDeviceMenu({ restoreFocus: false });
      }
    });

    document.addEventListener('pointerdown', event => {
      if (!deviceSelectUI.open) return;
      if (trigger.contains(event.target) || menu.contains(event.target)) return;
      closeDeviceMenu({ restoreFocus: false });
    });

    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && deviceSelectUI.open) {
        event.preventDefault();
        event.stopPropagation();
        closeDeviceMenu({ restoreFocus: true });
      }
    }, true);

    window.addEventListener('resize', () => {
      if (deviceSelectUI.open) positionDeviceMenu();
    });
    window.addEventListener('scroll', () => {
      if (deviceSelectUI.open) positionDeviceMenu();
    }, { passive: true });
  } catch (_) {
    select.classList.remove('lg-native-hidden');
    select.tabIndex = 0;
    select.removeAttribute('aria-hidden');
    wrap.classList.remove('has-custom-select');
    if (label) label.setAttribute('for', 'deviceSelect');
    deviceSelectUI.trigger?.remove();
    deviceSelectUI.menu?.remove();
    deviceSelectUI.mounted = false;
  }
}

const defaultLamp = 'esp32-meter-02';
function populateDevices(devices) {
  const select = $('deviceSelect');
  const current = select.value;
  const models = buildDeviceOptionModels(devices);
  // Keep the real meter selected while the server is waiting for its first heartbeat.
  if (current === defaultLamp && !models.some(m => m.value === defaultLamp)) {
    models.splice(1, 0, { value: defaultLamp, label: 'Ổ ESP32 · Chờ kết nối', tag: DEVICE_TYPE_BADGES.light });
  }
  const signature = JSON.stringify(models);

  if (signature !== deviceSelectUI.signature) {
    const options = models.map(item => {
      const suffix = item.tag ? ` (${item.tag.text})` : '';
      return `<option value="${esc(item.value)}">${esc(item.label)}${esc(suffix)}</option>`;
    });
    select.innerHTML = options.join('');
    deviceSelectUI.options = models;
    deviceSelectUI.signature = signature;
  }

  select.value = current;
  let resetToAll = false;
  if (!select.value && current) {
    select.value = '';
    resetToAll = true;
  }

  if (deviceSelectUI.mounted) {
    if (deviceSelectUI.menu && deviceSelectUI.menu.children.length !== models.length) {
      renderDeviceMenuOptions();
    } else if (deviceSelectUI.menu) {
      // Ensure DOM reflects any label/tag updates when signature changed
      const needsDomRebuild = models.some((m, i) => deviceSelectUI.menu.children[i]?.dataset.value !== m.value
        || deviceSelectUI.menu.children[i]?.querySelector('.lg-select-opt-name')?.textContent !== m.label);
      if (needsDomRebuild) renderDeviceMenuOptions();
      else syncDeviceTriggerDisplay();
    }
  }
  return resetToAll;
}
function updateCsvLink() { $('csvLink').href = `/api/measurements.csv${currentDevice() ? `?device_id=${encodeURIComponent(currentDevice())}` : ''}`; }

function shiftIsoDate(isoDate, deltaDays) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
}

function getVietnamDateIsoFromIso(rawIso) {
  try {
    const dt = rawIso ? new Date(rawIso) : new Date();
    const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(dt);
    const map = Object.fromEntries(parts.map(p => [p.type, p.value]));
    return `${map.year}-${map.month}-${map.day}`;
  } catch (_) {
    return new Date().toISOString().slice(0, 10);
  }
}

function ensureCostRange() {
  if (state.rangeStart && state.rangeEnd) {
    if ($('rangeStart')) $('rangeStart').value = state.rangeStart;
    if ($('rangeEnd')) $('rangeEnd').value = state.rangeEnd;
    syncCostRangeTrigger();
    return;
  }
  const latestRaw = state.summary?.latest?.measured_at || state.summary?.latest?.received_at;
  const endIso = getVietnamDateIsoFromIso(latestRaw);
  const startIso = shiftIsoDate(endIso, -6);
  state.rangeStart = startIso;
  state.rangeEnd = endIso;
  if ($('rangeStart')) $('rangeStart').value = startIso;
  if ($('rangeEnd')) $('rangeEnd').value = endIso;
  syncCostRangeTrigger();
}

async function refresh() {
  try {
    $('refreshBtn').classList.add('rotating');
    const device = currentDevice();
    const query = device ? `?device_id=${encodeURIComponent(device)}&limit=120` : '?limit=120';
    ensureCostRange();
    const price = $('priceInput').value;
    const rangeQuery = `?start_date=${encodeURIComponent(state.rangeStart)}&end_date=${encodeURIComponent(state.rangeEnd)}&price_vnd_per_kwh=${encodeURIComponent(price)}${device ? `&device_id=${encodeURIComponent(device)}` : ''}`;
    const scheduleQuery = device ? `?device_id=${encodeURIComponent(device)}` : '';
    const profileQuery = device ? `?device_id=${encodeURIComponent(device)}` : '';
    const [summary, measurements, daily, cost, schedules, aiInfo] = await Promise.all([
      fetch(`/api/summary${profileQuery}`).then(r => r.json()),
      fetch(`/api/measurements${query}`).then(r => r.json()),
      fetch(`/api/energy/daily${device ? `?device_id=${encodeURIComponent(device)}` : ''}`).then(r => r.json()),
      fetch(`/api/cost/range${rangeQuery}`).then(r => r.json()),
      fetch(`/api/schedules${scheduleQuery}`).then(r => r.json()),
      fetch(`/api/ai/info${profileQuery || '?device_id=esp32-meter-02'}&price=${encodeURIComponent(price || 2500)}`).then(r => r.ok ? r.json() : null),
    ]);
    state.summary = summary;
    state.aiInfo = aiInfo;
    state.measurements = measurements;
    state.daily = daily;
    state.cost = cost;
    state.schedules = schedules;
    const deviceReset = populateDevices(summary.devices);
    renderDeviceProfile(summary.devices);
    if (deviceReset) return refresh();

    const latest = summary.latest?.measured_at || summary.latest?.received_at;
    if (!state.rangeSet && !state.rangeInitialized && latest) {
      const endIso = getVietnamDateIsoFromIso(latest);
      state.rangeEnd = endIso;
      state.rangeStart = shiftIsoDate(endIso, -6);
      state.rangeInitialized = true;
      if ($('rangeStart')) $('rangeStart').value = state.rangeStart;
      if ($('rangeEnd')) $('rangeEnd').value = state.rangeEnd;
      syncCostRangeTrigger();
      return refresh();
    }
    syncCostRangeTrigger();
    syncAllPickerTriggers();
    await loadLatestAlerts(!state.alertsInitialized);
    renderSummary(); renderControlState(); renderAI(); renderAlerts(); drawDailyChart(daily); renderCost(); renderSchedules(); updateCsvLink(); loadRecurringRules();
  } catch (error) { toast('Không kết nối được backend. Kiểm tra server FastAPI.'); $('connectionBadge').className = 'connection-badge stale'; setText('connectionText', 'Backend offline'); } finally { setTimeout(() => $('refreshBtn').classList.remove('rotating'), 400); }
}

function selectAlertFilterButton(button) {
  if (!button) return;
  document.querySelectorAll('.filter').forEach(item => item.classList.remove('active'));
  button.classList.add('active');
  state.filter = button.dataset.filter;
  renderAlerts();
  button.closest('.alert-filters')?.__syncSegPill?.();
}
document.querySelectorAll('.filter').forEach(button => button.addEventListener('click', () => selectAlertFilterButton(button)));
$('loadMoreAlerts').addEventListener('click', loadMoreAlerts);
$('markAllAlertsRead').addEventListener('click', markAllAlertsRead);
$('clearAlertLog').addEventListener('click', clearAlertLog);
$('closeAlertModal').addEventListener('click', closeAlertModal);
$('alertModal').addEventListener('click', event => { if (event.target.matches('[data-close-alert]')) closeAlertModal(); });
document.addEventListener('keydown', event => { if (event.key === 'Escape' && !deviceSelectUI.open && $('lgPickerOverlay')?.hidden && !$('alertModal').hidden) closeAlertModal(); });

let navScrollLockUntil = 0;

function moveNavSelection() {
  const nav = document.querySelector('.main-nav');
  const selection = $('navSelection');
  const active = nav?.querySelector('.nav-item.active');
  if (!nav || !selection || !active || nav.classList.contains('is-sliding')) return;
  selection.style.width = `${active.offsetWidth}px`;
  selection.style.height = `${active.offsetHeight}px`;
  selection.style.transform = `translate3d(${active.offsetLeft}px, ${active.offsetTop}px, 0)`;
  selection.classList.add('ready');
}

function revealTargetSection(href) {
  if (!href || !href.startsWith('#')) return;
  const target = document.getElementById(href.slice(1));
  if (!target) return;
  target.classList.remove('section-reveal');
  void target.offsetWidth;
  target.classList.add('section-reveal');
}

function setActiveNav(item, { reveal = false } = {}) {
  if (!item) return;
  document.querySelectorAll('.nav-item').forEach(link => {
    const active = link === item;
    link.classList.toggle('active', active);
    if (active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  requestAnimationFrame(moveNavSelection);
  if (reveal) revealTargetSection(item.getAttribute('href'));
}

function navigateToNavItem(item) {
  if (!item) return;
  const href = item.getAttribute('href');
  navScrollLockUntil = performance.now() + 900;
  setActiveNav(item, { reveal: true });
  if (href && href.startsWith('#')) {
    if (window.location.hash !== href) {
      history.pushState(null, '', href);
    }
    const target = document.getElementById(href.slice(1));
    if (target) {
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
      target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
    }
  }
}

document.querySelectorAll('.nav-item').forEach(item => item.addEventListener('click', () => {
  navScrollLockUntil = performance.now() + 750;
  setActiveNav(item, { reveal: true });
}));

const hashNav = [...document.querySelectorAll('.nav-item')].find(item => item.getAttribute('href') === window.location.hash);
if (hashNav) setActiveNav(hashNav);
window.addEventListener('hashchange', () => {
  const item = [...document.querySelectorAll('.nav-item')].find(link => link.getAttribute('href') === window.location.hash);
  if (item) {
    navScrollLockUntil = performance.now() + 750;
    setActiveNav(item, { reveal: true });
  }
});

const mainNavEl = document.querySelector('.main-nav');
if (mainNavEl) setupNavSlide(mainNavEl);

function setupNavSlide(nav) {
  const mobile = matchMedia('(max-width: 900px)');
  const reducedMotionQuery = matchMedia('(prefers-reduced-motion: reduce)');
  const selection = $('navSelection');
  if (!selection) return;
  let gesture = null;
  let suppressClickUntil = 0;
  let rafId = 0;

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function getItems() {
    return [...nav.querySelectorAll('.nav-item')];
  }

  function findTargetInNav(clientX, clientY) {
    const navRect = nav.getBoundingClientRect();
    if (
      clientY < navRect.top - 6 ||
      clientY > navRect.bottom + 12 ||
      clientX < navRect.left - 12 ||
      clientX > navRect.right + 12
    ) {
      return null;
    }
    const items = getItems();
    if (!items.length) return null;
    let nearest = items[0];
    let minDist = Infinity;
    for (const item of items) {
      const rect = item.getBoundingClientRect();
      const center = rect.left + rect.width / 2;
      const dist = Math.abs(clientX - center);
      if (dist < minDist) {
        minDist = dist;
        nearest = item;
      }
    }
    return nearest;
  }

  function updateGlassLight(clientX, clientY, pillLeft, pillTop, pillWidth, pillHeight, navRect, vx = 0) {
    const reduced = reducedMotionQuery.matches;
    const barProgress = clamp((clientX - navRect.left) / Math.max(1, navRect.width), 0, 1);
    const pillCenterX = navRect.left + pillLeft + pillWidth / 2;
    const edgeOffsetPct = clamp(((clientX - pillCenterX) / Math.max(1, pillWidth)) * 55, -36, 36);
    const parallaxPct = 22 + barProgress * 56;
    const velLeadPct = reduced ? 0 : clamp(vx * 9, -14, 14);
    const lightX = clamp(parallaxPct + edgeOffsetPct * 0.55 + velLeadPct, 10, 90);
    const lightY = clamp(((clientY - (navRect.top + pillTop)) / Math.max(1, pillHeight)) * 100, 14, 86);

    selection.style.setProperty('--glass-light-x', `${lightX.toFixed(1)}%`);
    selection.style.setProperty('--glass-light-y', `${lightY.toFixed(1)}%`);
    nav.style.setProperty('--nav-glow-x', `${(barProgress * 100).toFixed(1)}%`);
  }

  function applyPressFeedback(clientX, clientY) {
    const items = getItems();
    const active = nav.querySelector('.nav-item.active') || items[0];
    if (!active || !items.length) return;
    const navRect = nav.getBoundingClientRect();
    const first = items[0];
    const last = items[items.length - 1];
    const width = active.offsetWidth;
    const height = active.offsetHeight;
    const minX = first.offsetLeft;
    const maxX = last.offsetLeft + last.offsetWidth - width;
    const activeCenterX = navRect.left + active.offsetLeft + width / 2;
    const reduced = reducedMotionQuery.matches;
    const nudgeX = reduced ? 0 : clamp((clientX - activeCenterX) * 0.12, -7, 7);
    const targetX = clamp(active.offsetLeft + nudgeX, minX, maxX);

    selection.style.width = `${width}px`;
    selection.style.height = `${height}px`;
    selection.style.transform = reduced
      ? `translate3d(${active.offsetLeft}px, ${active.offsetTop}px, 0)`
      : `translate3d(${targetX.toFixed(2)}px, ${active.offsetTop}px, 0) scale(1.015)`;
    selection.classList.add('ready');
    updateGlassLight(clientX, clientY, targetX, active.offsetTop, width, height, navRect, 0);
  }

  function renderPreview(clientX, clientY, vx = 0) {
    const items = getItems();
    if (!items.length) return;
    const navRect = nav.getBoundingClientRect();
    const first = items[0];
    const last = items[items.length - 1];
    const hovered = findTargetInNav(clientX, clientY);
    const refItem = hovered || first;
    const width = refItem.offsetWidth;
    const height = refItem.offsetHeight;
    const minX = first.offsetLeft;
    const maxX = last.offsetLeft + last.offsetWidth - width;
    const reduced = reducedMotionQuery.matches;
    const speed = Math.abs(vx);
    const stretchX = reduced ? 1 : 1 + Math.min(0.065, speed * 0.032);
    const stretchY = reduced ? 1 : 1 - Math.min(0.028, speed * 0.014);
    const halfStretch = (width * (stretchX - 1)) / 2;
    const clampedX = clamp(clientX - navRect.left - width / 2, minX + halfStretch, maxX - halfStretch);

    selection.style.width = `${width}px`;
    selection.style.height = `${height}px`;
    selection.style.transform = reduced
      ? `translate3d(${clampedX.toFixed(2)}px, ${refItem.offsetTop}px, 0)`
      : `translate3d(${clampedX.toFixed(2)}px, ${refItem.offsetTop}px, 0) scaleX(${stretchX.toFixed(3)}) scaleY(${stretchY.toFixed(3)})`;
    selection.classList.add('ready');

    updateGlassLight(clientX, clientY, clampedX, refItem.offsetTop, width, height, navRect, vx);
    nav.classList.toggle('is-outside', !hovered);
    items.forEach(item => item.classList.toggle('is-slide-target', item === hovered));
  }

  nav.addEventListener('dragstart', event => {
    if (mobile.matches) event.preventDefault();
  });

  nav.addEventListener('contextmenu', event => {
    if (mobile.matches) event.preventDefault();
  });

  nav.addEventListener('pointerdown', event => {
    if (!mobile.matches || !event.isPrimary || event.pointerType !== 'touch') return;
    const startItem = event.target.closest('.nav-item');
    if (!startItem) return;
    suppressClickUntil = 0;
    const now = performance.now();
    gesture = {
      id: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      lastTime: now,
      vx: 0,
      moving: false,
      cancelled: false,
      captured: false,
    };
    nav.classList.add('is-pressing');
    applyPressFeedback(event.clientX, event.clientY);
  });

  nav.addEventListener('pointermove', event => {
    if (!gesture || gesture.id !== event.pointerId || gesture.cancelled) return;
    const now = performance.now();
    const dt = Math.max(8, now - gesture.lastTime);
    const instVx = (event.clientX - gesture.lastX) / dt;
    gesture.vx = gesture.vx * 0.45 + instVx * 0.55;
    gesture.lastX = event.clientX;
    gesture.lastY = event.clientY;
    gesture.lastTime = now;

    if (!gesture.moving) {
      const dx = Math.abs(event.clientX - gesture.startX);
      const dy = Math.abs(event.clientY - gesture.startY);
      if (dy > 8 && dy > dx * 1.15) {
        gesture.cancelled = true;
        nav.classList.remove('is-pressing');
        requestAnimationFrame(moveNavSelection);
        return;
      }
      if (dx < 6 || dx < dy) return;
      gesture.moving = true;
      nav.classList.remove('is-pressing');
      nav.classList.add('is-sliding');
      try {
        nav.setPointerCapture(event.pointerId);
        gesture.captured = true;
      } catch (_) {
        gesture.captured = false;
      }
    }

    if (!rafId) {
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        if (!gesture || !gesture.moving) return;
        renderPreview(gesture.lastX, gesture.lastY, gesture.vx);
      });
    }
  });

  nav.addEventListener('touchmove', event => {
    if (gesture?.moving) event.preventDefault();
  }, { passive: false });

  function finish(event) {
    if (event.type === 'lostpointercapture' && event.target !== nav) return;
    if (!gesture || gesture.id !== event.pointerId) return;

    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }

    const { id, moving, cancelled, captured, lastX, lastY } = gesture;
    gesture = null;

    if (captured && typeof nav.hasPointerCapture === 'function' && nav.hasPointerCapture(id)) {
      try { nav.releasePointerCapture(id); } catch (_) {}
    }

    nav.classList.remove('is-pressing', 'is-sliding', 'is-outside');
    nav.querySelectorAll('.nav-item.is-slide-target').forEach(item => item.classList.remove('is-slide-target'));

    if (!moving || cancelled) {
      requestAnimationFrame(moveNavSelection);
      return;
    }

    if (event.type === 'pointerup') suppressClickUntil = performance.now() + 450;
    const dropX = Number.isFinite(event.clientX) && event.clientX !== 0 ? event.clientX : lastX;
    const dropY = Number.isFinite(event.clientY) && event.clientY !== 0 ? event.clientY : lastY;
    const target = event.type === 'pointerup' ? findTargetInNav(dropX, dropY) : null;

    if (target) {
      navigateToNavItem(target);
    } else {
      requestAnimationFrame(moveNavSelection);
    }
  }

  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    nav.addEventListener(type, finish);
  }

  nav.addEventListener('click', event => {
    if (performance.now() < suppressClickUntil && event.detail !== 0) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
}

if (mainNavEl && typeof ResizeObserver !== 'undefined') {
  new ResizeObserver(() => requestAnimationFrame(moveNavSelection)).observe(mainNavEl);
}
window.addEventListener('resize', () => requestAnimationFrame(moveNavSelection));
document.fonts?.ready?.then(() => requestAnimationFrame(moveNavSelection));
requestAnimationFrame(moveNavSelection);

const navSectionPairs = [...document.querySelectorAll('.nav-item')].map(link => ({
  link,
  target: document.getElementById((link.getAttribute('href') || '').slice(1)),
})).filter(entry => entry.target);

let scrollSpyQueued = false;
window.addEventListener('scroll', () => {
  if (scrollSpyQueued || performance.now() < navScrollLockUntil) return;
  if (mainNavEl?.classList.contains('is-sliding') || mainNavEl?.classList.contains('is-pressing')) return;
  scrollSpyQueued = true;
  requestAnimationFrame(() => {
    scrollSpyQueued = false;
    if (performance.now() < navScrollLockUntil) return;
    if (mainNavEl?.classList.contains('is-sliding') || mainNavEl?.classList.contains('is-pressing')) return;
    const anchorY = window.innerHeight * 0.28;
    let current = navSectionPairs[0];
    for (const pair of navSectionPairs) {
      const rect = pair.target.getBoundingClientRect();
      if (rect.top <= anchorY) current = pair;
    }
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 24) {
      current = navSectionPairs.at(-1);
    }
    if (current && !current.link.classList.contains('active')) {
      setActiveNav(current.link, { reveal: false });
    }
  });
}, { passive: true });

function setupSegmentedScrub(container, { itemSelector, activeSelector, onSelect }) {
  if (!container || container.dataset.slgSegBound === '1') return;
  container.dataset.slgSegBound = '1';
  container.classList.add('slg-seg-group');

  const pill = document.createElement('span');
  pill.className = 'slg-seg-pill';
  pill.setAttribute('aria-hidden', 'true');
  container.prepend(pill);

  const reducedMotionQuery = matchMedia('(prefers-reduced-motion: reduce)');
  let gesture = null;
  let suppressClickUntil = 0;
  let rafId = 0;

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function getItems() {
    return [...container.querySelectorAll(itemSelector)].filter(el => !el.disabled && el.offsetParent !== null);
  }

  function syncPill() {
    if (container.classList.contains('is-sliding')) return;
    const active = container.querySelector(activeSelector);
    if (!active || active.offsetParent === null) {
      pill.classList.remove('ready');
      container.classList.remove('has-seg-pill');
      return;
    }
    container.classList.add('has-seg-pill');
    pill.style.width = `${active.offsetWidth}px`;
    pill.style.height = `${active.offsetHeight}px`;
    pill.style.transform = `translate3d(${active.offsetLeft}px, ${active.offsetTop}px, 0)`;
    pill.classList.add('ready');
  }

  container.__syncSegPill = () => requestAnimationFrame(syncPill);

  function findTarget(clientX, clientY) {
    const rect = container.getBoundingClientRect();
    if (
      clientY < rect.top - 10 ||
      clientY > rect.bottom + 14 ||
      clientX < rect.left - 12 ||
      clientX > rect.right + 12
    ) {
      return null;
    }
    const items = getItems();
    if (!items.length) return null;
    let nearest = items[0];
    let minDist = Infinity;
    for (const item of items) {
      const r = item.getBoundingClientRect();
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const dist = Math.hypot(clientX - cx, (clientY - cy) * 1.4);
      if (dist < minDist) {
        minDist = dist;
        nearest = item;
      }
    }
    return nearest;
  }

  function updatePillLight(clientX, clientY, pillLeft, pillTop, pillWidth, pillHeight, boxRect) {
    const barProgress = clamp((clientX - boxRect.left) / Math.max(1, boxRect.width), 0, 1);
    const pillCenterX = boxRect.left + pillLeft + pillWidth / 2;
    const edgeOffsetPct = clamp(((clientX - pillCenterX) / Math.max(1, pillWidth)) * 55, -34, 34);
    const lightX = clamp(22 + barProgress * 56 + edgeOffsetPct * 0.5, 10, 90);
    const lightY = clamp(((clientY - (boxRect.top + pillTop)) / Math.max(1, pillHeight)) * 100, 14, 86);
    pill.style.setProperty('--glass-light-x', `${lightX.toFixed(1)}%`);
    pill.style.setProperty('--glass-light-y', `${lightY.toFixed(1)}%`);
  }

  function renderScrub(clientX, clientY) {
    const items = getItems();
    if (!items.length) return;
    const boxRect = container.getBoundingClientRect();
    const hovered = findTarget(clientX, clientY);
    const refItem = hovered || container.querySelector(activeSelector) || items[0];
    const width = refItem.offsetWidth;
    const height = refItem.offsetHeight;

    // Restrict horizontal clamping to items on the same visual row as refItem
    const rowItems = items.filter(el => Math.abs(el.offsetTop - refItem.offsetTop) < 10);
    const rowFirst = rowItems[0] || items[0];
    const rowLast = rowItems[rowItems.length - 1] || items[items.length - 1];
    const minX = rowFirst.offsetLeft;
    const maxX = rowLast.offsetLeft + rowLast.offsetWidth - width;
    const clampedX = clamp(clientX - boxRect.left - width / 2, minX, maxX);

    pill.style.width = `${width}px`;
    pill.style.height = `${height}px`;
    pill.style.transform = `translate3d(${clampedX.toFixed(2)}px, ${refItem.offsetTop}px, 0)`;
    pill.classList.add('ready');

    updatePillLight(clientX, clientY, clampedX, refItem.offsetTop, width, height, boxRect);
    container.classList.toggle('is-outside', !hovered);
    items.forEach(item => item.classList.toggle('is-scrub-preview', item === hovered));
  }

  container.addEventListener('dragstart', e => e.preventDefault());
  container.addEventListener('contextmenu', e => {
    if (matchMedia('(max-width: 900px)').matches) e.preventDefault();
  });

  container.addEventListener('pointerdown', event => {
    if (!event.isPrimary) return;
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    const item = event.target.closest(itemSelector);
    if (!item || item.disabled || !container.contains(item)) return;
    suppressClickUntil = 0;
    gesture = {
      id: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      moving: false,
      cancelled: false,
      captured: false,
    };
    container.classList.add('is-pressing');
    const boxRect = container.getBoundingClientRect();
    const active = container.querySelector(activeSelector) || item;
    if (active) {
      updatePillLight(event.clientX, event.clientY, active.offsetLeft, active.offsetTop, active.offsetWidth, active.offsetHeight, boxRect);
    }
  });

  container.addEventListener('pointermove', event => {
    if (!gesture || gesture.id !== event.pointerId || gesture.cancelled) return;
    gesture.lastX = event.clientX;
    gesture.lastY = event.clientY;
    if (!gesture.moving) {
      const dx = Math.abs(event.clientX - gesture.startX);
      const dy = Math.abs(event.clientY - gesture.startY);
      if (dy > 8 && dy > dx * 1.15) {
        gesture.cancelled = true;
        container.classList.remove('is-pressing');
        return;
      }
      if (dx < 6 || dx < dy) return;
      gesture.moving = true;
      container.classList.remove('is-pressing');
      container.classList.add('is-sliding');
      try {
        container.setPointerCapture(event.pointerId);
        gesture.captured = true;
      } catch (_) {
        gesture.captured = false;
      }
    }
    if (!rafId) {
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        if (!gesture || !gesture.moving) return;
        renderScrub(gesture.lastX, gesture.lastY);
      });
    }
  });

  container.addEventListener('touchmove', event => {
    if (gesture?.moving) event.preventDefault();
  }, { passive: false });

  function finish(event) {
    if (event.type === 'lostpointercapture' && event.target !== container) return;
    if (!gesture || gesture.id !== event.pointerId) return;
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    const { id, moving, cancelled, captured, lastX, lastY } = gesture;
    gesture = null;
    if (captured && typeof container.hasPointerCapture === 'function' && container.hasPointerCapture(id)) {
      try { container.releasePointerCapture(id); } catch (_) {}
    }
    container.classList.remove('is-pressing', 'is-sliding', 'is-outside');
    container.querySelectorAll('.is-scrub-preview').forEach(el => el.classList.remove('is-scrub-preview'));

    if (!moving || cancelled) return;
    if (event.type === 'pointerup') suppressClickUntil = performance.now() + 420;

    const dropX = Number.isFinite(event.clientX) && event.clientX !== 0 ? event.clientX : lastX;
    const dropY = Number.isFinite(event.clientY) && event.clientY !== 0 ? event.clientY : lastY;
    const target = event.type === 'pointerup' ? findTarget(dropX, dropY) : null;
    if (target) {
      onSelect(target);
      requestAnimationFrame(syncPill);
    } else {
      requestAnimationFrame(syncPill);
    }
  }

  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    container.addEventListener(type, finish);
  }

  container.addEventListener('click', event => {
    if (performance.now() < suppressClickUntil && event.detail !== 0) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(() => requestAnimationFrame(syncPill)).observe(container);
  }
  requestAnimationFrame(syncPill);
}

const alertFiltersEl = document.querySelector('.alert-filters');
if (alertFiltersEl) {
  setupSegmentedScrub(alertFiltersEl, {
    itemSelector: '.filter',
    activeSelector: '.filter.active',
    onSelect: button => selectAlertFilterButton(button),
  });
}

function setupTactileInteractions() {
  const selector = 'button:not(.rule-toggle):not(.lg-wheel-item):not(.lg-select-option), a.outline-btn, a.nav-item';
  let activeEl = null;
  let activePointerId = null;
  let draggedOut = false;
  let suppressClickEl = null;
  let suppressClickUntil = 0;
  let pressRaf = 0;
  let pendingCoords = null;

  function setPressCoords(el, clientX, clientY) {
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
    const py = Math.max(0, Math.min(100, ((clientY - rect.top) / rect.height) * 100));
    el.style.setProperty('--press-x', `${px.toFixed(1)}%`);
    el.style.setProperty('--press-y', `${py.toFixed(1)}%`);
  }

  document.addEventListener('pointerdown', event => {
    if (!event.isPrimary) return;
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    const target = event.target.closest(selector);
    if (!target || target.disabled || target.getAttribute('aria-disabled') === 'true') return;
    if (event.pointerType === 'touch' && target.matches('.nav-item') && matchMedia('(max-width: 900px)').matches) return;
    if (target.closest('.slg-seg-group')) return;

    suppressClickEl = null;
    activeEl = target;
    activePointerId = event.pointerId;
    draggedOut = false;
    if (!target.matches('#assistantFab')) target.classList.add('slg-surface');
    setPressCoords(target, event.clientX, event.clientY);
    target.classList.add('is-pressed');
  });

  document.addEventListener('pointermove', event => {
    if (!activeEl || (activePointerId !== null && event.pointerId !== activePointerId)) return;
    if (activeEl.disabled || activeEl.getAttribute('aria-disabled') === 'true') {
      activeEl.classList.remove('is-pressed');
      activeEl = null;
      activePointerId = null;
      return;
    }
    const rect = activeEl.getBoundingClientRect();
    const pad = event.pointerType === 'touch' ? 10 : 4;
    const inside = event.clientX >= rect.left - pad && event.clientX <= rect.right + pad
      && event.clientY >= rect.top - pad && event.clientY <= rect.bottom + pad;
    if (!inside) {
      draggedOut = true;
      activeEl.classList.remove('is-pressed');
      return;
    }
    if (!draggedOut) {
      pendingCoords = { el: activeEl, x: event.clientX, y: event.clientY };
      if (!pressRaf) {
        pressRaf = requestAnimationFrame(() => {
          pressRaf = 0;
          if (!pendingCoords || !activeEl || pendingCoords.el !== activeEl) return;
          setPressCoords(pendingCoords.el, pendingCoords.x, pendingCoords.y);
          pendingCoords = null;
        });
      }
    }
  });

  const release = event => {
    if (!activeEl) return;
    if (event && event.pointerId !== undefined && activePointerId !== null && event.pointerId !== activePointerId) return;
    if (pressRaf) {
      cancelAnimationFrame(pressRaf);
      pressRaf = 0;
      pendingCoords = null;
    }
    const el = activeEl;
    const wasDraggedOut = draggedOut || event?.type === 'pointercancel';
    el.classList.remove('is-pressed');
    if (wasDraggedOut && !el.matches('#assistantFab')) {
      suppressClickEl = el;
      suppressClickUntil = performance.now() + 360;
    }
    activeEl = null;
    activePointerId = null;
    draggedOut = false;
  };

  window.addEventListener('pointerup', release);
  window.addEventListener('pointercancel', release);
  window.addEventListener('blur', () => release());

  document.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const target = document.activeElement?.closest?.(selector);
    if (!target || target.disabled || target.getAttribute('aria-disabled') === 'true') return;
    if (!target.matches('#assistantFab')) target.classList.add('slg-surface');
    target.style.setProperty('--press-x', '50%');
    target.style.setProperty('--press-y', '50%');
    target.classList.add('is-pressed');
  });

  document.addEventListener('keyup', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    document.querySelectorAll('.is-pressed').forEach(el => {
      if (el !== activeEl) el.classList.remove('is-pressed');
    });
  });

  document.addEventListener('click', event => {
    if (!suppressClickEl || performance.now() > suppressClickUntil) return;
    if (event.target.closest(selector) === suppressClickEl && event.detail !== 0) {
      event.preventDefault();
      event.stopImmediatePropagation();
      suppressClickEl = null;
    }
  }, true);
}

setupTactileInteractions();
setupChartInteractions();

$('deviceSelect').addEventListener('change', refresh); $('priceInput').addEventListener('change', () => { state.priceTouched = true; refresh(); }); $('refreshBtn').addEventListener('click', refresh); window.addEventListener('resize', () => { const rows = currentRows(); drawSparkline(rows); drawPowerChart(rows); drawDailyChart(state.daily); });
$('onBtn').addEventListener('click', () => sendCommand(true)); $('offBtn').addEventListener('click', () => sendCommand(false));
async function createSchedule() { const device = controlDevice(); const value = $('offAt').value; if (!device) return toast('Chưa có thiết bị để đặt lịch.'); if (!value) return toast('Chọn thời điểm tự tắt trước.'); try { const isoRunAt = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value) ? new Date(`${value}:00+07:00`).toISOString() : new Date(value).toISOString(); const response = await controlFetch('/api/schedules', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ device_id:device, action:'OFF', run_at:isoRunAt }) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Không thể đặt lịch'); toast(`Đã đặt lịch tắt lúc ${dateFmt(data.run_at)}.`); $('offAt').value = ''; syncPickerTrigger('offAt'); refresh(); } catch (error) { toast(error.message); } }
async function clearData() { if (!window.confirm('Xóa toàn bộ mẫu đo, cảnh báo và lịch sử lệnh? Model AI sẽ được giữ lại.')) return; try { const response = await fetch('/api/data/clear', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ confirm:'CLEAR' }) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Không thể xóa dữ liệu'); setText('clearDataStatus', `Đã xóa ${Object.values(data.cleared).reduce((sum, value) => sum + value, 0)} bản ghi.`); toast('Đã xóa dữ liệu telemetry.'); refresh(); } catch (error) { toast(error.message); } }
$('scheduleBtn').addEventListener('click', createSchedule); $('clearDataBtn').addEventListener('click', clearData);

function finishPendingCommand(statusState, message) {
  if (state.pendingCommand?.pollTimer) clearTimeout(state.pendingCommand.pollTimer);
  state.pendingCommand = null;
  syncManualControlButtons();
  setCommandFeedback(statusState, message);
}

async function pollCommandAck(commandId) {
  const pending = state.pendingCommand;
  if (!pending || pending.commandId !== commandId) return;

  if (Date.now() >= pending.expiresAt) {
    finishPendingCommand('timeout', 'Hết thời gian chờ ESP32. Chưa xác nhận được trạng thái relay.');
    toast('Hết thời gian chờ phản hồi ACK từ ESP32.');
    return;
  }

  try {
    const res = await fetch(`/api/commands/${encodeURIComponent(commandId)}?device_id=${encodeURIComponent(pending.deviceId)}`, { cache: 'no-store' });
    if (!state.pendingCommand || state.pendingCommand.commandId !== commandId) return;

    if (res.ok) {
      const ack = await res.json();
      if (ack.acked) {
        if (ack.accepted && ack.command_id === commandId && ack.device_id === pending.deviceId && Boolean(ack.relay_on) === pending.targetOn) {
          const stateLabel = ack.relay_on ? 'ON' : 'OFF';
          finishPendingCommand('accepted', `ESP32 đã xác nhận (ACK): Relay ${stateLabel}.`);
          toast(`ESP32 xác nhận lệnh ${stateLabel}.`);
          refresh();
        } else {
          const reasonText = formatAckReason(ack.reason);
          finishPendingCommand('rejected', `Bị từ chối: ${reasonText}.`);
          toast(`Lệnh bị từ chối: ${reasonText}`);
        }
        return;
      }
    }
  } catch (_) {
    // Keep polling until expiry on transient network hiccup
  }

  if (state.pendingCommand && state.pendingCommand.commandId === commandId) {
    state.pendingCommand.pollTimer = setTimeout(() => pollCommandAck(commandId), 550);
  }
}

async function sendCommand(on) {
  if (on && (resettingTrip || limitReport().auto_trip_latched)) return;
  if (state.pendingCommand) return;
  if (!controlKey) return openControlDialog();
  const device = controlDevice();
  if (!device) {
    setCommandFeedback('rejected', 'Chưa có thiết bị để điều khiển.');
    return toast('Chưa có thiết bị để điều khiển.');
  }

  const sentAt = Date.now();
  const expiresAt = sentAt + 8500;
  state.pendingCommand = { commandId: 'submitting', deviceId: device, targetOn: on, sentAt, expiresAt, pollTimer: null };
  syncManualControlButtons();
  setCommandFeedback('waiting', `Đang chờ ESP32 xác nhận lệnh ${on ? 'BẬT' : 'TẮT'} (chờ command_ack)…`);

  try {
    const response = await controlFetch(`/api/commands/${encodeURIComponent(device)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'SET_RELAY', relay_on: on, expires_at: new Date(sentAt + 8000).toISOString() }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Lệnh chưa được chấp nhận');

    const commandId = data.command_id || '';
    state.pendingCommand = { commandId, deviceId: device, targetOn: on, sentAt, expiresAt, pollTimer: null };
    setCommandFeedback('waiting', `Đang chờ ESP32 · Đã gửi lệnh ${on ? 'ON' : 'OFF'} (ID ${commandId.slice(0, 8)}…)`);
    toast(`Đã gửi lệnh ${on ? 'ON' : 'OFF'} · đang chờ ACK từ ESP32`);
    state.pendingCommand.pollTimer = setTimeout(() => pollCommandAck(commandId), 450);
    return Boolean(commandId);
  } catch (error) {
    finishPendingCommand('rejected', `Không thể thực thi: ${error.message}`);
    toast(error.message);
  }
}

function setAssistantStage(stage) {
  const widget = $('assistantWidget');
  const panel = $('assistantPanel');
  const fab = $('assistantFab');
  const backdrop = $('assistantBackdrop');
  const value = Number(stage) === 2 ? 2 : 0;
  const open = value === 2;

  if (!open) {
    if (voiceSession.viewActive) {
      exitVoiceMode({ focusInput: false });
    } else {
      stopAllVoiceAndAudio();
      setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
    }
  }

  widget.dataset.stage = String(value);
  panel.hidden = !open;
  if (backdrop) backdrop.hidden = !(open && window.innerWidth <= 650);
  fab.setAttribute('aria-expanded', String(open));
  fab.setAttribute('aria-label', open ? 'Đóng khung chat' : 'Mở khung chat');
  fab.classList.toggle('open', open);

  if (open) {
    updateChatViewport();
    syncChatEmptyState();
    restoreChatScrollPosition();
    if (isCoarseOrPhoneViewport()) {
      panel.focus({ preventScroll: true });
    } else {
      $('chatInput')?.focus({ preventScroll: true });
    }
  }
}

$('assistantBackdrop')?.addEventListener('click', () => setAssistantStage(0));

function updateChatViewport() {
  const viewport = window.visualViewport;
  const top = viewport ? viewport.offsetTop : 0;
  const height = viewport ? viewport.height : window.innerHeight;
  document.documentElement.style.setProperty('--chat-viewport-top', `${Math.max(0, top)}px`);
  document.documentElement.style.setProperty('--chat-viewport-height', `${Math.max(240, height)}px`);
  const backdrop = $('assistantBackdrop');
  const panel = $('assistantPanel');
  if (backdrop && panel) backdrop.hidden = !(!panel.hidden && window.innerWidth <= 650);
}

function clampAssistantWidgetPosition() {
  const widget = $('assistantWidget');
  if (!widget || !widget.style.left || widget.style.left === 'auto') return;
  const rect = widget.getBoundingClientRect();
  const maxLeft = Math.max(8, window.innerWidth - rect.width - 8);
  const maxTop = Math.max(8, window.innerHeight - rect.height - 8);
  const left = Math.max(8, Math.min(maxLeft, parseFloat(widget.style.left) || rect.left));
  const top = Math.max(8, Math.min(maxTop, parseFloat(widget.style.top) || rect.top));
  widget.style.left = `${left}px`;
  widget.style.top = `${top}px`;
}

window.visualViewport?.addEventListener('resize', updateChatViewport);
window.visualViewport?.addEventListener('scroll', updateChatViewport);
window.addEventListener('resize', () => { updateChatViewport(); clampAssistantWidgetPosition(); });
window.addEventListener('orientationchange', () => { setTimeout(() => { updateChatViewport(); clampAssistantWidgetPosition(); }, 120); });
updateChatViewport();

function setAssistantOpen(open) { setAssistantStage(open ? 2 : 0); }

document.querySelectorAll('[data-chat-prompt]').forEach(button => button.addEventListener('click', () => {
  sendChatMessage(button.dataset.chatPrompt);
}));

$('chatForm').addEventListener('submit', event => {
  event.preventDefault();
  const input = $('chatInput');
  const message = input.value;
  input.value = '';
  sendChatMessage(message);
});

$('voiceOutputBtn').addEventListener('click', () => {
  state.voiceOutput = !state.voiceOutput;
  const btn = $('voiceOutputBtn');
  btn.setAttribute('aria-pressed', String(state.voiceOutput));
  btn.setAttribute('aria-label', state.voiceOutput ? 'Tắt đọc tự động câu trả lời' : 'Bật đọc tự động câu trả lời');
  btn.title = state.voiceOutput ? 'Đọc tự động đang bật' : 'Đọc tự động đang tắt';
  if (!state.voiceOutput) {
    stopChatAudio();
    if (voiceSession.viewActive && (voiceSession.state === 'speaking' || (voiceSession.state === 'processing' && voiceSession.lastReply))) {
      renderVoiceView('done', {
        status: 'Đã tắt đọc tự động',
        prompt: voiceSession.lastTranscript,
        reply: voiceSession.lastReply,
        action: voiceSession.lastAction,
      });
      return;
    }
    if (!voiceSession.viewActive) {
      setAssistantHeaderStatus(state.chatProviderLabel, 'idle');
    }
  }
  announceAssistant(state.voiceOutput ? 'Đã bật đọc tự động' : 'Đã tắt đọc tự động');
});

let suppressFabClickUntil = 0;
const assistantWidget = $('assistantWidget');
const assistantFab = $('assistantFab');

assistantFab.addEventListener('click', () => {
  if (performance.now() < suppressFabClickUntil) return;
  setAssistantStage(Number(assistantWidget.dataset.stage || 0) === 2 ? 0 : 2);
});

assistantFab.addEventListener('pointerdown', event => {
  if (!event.isPrimary) return;
  if (event.pointerType === 'mouse' && event.button !== 0) return;

  const rect = assistantWidget.getBoundingClientRect();
  const startX = event.clientX;
  const startY = event.clientY;
  let moved = false;

  const onMove = moveEvent => {
    const dx = moveEvent.clientX - startX;
    const dy = moveEvent.clientY - startY;
    if (!moved && Math.hypot(dx, dy) > 6) {
      moved = true;
      assistantWidget.classList.add('dragging');
    }
    if (!moved) return;
    const left = Math.max(8, Math.min(window.innerWidth - rect.width - 8, rect.left + dx));
    const top = Math.max(8, Math.min(window.innerHeight - rect.height - 8, rect.top + dy));
    assistantWidget.style.left = `${left}px`;
    assistantWidget.style.top = `${top}px`;
    assistantWidget.style.right = 'auto';
    assistantWidget.style.bottom = 'auto';
    moveEvent.preventDefault();
  };

  const finish = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', finish);
    window.removeEventListener('pointercancel', finish);
    assistantWidget.classList.remove('dragging');
    if (moved) {
      suppressFabClickUntil = performance.now() + 380;
    }
  };

  window.addEventListener('pointermove', onMove, { passive: false });
  window.addEventListener('pointerup', finish);
  window.addEventListener('pointercancel', finish);
});

$('assistantClose').addEventListener('click', () => {
  setAssistantStage(0);
  assistantFab.focus({ preventScroll: true });
});

document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  if (deviceSelectUI.open) return;
  if (!$('lgPickerOverlay')?.hidden) return;
  if (!$('alertModal').hidden) return;
  if ($('assistantPanel').hidden) return;
  event.preventDefault();
  if (voiceSession.viewActive) {
    exitVoiceMode({ focusInput: false });
    if (!isCoarseOrPhoneViewport()) $('voiceBtn')?.focus({ preventScroll: true });
  } else {
    setAssistantStage(0);
    assistantFab.focus({ preventScroll: true });
  }
});

syncChatEmptyState();
setupVoiceInput();
if (window.location.hash === '#assistant' || new URLSearchParams(window.location.search).get('assistant') === 'open') {
  setAssistantStage(2);
}
function weekdaysLabel(value) {
  const days = ['T2','T3','T4','T5','T6','T7','CN'];
  return String(value || '').split(',').filter(Boolean).map(day => days[Number(day)] || day).join(' · ') || '—';
}

function groupRecurringRules(rules) {
  const groups = new Map();
  (rules || []).forEach(rule => {
    const match = String(rule.name || '').match(/^(.*) · (Bật|Tắt)$/);
    const baseName = match ? match[1] : rule.name;
    const key = match ? `${rule.device_id}::${baseName}` : `${rule.device_id}::single:${rule.id}`;
    if (!groups.has(key)) groups.set(key, { name: baseName, device_id: rule.device_id, on: null, off: null });
    const group = groups.get(key);
    if (rule.action === 'ON') group.on = rule; else group.off = rule;
  });
  return [...groups.values()].sort((a, b) => Number((b.on || b.off)?.id || 0) - Number((a.on || a.off)?.id || 0));
}

function renderRecurringScenario(scenario) {
  const on = scenario.on; const off = scenario.off;
  const rules = [on, off].filter(Boolean);
  const enabled = rules.length > 0 && rules.every(rule => Boolean(rule.enabled));
  const ids = rules.map(rule => rule.id).join(',');
  const weekdays = (on || off)?.weekdays || '';
  const next = enabled ? `Lần tới ${dateFmt((on || off)?.next_run_at)}` : 'Đang tạm dừng';
  const onTime = on?.local_time || '—'; const offTime = off?.local_time || '—';
  return `<div class="rule-item" data-rule-id="${ids}">
    <div class="rule-cell name-cell"><span class="clock-icon" aria-hidden="true"></span><strong>${esc(scenario.name)}</strong></div>
    <div class="rule-cell on-time-cell"><span class="rule-time">${esc(onTime)}</span></div>
    <div class="rule-cell off-time-cell"><span class="rule-time">${esc(offTime)}</span></div>
    <div class="rule-cell repeat-cell"><span class="rule-repeat">${esc(weekdaysLabel(weekdays))}</span><span class="rule-next">${esc(next)}</span></div>
    <div class="rule-cell toggle-cell"><div class="rule-toggle-wrap"><button type="button" class="rule-toggle ${enabled ? 'enabled' : ''}" data-ids="${ids}" data-enabled="${enabled ? '1' : '0'}" aria-pressed="${enabled}" aria-label="${enabled ? 'Tạm dừng' : 'Bật lại'} ${esc(scenario.name)}"></button><span class="rule-status"><strong class="${enabled ? 'enabled' : 'paused'}">${enabled ? 'ON' : 'OFF'}</strong><small>${enabled ? 'Đang áp dụng' : 'Tạm dừng'}</small></span></div></div>
    <div class="rule-cell actions-cell"><div class="rule-actions"><button type="button" class="rule-icon-btn rule-edit" data-on-id="${on?.id || ''}" data-off-id="${off?.id || ''}" data-name="${esc(scenario.name)}" title="Sửa kịch bản" aria-label="Sửa kịch bản">✎</button><button type="button" class="rule-icon-btn delete rule-delete" data-ids="${ids}" data-name="${esc(scenario.name)}" title="Xóa kịch bản" aria-label="Xóa kịch bản">⌫</button></div></div>
  </div>`;
}

async function loadRecurringRules() {
  const device = controlDevice();
  const list = $('ruleList');
  const disabled = !state.summary?.web_control_enabled || !device;
  $('ruleSave').disabled = disabled;
  try {
    const response = await fetch('/api/recurring-rules' + (device ? '?device_id=' + encodeURIComponent(device) : ''));
    if (!response.ok) throw new Error('Không tải được kịch bản');
    const rules = await response.json();
    const scenarios = groupRecurringRules(rules);
    state.recurringRules = scenarios;
    setText('ruleCount', `${scenarios.length} kịch bản`);
    list.innerHTML = scenarios.length ? scenarios.map(renderRecurringScenario).join('') : '<div class="rule-empty">Chưa có kịch bản. Hãy tạo lịch bật/tắt đầu tiên.</div>';
  } catch (error) { state.recurringRules = []; setText('ruleCount', '0 kịch bản'); list.innerHTML = `<div class="rule-empty">${esc(error.message)}</div>`; }
}

function resetRuleForm() {
  $('ruleForm').reset();
  state.editingRuleId = null;
  $('ruleSave').innerHTML = '<span>＋</span> Thêm kịch bản';
  syncPickerTrigger('ruleOnTime');
  syncPickerTrigger('ruleOffTime');
}

function editRecurringScenario(scenario, button) {
  const weekdays = (scenario.on || scenario.off)?.weekdays || '';
  $('ruleName').value = scenario.name;
  $('ruleOnTime').value = scenario.on?.local_time || '';
  $('ruleOffTime').value = scenario.off?.local_time || '';
  syncPickerTrigger('ruleOnTime');
  syncPickerTrigger('ruleOffTime');
  document.querySelectorAll('.weekday-picks input').forEach(input => { input.checked = weekdays.split(',').includes(input.value); });
  state.editingRuleId = { on: button.dataset.onId || '', off: button.dataset.offId || '' };
  $('ruleSave').innerHTML = '<span>✓</span> Cập nhật kịch bản';
  $('ruleForm').scrollIntoView({ behavior: 'smooth', block: 'center' });
  $('ruleName').focus();
}

$('ruleForm').addEventListener('submit', async event => {
  event.preventDefault();
  const weekdays = [...document.querySelectorAll('.weekday-picks input:checked')].map(input => Number(input.value));
  if (!weekdays.length) return toast('Chọn ít nhất một thứ trong tuần.');
  const name = $('ruleName').value.trim(); const onTime = $('ruleOnTime').value; const offTime = $('ruleOffTime').value;
  if (!onTime) { toast('Chọn giờ bật tải.'); ($('ruleOnTimeTrigger') || $('ruleOnTime'))?.focus(); return; }
  if (!offTime) { toast('Chọn giờ tắt tải.'); ($('ruleOffTimeTrigger') || $('ruleOffTime'))?.focus(); return; }
  const edit = state.editingRuleId;
  const entries = [{ id:edit?.on, action:'ON', local_time:onTime, name:`${name} · Bật` }, { id:edit?.off, action:'OFF', local_time:offTime, name:`${name} · Tắt` }];
  try {
    const createdIds = [];
    for (const entry of entries) {
      const payload = { device_id:controlDevice(), name:entry.name, action:entry.action, local_time:entry.local_time, weekdays };
      const response = await controlFetch(entry.id ? `/api/recurring-rules/${entry.id}` : '/api/recurring-rules', { method:entry.id ? 'PUT' : 'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Không lưu được kịch bản');
      if (!entry.id && data.id) createdIds.push(data.id);
    }
    resetRuleForm(); toast(edit ? 'Đã cập nhật kịch bản.' : 'Đã thêm kịch bản bật/tắt.'); loadRecurringRules();
  } catch (error) { toast(error.message); }
});
$('ruleList').addEventListener('click', async event => {
  const toggle = event.target.closest('.rule-toggle');
  const edit = event.target.closest('.rule-edit');
  const remove = event.target.closest('.rule-delete');
  if (edit) { const scenario = state.recurringRules.find(item => String(item.on?.id || '') === edit.dataset.onId || String(item.off?.id || '') === edit.dataset.offId); if (scenario) editRecurringScenario(scenario, edit); return; }
  if (remove) {
    if (!window.confirm(`Xóa kịch bản “${remove.dataset.name}”?`)) return;
    try {
      for (const id of remove.dataset.ids.split(',').filter(Boolean)) { const response = await controlFetch('/api/recurring-rules/' + id, { method:'DELETE' }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Không thể xóa kịch bản'); }
      if (remove.dataset.ids.split(',').some(id => String(state.editingRuleId?.on) === id || String(state.editingRuleId?.off) === id)) resetRuleForm();
      toast('Đã xóa kịch bản.'); loadRecurringRules();
    } catch (error) { toast(error.message); }
    return;
  }
  if (!toggle || toggle.disabled) return;
  const prevEnabled = toggle.dataset.enabled === '1';
  const nextEnabled = !prevEnabled;
  const statusBox = toggle.closest('.rule-toggle-wrap')?.querySelector('.rule-status');
  const applyToggleUI = (isOn) => {
    toggle.classList.toggle('enabled', isOn);
    toggle.dataset.enabled = isOn ? '1' : '0';
    toggle.setAttribute('aria-pressed', String(isOn));
    if (statusBox) {
      const strong = statusBox.querySelector('strong');
      const small = statusBox.querySelector('small');
      if (strong) {
        strong.textContent = isOn ? 'ON' : 'OFF';
        strong.className = isOn ? 'enabled' : 'paused';
      }
      if (small) small.textContent = isOn ? 'Đang áp dụng' : 'Tạm dừng';
    }
  };

  toggle.disabled = true;
  toggle.classList.add('pending');
  applyToggleUI(nextEnabled);

  const ids = toggle.dataset.ids.split(',').filter(Boolean);
  const patchedIds = [];
  try {
    for (const id of ids) {
      const response = await controlFetch('/api/recurring-rules/' + id, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Không cập nhật được trạng thái kịch bản');
      patchedIds.push(id);
    }
    toast(nextEnabled ? 'Đã bật lại kịch bản.' : 'Đã tạm dừng kịch bản.');
    loadRecurringRules();
  } catch (error) {
    // Revert visual toggle state immediately on API failure
    applyToggleUI(prevEnabled);
    for (const id of patchedIds) {
      try {
        await controlFetch('/api/recurring-rules/' + id, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: prevEnabled }),
        });
      } catch (_) { /* keep server reconciliation via refresh */ }
    }
    toast(error.message || 'Không cập nhật được kịch bản — đã trở về trạng thái cũ.');
  } finally {
    toggle.disabled = false;
    toggle.classList.remove('pending');
  }
});
/* ==========================================================================
   Liquid Glass Date, Month, Time & DateTime Pickers
   ========================================================================== */
const PICKER_ICON_CALENDAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="16" rx="3.5"/><path d="M8 2.8v3.4M16 2.8v3.4M3.5 9.5h17"/></svg>';
const PICKER_ICON_CLOCK = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3.2 2"/></svg>';
const VI_MONTH_NAMES = ['Tháng 1', 'Tháng 2', 'Tháng 3', 'Tháng 4', 'Tháng 5', 'Tháng 6', 'Tháng 7', 'Tháng 8', 'Tháng 9', 'Tháng 10', 'Tháng 11', 'Tháng 12'];
const VI_WEEKDAYS_MON = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
const PICKER_WHEEL_ROW_H = 36;

const liquidPickerRegistry = new Map();
const pickerSession = {
  entry: null,
  draft: null,
  hourCol: null,
  minuteCol: null,
  directInput: null,
  programmaticScrollUntil: 0,
};

function pad2(value) {
  return String(Math.max(0, Number(value) || 0)).padStart(2, '0');
}

function getVietnamNowParts(at = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Ho_Chi_Minh',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(at);
    const map = Object.fromEntries(parts.map(p => [p.type, Number(p.value)]));
    return {
      year: map.year,
      month: map.month,
      day: map.day,
      hour: map.hour === 24 ? 0 : map.hour,
      minute: map.minute,
    };
  } catch (_) {
    const d = new Date(at.getTime() + 7 * 3600000);
    return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(), hour: d.getUTCHours(), minute: d.getUTCMinutes() };
  }
}

function compareDateParts(a, b) {
  if (a.year !== b.year) return a.year - b.year;
  if (a.month !== b.month) return a.month - b.month;
  return a.day - b.day;
}

function compareDateTimeParts(a, b) {
  const dc = compareDateParts(a, b);
  if (dc !== 0) return dc;
  if (a.hour !== b.hour) return a.hour - b.hour;
  return a.minute - b.minute;
}

function daysInMonth(year, month) {
  return new Date(year, month, 0).getDate();
}

function formatPickerDisplay(mode, raw) {
  const val = String(raw || '').trim();
  if (!val) return '';
  if (mode === 'month') {
    const m = val.match(/^(\d{4})-(\d{2})$/);
    return m ? `${m[2]}/${m[1]}` : val;
  }
  if (mode === 'date') {
    const m = val.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return m ? `${m[3]}/${m[2]}/${m[1]}` : val;
  }
  if (mode === 'time') {
    const m = val.match(/^(\d{2}):(\d{2})$/);
    return m ? `${m[1]}:${m[2]}` : val;
  }
  if (mode === 'datetime') {
    const m = val.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
    return m ? `${m[3]}/${m[2]}/${m[1]} · ${m[4]}:${m[5]}` : val;
  }
  return val;
}

function parsePickerValue(mode, raw, requireFuture = false) {
  const now = getVietnamNowParts();
  const val = String(raw || '').trim();

  if (mode === 'month') {
    const m = val.match(/^(\d{4})-(\d{2})$/);
    const year = m ? Number(m[1]) : now.year;
    const month = m ? Math.min(12, Math.max(1, Number(m[2]))) : now.month;
    return { year, month, viewYear: year };
  }

  if (mode === 'date') {
    const m = val.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    const year = m ? Number(m[1]) : now.year;
    const month = m ? Math.min(12, Math.max(1, Number(m[2]))) : now.month;
    const day = m ? Math.min(daysInMonth(year, month), Math.max(1, Number(m[3]))) : now.day;
    return { year, month, day, viewYear: year, viewMonth: month };
  }

  if (mode === 'time') {
    const m = val.match(/^(\d{2}):(\d{2})$/);
    const hour = m ? Math.min(23, Math.max(0, Number(m[1]))) : now.hour;
    const minute = m ? Math.min(59, Math.max(0, Number(m[2]))) : now.minute;
    return { hour, minute, timeValid: true };
  }

  // datetime
  const m = val.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (m) {
    const year = Number(m[1]);
    const month = Math.min(12, Math.max(1, Number(m[2])));
    const day = Math.min(daysInMonth(year, month), Math.max(1, Number(m[3])));
    const hour = Math.min(23, Math.max(0, Number(m[4])));
    const minute = Math.min(59, Math.max(0, Number(m[5])));
    const saved = { year, month, day, hour, minute, viewYear: year, viewMonth: month, timeValid: true };
    if (!requireFuture || compareDateTimeParts(saved, now) > 0) return saved;
  }
  return { ...now, viewYear: now.year, viewMonth: now.month, timeValid: true };
}

function serializePickerDraft(mode, draft) {
  if (mode === 'month') return `${draft.year}-${pad2(draft.month)}`;
  if (mode === 'date') return `${draft.year}-${pad2(draft.month)}-${pad2(draft.day)}`;
  if (mode === 'time') return `${pad2(draft.hour)}:${pad2(draft.minute)}`;
  if (mode === 'datetime') return `${draft.year}-${pad2(draft.month)}-${pad2(draft.day)}T${pad2(draft.hour)}:${pad2(draft.minute)}`;
  return '';
}

function syncPickerTrigger(id) {
  const entry = liquidPickerRegistry.get(id);
  if (!entry) return;
  const formatted = formatPickerDisplay(entry.mode, entry.input.value);
  const valEl = entry.trigger.querySelector('.lg-picker-value');
  if (valEl) valEl.textContent = formatted || entry.placeholder;
  entry.trigger.classList.toggle('is-placeholder', !formatted);
  entry.trigger.setAttribute('aria-label', formatted ? `${entry.title}: ${formatted}` : `${entry.title}: ${entry.placeholder}`);
}

function syncAllPickerTriggers() {
  liquidPickerRegistry.forEach((_entry, id) => syncPickerTrigger(id));
}

function setPickerError(message) {
  const errEl = $('lgPickerError');
  if (!errEl) return;
  errEl.textContent = message || '';
  errEl.hidden = !message;
}

function positionPickerPopover(trigger) {
  const sheet = $('lgPickerSheet');
  if (!sheet || !trigger) return;
  if (window.innerWidth <= 650) {
    sheet.style.left = '';
    sheet.style.top = '';
    delete sheet.dataset.placement;
    return;
  }
  const rect = trigger.getBoundingClientRect();
  const sheetW = sheet.offsetWidth || (pickerSession.entry?.mode === 'daterange' ? 656 : pickerSession.entry?.mode === 'datetime' ? 356 : 332);
  const sheetH = sheet.offsetHeight || 380;
  const margin = 12;
  const gap = 8;

  const spaceBelow = window.innerHeight - rect.bottom - margin;
  const spaceAbove = rect.top - margin;
  let top = rect.bottom + gap;
  let placement = 'bottom';

  if (spaceBelow < sheetH && spaceAbove > spaceBelow) {
    top = rect.top - sheetH - gap;
    placement = 'top';
  }
  top = Math.max(margin, Math.min(window.innerHeight - sheetH - margin, top));
  const left = Math.max(margin, Math.min(window.innerWidth - sheetW - margin, rect.left));

  sheet.dataset.placement = placement;
  sheet.style.left = `${Math.round(left)}px`;
  sheet.style.top = `${Math.round(top)}px`;
}

function buildCalendarSection(entry, draft) {
  const wrap = document.createElement('div');
  wrap.className = 'lg-cal-section';
  const now = getVietnamNowParts();

  const nav = document.createElement('div');
  nav.className = 'lg-cal-nav';
  const prevBtn = document.createElement('button');
  prevBtn.type = 'button';
  prevBtn.className = 'lg-cal-nav-btn';
  prevBtn.setAttribute('aria-label', 'Tháng trước');
  prevBtn.textContent = '‹';
  const titleEl = document.createElement('div');
  titleEl.className = 'lg-cal-title';
  titleEl.textContent = `${VI_MONTH_NAMES[draft.viewMonth - 1]}, ${draft.viewYear}`;
  const nextBtn = document.createElement('button');
  nextBtn.type = 'button';
  nextBtn.className = 'lg-cal-nav-btn';
  nextBtn.setAttribute('aria-label', 'Tháng sau');
  nextBtn.textContent = '›';

  const shiftMonth = (delta) => {
    draft.viewMonth += delta;
    if (draft.viewMonth < 1) { draft.viewMonth = 12; draft.viewYear -= 1; }
    if (draft.viewMonth > 12) { draft.viewMonth = 1; draft.viewYear += 1; }
    renderPickerBody();
  };
  prevBtn.addEventListener('click', () => shiftMonth(-1));
  nextBtn.addEventListener('click', () => shiftMonth(1));
  nav.append(prevBtn, titleEl, nextBtn);
  wrap.appendChild(nav);

  const wkRow = document.createElement('div');
  wkRow.className = 'lg-cal-weekdays';
  wkRow.setAttribute('aria-hidden', 'true');
  VI_WEEKDAYS_MON.forEach(d => {
    const s = document.createElement('span');
    s.textContent = d;
    wkRow.appendChild(s);
  });
  wrap.appendChild(wkRow);

  const grid = document.createElement('div');
  grid.className = 'lg-cal-grid';
  grid.setAttribute('role', 'grid');
  grid.setAttribute('aria-label', `${VI_MONTH_NAMES[draft.viewMonth - 1]}, ${draft.viewYear}`);

  const firstWeekday = (new Date(draft.viewYear, draft.viewMonth - 1, 1).getDay() + 6) % 7; // Monday = 0
  const curDays = daysInMonth(draft.viewYear, draft.viewMonth);
  const prevMonth = draft.viewMonth === 1 ? 12 : draft.viewMonth - 1;
  const prevYear = draft.viewMonth === 1 ? draft.viewYear - 1 : draft.viewYear;
  const prevDays = daysInMonth(prevYear, prevMonth);
  const nextMonth = draft.viewMonth === 12 ? 1 : draft.viewMonth + 1;
  const nextYear = draft.viewMonth === 12 ? draft.viewYear + 1 : draft.viewYear;

  const totalCells = firstWeekday + curDays > 35 ? 42 : 35;
  for (let i = 0; i < totalCells; i += 1) {
    let y = draft.viewYear;
    let m = draft.viewMonth;
    let d = i - firstWeekday + 1;
    let outside = false;
    if (d < 1) {
      y = prevYear; m = prevMonth; d = prevDays + d; outside = true;
    } else if (d > curDays) {
      y = nextYear; m = nextMonth; d = d - curDays; outside = true;
    }

    const cellParts = { year: y, month: m, day: d };
    const isToday = compareDateParts(cellParts, now) === 0;
    const isSelected = compareDateParts(cellParts, draft) === 0;
    const isDisabled = Boolean(entry.requireFuture && compareDateParts(cellParts, now) < 0);

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lg-cal-day';
    if (outside) btn.classList.add('is-outside');
    if (isToday) btn.classList.add('is-today');
    if (isSelected) btn.classList.add('is-selected');
    btn.disabled = isDisabled;
    btn.textContent = String(d);
    btn.setAttribute('aria-label', `${pad2(d)}/${pad2(m)}/${y}${isToday ? ', hôm nay' : ''}`);
    btn.setAttribute('aria-pressed', String(isSelected));
    btn.dataset.dateKey = `${y}-${pad2(m)}-${pad2(d)}`;

    btn.addEventListener('click', () => {
      draft.year = y;
      draft.month = m;
      draft.day = d;
      draft.viewYear = y;
      draft.viewMonth = m;
      setPickerError('');
      renderPickerBody({ focusDateKey: btn.dataset.dateKey });
    });

    btn.addEventListener('keydown', event => {
      const moveMap = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
      if (event.key === 'PageUp') { event.preventDefault(); shiftMonth(-1); return; }
      if (event.key === 'PageDown') { event.preventDefault(); shiftMonth(1); return; }
      if (!(event.key in moveMap)) return;
      event.preventDefault();
      const nextDate = new Date(y, m - 1, d + moveMap[event.key]);
      const cand = { year: nextDate.getFullYear(), month: nextDate.getMonth() + 1, day: nextDate.getDate() };
      if (entry.requireFuture && compareDateParts(cand, now) < 0) return;
      draft.year = cand.year;
      draft.month = cand.month;
      draft.day = cand.day;
      draft.viewYear = cand.year;
      draft.viewMonth = cand.month;
      setPickerError('');
      renderPickerBody({ focusDateKey: `${cand.year}-${pad2(cand.month)}-${pad2(cand.day)}` });
    });

    grid.appendChild(btn);
  }
  wrap.appendChild(grid);

  const quick = document.createElement('div');
  quick.className = 'lg-cal-quick-row';
  const todayBtn = document.createElement('button');
  todayBtn.type = 'button';
  todayBtn.className = 'lg-cal-today-btn';
  todayBtn.textContent = 'Hôm nay';
  todayBtn.addEventListener('click', () => {
    const freshNow = getVietnamNowParts();
    draft.year = freshNow.year;
    draft.month = freshNow.month;
    draft.day = freshNow.day;
    draft.viewYear = freshNow.year;
    draft.viewMonth = freshNow.month;
    if (entry.mode === 'datetime' && entry.requireFuture) {
      draft.hour = freshNow.hour;
      draft.minute = freshNow.minute;
      draft.timeValid = true;
    }
    setPickerError('');
    renderPickerBody({ focusDateKey: `${draft.year}-${pad2(draft.month)}-${pad2(draft.day)}` });
  });

  const preview = document.createElement('span');
  preview.className = 'lg-cal-preview';
  preview.textContent = `${pad2(draft.day)}/${pad2(draft.month)}/${draft.year}`;

  quick.append(todayBtn, preview);
  wrap.appendChild(quick);
  return wrap;
}

function buildMonthSection(draft) {
  const wrap = document.createElement('div');
  wrap.className = 'lg-cal-section';
  const now = getVietnamNowParts();

  const nav = document.createElement('div');
  nav.className = 'lg-cal-nav';
  const prevBtn = document.createElement('button');
  prevBtn.type = 'button';
  prevBtn.className = 'lg-cal-nav-btn';
  prevBtn.setAttribute('aria-label', 'Năm trước');
  prevBtn.textContent = '‹';
  const titleEl = document.createElement('div');
  titleEl.className = 'lg-cal-title';
  titleEl.textContent = `Năm ${draft.viewYear}`;
  const nextBtn = document.createElement('button');
  nextBtn.type = 'button';
  nextBtn.className = 'lg-cal-nav-btn';
  nextBtn.setAttribute('aria-label', 'Năm sau');
  nextBtn.textContent = '›';

  prevBtn.addEventListener('click', () => { draft.viewYear -= 1; renderPickerBody(); });
  nextBtn.addEventListener('click', () => { draft.viewYear += 1; renderPickerBody(); });
  nav.append(prevBtn, titleEl, nextBtn);
  wrap.appendChild(nav);

  const grid = document.createElement('div');
  grid.className = 'lg-month-grid';
  for (let m = 1; m <= 12; m += 1) {
    const isToday = draft.viewYear === now.year && m === now.month;
    const isSelected = draft.viewYear === draft.year && m === draft.month;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lg-month-cell';
    if (isToday) btn.classList.add('is-today');
    if (isSelected) btn.classList.add('is-selected');
    btn.textContent = VI_MONTH_NAMES[m - 1];
    btn.setAttribute('aria-pressed', String(isSelected));
    btn.dataset.monthKey = `${draft.viewYear}-${pad2(m)}`;
    btn.addEventListener('click', () => {
      draft.year = draft.viewYear;
      draft.month = m;
      setPickerError('');
      renderPickerBody({ focusMonthKey: btn.dataset.monthKey });
    });
    grid.appendChild(btn);
  }
  wrap.appendChild(grid);

  const quick = document.createElement('div');
  quick.className = 'lg-cal-quick-row';
  const thisMonthBtn = document.createElement('button');
  thisMonthBtn.type = 'button';
  thisMonthBtn.className = 'lg-cal-today-btn';
  thisMonthBtn.textContent = 'Tháng này';
  thisMonthBtn.addEventListener('click', () => {
    const freshNow = getVietnamNowParts();
    draft.year = freshNow.year;
    draft.month = freshNow.month;
    draft.viewYear = freshNow.year;
    setPickerError('');
    renderPickerBody({ focusMonthKey: `${draft.year}-${pad2(draft.month)}` });
  });
  const preview = document.createElement('span');
  preview.className = 'lg-cal-preview';
  preview.textContent = `${pad2(draft.month)}/${draft.year}`;
  quick.append(thisMonthBtn, preview);
  wrap.appendChild(quick);
  return wrap;
}

function updateWheelActiveItem(col, value) {
  if (!col) return;
  col.querySelectorAll('.lg-wheel-item').forEach(btn => {
    const active = Number(btn.dataset.val) === value;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-selected', String(active));
  });
}

function scrollWheelToValue(col, value, smooth = false) {
  if (!col) return;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  pickerSession.programmaticScrollUntil = performance.now() + (smooth && !reduced ? 340 : 100);
  col.scrollTo({ top: value * PICKER_WHEEL_ROW_H, behavior: smooth && !reduced ? 'smooth' : 'auto' });
  updateWheelActiveItem(col, value);
}

function parseDirectTimeString(raw) {
  const trimmed = String(raw || '').trim();
  let hStr = '';
  let mStr = '';
  const colonMatch = trimmed.match(/^(\d{1,2})\s*:\s*(\d{1,2})$/);
  const compactMatch = trimmed.match(/^(\d{2})(\d{2})$/);
  if (colonMatch) {
    hStr = colonMatch[1];
    mStr = colonMatch[2];
  } else if (compactMatch) {
    hStr = compactMatch[1];
    mStr = compactMatch[2];
  } else {
    return null;
  }
  const hour = Number(hStr);
  const minute = Number(mStr);
  if (!Number.isInteger(hour) || !Number.isInteger(minute) || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return null;
  }
  return { hour, minute };
}

function buildTimeSection(entry, draft) {
  const wrap = document.createElement('div');
  wrap.className = `lg-time-section${entry.mode === 'time' ? ' is-standalone' : ''}`;

  const top = document.createElement('div');
  top.className = 'lg-time-top';
  const lbl = document.createElement('label');
  lbl.setAttribute('for', 'lgTimeDirectInput');
  lbl.textContent = 'Nhập trực tiếp (24h)';
  const direct = document.createElement('input');
  direct.id = 'lgTimeDirectInput';
  direct.className = 'lg-time-direct-input';
  direct.type = 'text';
  direct.inputMode = 'numeric';
  direct.maxLength = 5;
  direct.autocomplete = 'off';
  direct.placeholder = 'HH:mm';
  direct.value = `${pad2(draft.hour)}:${pad2(draft.minute)}`;
  pickerSession.directInput = direct;
  top.append(lbl, direct);
  wrap.appendChild(top);

  if (entry.requireFuture) {
    const shortcuts = document.createElement('div');
    shortcuts.className = 'lg-cal-quick-row';
    shortcuts.style.flexWrap = 'wrap';
    for (const minutes of [5, 15, 30, 60]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'lg-cal-today-btn';
      button.style.flex = '1';
      button.textContent = minutes === 60 ? '+1 giờ' : '+' + minutes + 'p';
      button.setAttribute('aria-label', 'Chọn giờ hiện tại cộng ' + minutes + ' phút');
      button.addEventListener('click', () => {
        const next = getVietnamNowParts(new Date(Date.now() + minutes * 60000));
        Object.assign(draft, next, { viewYear: next.year, viewMonth: next.month, timeValid: true });
        setPickerError('');
        renderPickerBody();
      });
      shortcuts.appendChild(button);
    }
    wrap.appendChild(shortcuts);
  }

  const wheelsWrap = document.createElement('div');
  wheelsWrap.className = 'lg-time-wheels-wrap';
  const band = document.createElement('div');
  band.className = 'lg-wheel-band';
  band.setAttribute('aria-hidden', 'true');
  wheelsWrap.appendChild(band);

  const makeWheel = (title, maxVal, key) => {
    const colWrap = document.createElement('div');
    colWrap.className = 'lg-wheel-col-wrap';
    const heading = document.createElement('span');
    heading.className = 'lg-wheel-heading';
    heading.textContent = title;
    const col = document.createElement('div');
    col.className = 'lg-wheel-col';
    col.setAttribute('role', 'listbox');
    col.setAttribute('aria-label', title);
    col.tabIndex = 0;

    for (let i = 0; i <= maxVal; i += 1) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lg-wheel-item';
      btn.role = 'option';
      btn.dataset.val = String(i);
      btn.textContent = pad2(i);
      btn.tabIndex = -1;
      btn.addEventListener('click', () => {
        draft[key] = i;
        draft.timeValid = true;
        direct.value = `${pad2(draft.hour)}:${pad2(draft.minute)}`;
        direct.classList.remove('is-invalid');
        setPickerError('');
        scrollWheelToValue(col, i, true);
      });
      col.appendChild(btn);
    }

    let snapTimer = null;
    col.addEventListener('scroll', () => {
      if (performance.now() < pickerSession.programmaticScrollUntil) return;
      const idx = Math.max(0, Math.min(maxVal, Math.round(col.scrollTop / PICKER_WHEEL_ROW_H)));
      if (draft[key] !== idx) {
        draft[key] = idx;
        draft.timeValid = true;
        updateWheelActiveItem(col, idx);
        direct.value = `${pad2(draft.hour)}:${pad2(draft.minute)}`;
        direct.classList.remove('is-invalid');
        setPickerError('');
      }
      clearTimeout(snapTimer);
      snapTimer = setTimeout(() => {
        const finalIdx = Math.max(0, Math.min(maxVal, Math.round(col.scrollTop / PICKER_WHEEL_ROW_H)));
        draft[key] = finalIdx;
        updateWheelActiveItem(col, finalIdx);
      }, 90);
    }, { passive: true });

    col.addEventListener('keydown', event => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      event.preventDefault();
      const next = (draft[key] + (event.key === 'ArrowDown' ? 1 : -1) + (maxVal + 1)) % (maxVal + 1);
      draft[key] = next;
      draft.timeValid = true;
      direct.value = `${pad2(draft.hour)}:${pad2(draft.minute)}`;
      direct.classList.remove('is-invalid');
      setPickerError('');
      scrollWheelToValue(col, next, true);
    });

    colWrap.append(heading, col);
    return { colWrap, col };
  };

  const hourWheel = makeWheel('Giờ', 23, 'hour');
  const sep = document.createElement('span');
  sep.className = 'lg-wheel-sep';
  sep.setAttribute('aria-hidden', 'true');
  sep.textContent = ':';
  const minuteWheel = makeWheel('Phút', 59, 'minute');

  pickerSession.hourCol = hourWheel.col;
  pickerSession.minuteCol = minuteWheel.col;
  wheelsWrap.append(hourWheel.colWrap, sep, minuteWheel.colWrap);
  wrap.appendChild(wheelsWrap);

  direct.addEventListener('input', () => {
    const cleaned = direct.value.replace(/[^\d:]/g, '');
    if (cleaned !== direct.value) direct.value = cleaned;
    const parsed = parseDirectTimeString(cleaned);
    if (parsed) {
      draft.hour = parsed.hour;
      draft.minute = parsed.minute;
      draft.timeValid = true;
      direct.classList.remove('is-invalid');
      setPickerError('');
      scrollWheelToValue(hourWheel.col, parsed.hour, true);
      scrollWheelToValue(minuteWheel.col, parsed.minute, true);
    } else {
      draft.timeValid = false;
      if (cleaned.length >= 4) {
        direct.classList.add('is-invalid');
        setPickerError('Giờ phải từ 00–23 và phút từ 00–59 (ví dụ 14:30).');
      }
    }
  });

  direct.addEventListener('blur', () => {
    const parsed = parseDirectTimeString(direct.value);
    if (parsed) {
      draft.hour = parsed.hour;
      draft.minute = parsed.minute;
      draft.timeValid = true;
      direct.value = `${pad2(parsed.hour)}:${pad2(parsed.minute)}`;
      direct.classList.remove('is-invalid');
      setPickerError('');
    } else {
      draft.timeValid = false;
      direct.classList.add('is-invalid');
      setPickerError('Giờ phải từ 00–23 và phút từ 00–59 (ví dụ 14:30).');
    }
  });

  direct.addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      applyLiquidPicker();
    }
  });

  return wrap;
}

function parseIsoParts(isoDate) {
  const m = String(isoDate || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return null;
  return { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) };
}

function partsToIso(parts) {
  return `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)}`;
}

function buildDateRangeSection(draft) {
  const wrap = document.createElement('div');
  wrap.className = 'lg-cal-section';
  const now = getVietnamNowParts();
  const todayIso = partsToIso(now);

  // Quick presets: 7 ngày qua, 15 ngày qua, 30 ngày qua
  const presetsRow = document.createElement('div');
  presetsRow.className = 'lg-range-presets';
  [
    { label: '7 ngày qua', days: 7 },
    { label: '15 ngày qua', days: 15 },
    { label: '30 ngày qua', days: 30 },
  ].forEach(preset => {
    const startCandidate = shiftIsoDate(todayIso, -(preset.days - 1));
    const active = draft.startIso === startCandidate && draft.endIso === todayIso;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `lg-range-preset-btn${active ? ' is-active' : ''}`;
    btn.textContent = preset.label;
    btn.addEventListener('click', () => {
      draft.startIso = startCandidate;
      draft.endIso = todayIso;
      const sp = parseIsoParts(startCandidate);
      if (sp) {
        draft.viewYear = sp.year;
        draft.viewMonth = sp.month;
      }
      setPickerError('');
      renderPickerBody();
    });
    presetsRow.appendChild(btn);
  });
  wrap.appendChild(presetsRow);
  setupSegmentedScrub(presetsRow, {
    itemSelector: '.lg-range-preset-btn',
    activeSelector: '.lg-range-preset-btn.is-active',
    onSelect: btn => btn.click(),
  });

  // Month navigation header
  const isMobile = window.innerWidth <= 650;
  const nav = document.createElement('div');
  nav.className = 'lg-range-nav';
  const prevBtn = document.createElement('button');
  prevBtn.type = 'button';
  prevBtn.className = 'lg-cal-nav-btn';
  prevBtn.setAttribute('aria-label', 'Tháng trước');
  prevBtn.textContent = '‹';
  const nextBtn = document.createElement('button');
  nextBtn.type = 'button';
  nextBtn.className = 'lg-cal-nav-btn';
  nextBtn.setAttribute('aria-label', 'Tháng sau');
  nextBtn.textContent = '›';

  const shiftMonth = delta => {
    draft.viewMonth += delta;
    if (draft.viewMonth < 1) { draft.viewMonth = 12; draft.viewYear -= 1; }
    if (draft.viewMonth > 12) { draft.viewMonth = 1; draft.viewYear += 1; }
    renderPickerBody();
  };
  prevBtn.addEventListener('click', () => shiftMonth(-1));
  nextBtn.addEventListener('click', () => shiftMonth(1));

  const rightMonth = draft.viewMonth === 12 ? 1 : draft.viewMonth + 1;
  const rightYear = draft.viewMonth === 12 ? draft.viewYear + 1 : draft.viewYear;
  const navTitle = document.createElement('div');
  navTitle.className = 'lg-cal-title';
  navTitle.textContent = isMobile
    ? `${VI_MONTH_NAMES[draft.viewMonth - 1]}, ${draft.viewYear}`
    : `${VI_MONTH_NAMES[draft.viewMonth - 1]} ${draft.viewYear} — ${VI_MONTH_NAMES[rightMonth - 1]} ${rightYear}`;
  nav.append(prevBtn, navTitle, nextBtn);
  wrap.appendChild(nav);

  const monthsWrap = document.createElement('div');
  monthsWrap.className = 'lg-range-months';
  const monthsToShow = isMobile
    ? [{ year: draft.viewYear, month: draft.viewMonth }]
    : [{ year: draft.viewYear, month: draft.viewMonth }, { year: rightYear, month: rightMonth }];

  monthsToShow.forEach(({ year, month }) => {
    const col = document.createElement('div');
    col.className = 'lg-range-month-col';
    if (!isMobile) {
      const mTitle = document.createElement('div');
      mTitle.className = 'lg-range-month-title';
      mTitle.textContent = `${VI_MONTH_NAMES[month - 1]}, ${year}`;
      col.appendChild(mTitle);
    }

    const wkRow = document.createElement('div');
    wkRow.className = 'lg-cal-weekdays';
    wkRow.setAttribute('aria-hidden', 'true');
    VI_WEEKDAYS_MON.forEach(d => {
      const s = document.createElement('span');
      s.textContent = d;
      wkRow.appendChild(s);
    });
    col.appendChild(wkRow);

    const grid = document.createElement('div');
    grid.className = 'lg-cal-grid';
    grid.setAttribute('role', 'grid');
    grid.setAttribute('aria-label', `${VI_MONTH_NAMES[month - 1]}, ${year}`);

    const firstWeekday = (new Date(year, month - 1, 1).getDay() + 6) % 7;
    const curDays = daysInMonth(year, month);
    const totalCells = firstWeekday + curDays > 35 ? 42 : 35;

    for (let i = 0; i < totalCells; i += 1) {
      const dayNum = i - firstWeekday + 1;
      if (dayNum < 1 || dayNum > curDays) {
        const spacer = document.createElement('span');
        spacer.setAttribute('aria-hidden', 'true');
        grid.appendChild(spacer);
        continue;
      }
      const key = `${year}-${pad2(month)}-${pad2(dayNum)}`;
      const isToday = key === todayIso;
      const isStart = key === draft.startIso;
      const isEnd = key === (draft.endIso || draft.startIso);
      const inRange = Boolean(draft.startIso && draft.endIso && key > draft.startIso && key < draft.endIso);

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lg-cal-day';
      if (isToday) btn.classList.add('is-today');
      if (inRange) btn.classList.add('is-in-range');
      if (isStart) btn.classList.add('is-range-start');
      if (isEnd) btn.classList.add('is-range-end');
      btn.textContent = String(dayNum);
      btn.dataset.dateKey = key;
      btn.setAttribute('aria-label', `${pad2(dayNum)}/${pad2(month)}/${year}${isToday ? ', hôm nay' : ''}`);
      btn.setAttribute('aria-pressed', String(isStart || isEnd || inRange));

      btn.addEventListener('click', () => {
        if (!draft.startIso || draft.endIso) {
          draft.startIso = key;
          draft.endIso = null;
        } else if (key < draft.startIso) {
          draft.endIso = draft.startIso;
          draft.startIso = key;
        } else {
          draft.endIso = key;
        }
        setPickerError('');
        renderPickerBody({ focusDateKey: key });
      });
      grid.appendChild(btn);
    }

    col.appendChild(grid);
    monthsWrap.appendChild(col);
  });
  wrap.appendChild(monthsWrap);

  const summary = document.createElement('div');
  summary.className = 'lg-range-summary';
  const effEnd = draft.endIso || draft.startIso;
  const startLabel = draft.startIso ? formatIsoDateVn(draft.startIso) : '—';
  const endLabel = draft.endIso ? formatIsoDateVn(draft.endIso) : (draft.startIso ? `${formatIsoDateVn(draft.startIso)} (chọn ngày cuối)` : '—');
  let spanDays = 0;
  if (draft.startIso && effEnd) {
    const sDt = new Date(`${draft.startIso}T00:00:00Z`);
    const eDt = new Date(`${effEnd}T00:00:00Z`);
    spanDays = Math.round((eDt - sDt) / 86400000) + 1;
  }
  summary.innerHTML = `<span>${esc(startLabel)} → ${esc(endLabel)}</span><b>${spanDays > 0 ? `${spanDays} ngày` : ''}</b>`;
  wrap.appendChild(summary);
  return wrap;
}

function renderPickerBody(focusOpts = {}) {
  const body = $('lgPickerBody');
  const entry = pickerSession.entry;
  const draft = pickerSession.draft;
  if (!body || !entry || !draft) return;

  body.innerHTML = '';
  pickerSession.hourCol = null;
  pickerSession.minuteCol = null;
  pickerSession.directInput = null;

  if (entry.mode === 'daterange') {
    body.appendChild(buildDateRangeSection(draft));
  } else if (entry.mode === 'month') {
    body.appendChild(buildMonthSection(draft));
  } else if (entry.mode === 'date') {
    body.appendChild(buildCalendarSection(entry, draft));
  } else if (entry.mode === 'time') {
    body.appendChild(buildTimeSection(entry, draft));
  } else if (entry.mode === 'datetime') {
    body.appendChild(buildCalendarSection(entry, draft));
    body.appendChild(buildTimeSection(entry, draft));
  }

  requestAnimationFrame(() => {
    if (pickerSession.hourCol) scrollWheelToValue(pickerSession.hourCol, draft.hour, false);
    if (pickerSession.minuteCol) scrollWheelToValue(pickerSession.minuteCol, draft.minute, false);
    positionPickerPopover(entry.trigger);
    if (focusOpts.focusDateKey) {
      body.querySelector(`.lg-cal-day[data-date-key="${focusOpts.focusDateKey}"]`)?.focus({ preventScroll: true });
    } else if (focusOpts.focusMonthKey) {
      body.querySelector(`.lg-month-cell[data-month-key="${focusOpts.focusMonthKey}"]`)?.focus({ preventScroll: true });
    }
  });
}

function openLiquidPicker(entry) {
  const overlay = $('lgPickerOverlay');
  const sheet = $('lgPickerSheet');
  if (!overlay || !sheet) return;

  if (pickerSession.entry && pickerSession.entry !== entry) {
    pickerSession.entry.trigger.setAttribute('aria-expanded', 'false');
  }

  pickerSession.entry = entry;
  if (entry.mode === 'daterange') {
    ensureCostRange();
    const sp = parseIsoParts(state.rangeStart) || getVietnamNowParts();
    pickerSession.draft = {
      startIso: state.rangeStart,
      endIso: state.rangeEnd,
      viewYear: sp.year,
      viewMonth: sp.month,
    };
  } else {
    pickerSession.draft = parsePickerValue(entry.mode, entry.input.value, Boolean(entry.requireFuture));
  }

  sheet.dataset.mode = entry.mode;
  setText('lgPickerTitle', entry.title);
  const sub = $('lgPickerSubtitle');
  if (sub) {
    sub.textContent = entry.subtitle || '';
    sub.hidden = !entry.subtitle;
  }
  const tz = $('lgPickerTz');
  if (tz) tz.hidden = !entry.showTz;
  setPickerError('');

  entry.trigger.setAttribute('aria-expanded', 'true');
  overlay.hidden = false;
  renderPickerBody();

  requestAnimationFrame(() => {
    positionPickerPopover(entry.trigger);
    if (isCoarseOrPhoneViewport()) {
      sheet.focus({ preventScroll: true });
    } else if (entry.mode === 'time' && pickerSession.directInput) {
      pickerSession.directInput.focus({ preventScroll: true });
      pickerSession.directInput.select();
    } else {
      const preferred = sheet.querySelector('.lg-cal-day.is-selected, .lg-month-cell.is-selected') || sheet;
      preferred.focus({ preventScroll: true });
    }
  });
}

function closeLiquidPicker({ restoreFocus = true } = {}) {
  const overlay = $('lgPickerOverlay');
  const prevEntry = pickerSession.entry;
  if (overlay) overlay.hidden = true;
  setPickerError('');
  if (prevEntry) {
    prevEntry.trigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) {
      requestAnimationFrame(() => prevEntry.trigger.focus({ preventScroll: true }));
    }
  }
  pickerSession.entry = null;
  pickerSession.draft = null;
  pickerSession.hourCol = null;
  pickerSession.minuteCol = null;
  pickerSession.directInput = null;
}

function applyLiquidPicker() {
  const entry = pickerSession.entry;
  const draft = pickerSession.draft;
  if (!entry || !draft) return;

  if (entry.mode === 'daterange') {
    if (!draft.startIso) {
      setPickerError('Hãy chọn ít nhất một ngày.');
      return;
    }
    const nextStart = draft.startIso;
    const nextEnd = draft.endIso || draft.startIso;
    state.rangeStart = nextStart;
    state.rangeEnd = nextEnd;
    state.rangeSet = true;
    state.rangeInitialized = true;
    if ($('rangeStart')) $('rangeStart').value = nextStart;
    if ($('rangeEnd')) $('rangeEnd').value = nextEnd;
    syncCostRangeTrigger();
    closeLiquidPicker({ restoreFocus: true });
    refresh();
    return;
  }

  if (entry.mode === 'time' || entry.mode === 'datetime') {
    if (pickerSession.directInput) {
      const parsed = parseDirectTimeString(pickerSession.directInput.value);
      if (!parsed) {
        pickerSession.directInput.classList.add('is-invalid');
        setPickerError('Giờ phải từ 00–23 và phút từ 00–59 (ví dụ 14:30).');
        pickerSession.directInput.focus();
        return;
      }
      draft.hour = parsed.hour;
      draft.minute = parsed.minute;
      draft.timeValid = true;
    }
  }

  if (entry.mode === 'datetime' && entry.requireFuture) {
    const freshNow = getVietnamNowParts();
    if (compareDateTimeParts(draft, freshNow) <= 0) {
      setPickerError('Thời gian hẹn tắt phải ở tương lai (theo giờ Việt Nam UTC+7).');
      return;
    }
  }

  const nextValue = serializePickerDraft(entry.mode, draft);
  const changed = entry.input.value !== nextValue;
  entry.input.value = nextValue;
  syncPickerTrigger(entry.id);
  closeLiquidPicker({ restoreFocus: true });

  if (entry.triggerChange && changed) {
    entry.input.dispatchEvent(new Event('change', { bubbles: true }));
  }
}

function enhancePickerInput(config) {
  const input = $(config.id);
  if (!input || liquidPickerRegistry.has(config.id)) return;

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.id = `${config.id}Trigger`;
  trigger.className = 'lg-picker-trigger';
  trigger.setAttribute('aria-haspopup', 'dialog');
  trigger.setAttribute('aria-expanded', 'false');
  trigger.setAttribute('aria-controls', 'lgPickerSheet');
  trigger.innerHTML = `<span class="lg-picker-icon" aria-hidden="true">${config.icon === 'clock' ? PICKER_ICON_CLOCK : PICKER_ICON_CALENDAR}</span><span class="lg-picker-value"></span><span class="lg-picker-caret" aria-hidden="true"></span>`;

  if (input.hasAttribute('required')) {
    input.dataset.wasRequired = '1';
    input.removeAttribute('required');
  }
  input.classList.add('lg-native-hidden');
  input.tabIndex = -1;
  input.setAttribute('aria-hidden', 'true');

  input.insertAdjacentElement('afterend', trigger);

  const parentLabel = input.closest('label');
  if (parentLabel) {
    parentLabel.setAttribute('for', trigger.id);
  }

  const entry = { ...config, input, trigger };
  liquidPickerRegistry.set(config.id, entry);
  syncPickerTrigger(config.id);

  trigger.addEventListener('click', () => {
    if (pickerSession.entry === entry && !$('lgPickerOverlay').hidden) {
      closeLiquidPicker({ restoreFocus: true });
    } else {
      openLiquidPicker(entry);
    }
  });
}

function setupLiquidPickers() {
  const overlay = $('lgPickerOverlay');
  const sheet = $('lgPickerSheet');
  if (!overlay || !sheet) return;

  try {
    [
      { id: 'offAt', mode: 'datetime', title: 'Hẹn giờ tự tắt tải', subtitle: 'Chọn giờ tắt sau giờ hiện tại (giờ Việt Nam)', placeholder: 'Chọn ngày & giờ tắt', icon: 'calendar', showTz: true, requireFuture: true, triggerChange: false },
      { id: 'ruleOnTime', mode: 'time', title: 'Chọn giờ bật ổ cắm', subtitle: 'Định dạng 24 giờ', placeholder: 'Chọn giờ bật', icon: 'clock', showTz: true, triggerChange: false },
      { id: 'ruleOffTime', mode: 'time', title: 'Chọn giờ tắt ổ cắm', subtitle: 'Định dạng 24 giờ', placeholder: 'Chọn giờ tắt', icon: 'clock', showTz: true, triggerChange: false },
    ].forEach(enhancePickerInput);

    const rangeTrigger = $('costRangeTrigger');
    if (rangeTrigger) {
      const rangeEntry = {
        id: 'costRange',
        mode: 'daterange',
        title: 'Chọn khoảng ngày ước tính tiền điện',
        subtitle: 'Tính đủ cả ngày đầu và ngày cuối',
        showTz: true,
        trigger: rangeTrigger,
      };
      rangeTrigger.addEventListener('click', () => {
        if (pickerSession.entry === rangeEntry && !overlay.hidden) {
          closeLiquidPicker({ restoreFocus: true });
        } else {
          openLiquidPicker(rangeEntry);
        }
      });
    }

    $('lgPickerCancel')?.addEventListener('click', () => closeLiquidPicker({ restoreFocus: true }));
    $('lgPickerApply')?.addEventListener('click', applyLiquidPicker);
    overlay.addEventListener('click', event => {
      if (event.target.matches('[data-picker-cancel]')) closeLiquidPicker({ restoreFocus: true });
    });

    document.addEventListener('keydown', event => {
      if (overlay.hidden) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeLiquidPicker({ restoreFocus: true });
        return;
      }
      if (event.key === 'Tab') {
        const focusables = [...sheet.querySelectorAll('button:not(:disabled), input:not(:disabled), [tabindex="0"]')].filter(el => el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (event.shiftKey && (document.activeElement === first || document.activeElement === sheet)) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    }, true);

    window.addEventListener('resize', () => {
      if (!overlay.hidden && pickerSession.entry) positionPickerPopover(pickerSession.entry.trigger);
    });
    window.addEventListener('scroll', () => {
      if (!overlay.hidden && pickerSession.entry && window.innerWidth > 650) {
        positionPickerPopover(pickerSession.entry.trigger);
      }
    }, { passive: true });
  } catch (_) {
    // Graceful fallback: restore native inputs if custom picker initialization fails
    liquidPickerRegistry.forEach(entry => {
      entry.input.classList.remove('lg-native-hidden');
      entry.input.tabIndex = 0;
      entry.input.removeAttribute('aria-hidden');
      if (entry.input.dataset.wasRequired === '1') entry.input.setAttribute('required', '');
      entry.trigger.remove();
    });
    liquidPickerRegistry.clear();
  }
}

$('deviceSelect').add(new Option('Ổ ESP32', defaultLamp, true, true));
populateDevices([]);
setupDeviceSelector();
setupLiquidPickers();
refresh(); setInterval(refresh, 5000);
