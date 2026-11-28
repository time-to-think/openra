import { roles, modelNames, runMode, number, roundStatus } from './labels.mjs';
import { renderMessages, renderRounds } from './view.mjs';
const $ = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
let currentRun = query.get('run') || '';
let selectedRound = null, snapshot = null, messageSignature = '', navSignature = '';
let runSignature = '', polling = false;
$('follow-run').checked = !currentRun;
const text = (id, value) => { $(id).textContent = value; };
async function get(url) {
  const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error('기록 서버 응답: ' + response.status);
  return response.json();
}
function presentMode(mode) {
  const single = mode === 'single';
  $('multi-flow').hidden = single;
  $('single-flow').hidden = !single;
  $('model-roster').classList.toggle('single', single);
  for (const role of Object.keys(roles)) $('model-' + role).parentElement.hidden = single ? role !== 'baseline' : role === 'baseline';
  text('mode-title', single ? 'LLM 단독 판단 관찰실' : 'LLM 협업 관찰실');
  text('mode-note', single ? '단일 모델이 경제·생산·전투를 함께 판단 · 비교 기준 실행' : '전문 모델 3개 + 조정 모델 1개 · 중앙 조정 방식');
}
function chooseRun(id) {
  currentRun = id;
  selectedRound = null;
  snapshot = null;
  $('execution-mode').hidden = true;
  presentMode('multi');
  for (const role of Object.keys(roles)) text('model-' + role, '모델 확인 중');
  $('messages').replaceChildren();
  messageSignature = navSignature = '';
  const url = new URL(location.href);
  if (id) url.searchParams.set('run', id); else url.searchParams.delete('run');
  history.replaceState(null, '', url);
}
$('run').addEventListener('change', () => {
  $('follow-run').checked = false;
  chooseRun($('run').value);
  poll();
});
$('follow-run').addEventListener('change', poll);
$('follow-round').addEventListener('change', () => { if (snapshot) render(snapshot); });
function updateRuns(list) {
  if ($('follow-run').checked && list.latest && currentRun !== list.latest) chooseRun(list.latest);
  if (!currentRun && list.latest) chooseRun(list.latest);
  const signature = JSON.stringify([list.runs.map(item => item.id), currentRun]);
  if (signature === runSignature) return;
  runSignature = signature;
  const options = list.runs.map(item => new Option(item.id, item.id));
  if (currentRun && !list.runs.some(item => item.id === currentRun)) options.unshift(new Option(currentRun + ' · 준비 중', currentRun));
  if (!options.length) options.push(new Option('아직 경기 기록이 없습니다', ''));
  $('run').replaceChildren(...options);
  $('run').value = currentRun;
}
function currentEvents(data) {
  const index = data.decisions.findLastIndex(item => item.event === 'controller_started');
  const decisions = data.decisions.slice(Math.max(0, index));
  const session = decisions.findLast(item => item.event === 'game_connected')?.session_id;
  return { decisions, evidence: data.evidence.filter(item => !session || item.session_id === session) };
}
function updateMetrics(data, decisions, evidence) {
  const state = data.state;
  const fresh = data.state_updated_at && Date.now() - Date.parse(data.state_updated_at) < 15000;
  const finished = decisions.findLast(item => ['controller_finished', 'controller_failed', 'game_ended'].includes(item.event));
  let status = '시연 준비 중', note = '모델과 게임을 연결하고 있습니다.';
  if (finished) {
    status = finished.event === 'controller_failed' ? '연결 실패' : fresh ? 'LLM 판단 종료' : '저장된 경기';
    note = finished.event === 'controller_finished' ? `${finished.successful_rounds} / ${finished.rounds}회 계획 전달 · ${fresh ? '게임은 계속 진행 중' : '마지막 기록을 보고 있습니다'}` : '기록된 상태와 메시지를 확인하세요.';
  } else if (state && fresh) { status = '실시간 진행'; note = '새 응답과 게임 기록을 자동 갱신합니다.'; }
  else if (state) { status = '상태 갱신 멈춤'; note = '게임 또는 모델 실행이 끝났는지 확인하세요.'; }
  text('status', status); text('status-note', note);
  const seconds = Math.floor((state?.tick || 0) / 25);
  text('game-time', state ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}` : '—');
  text('tick', state ? `시뮬레이션 tick ${number(state.tick)}` : '게임 연결 대기');
  text('cash', state ? '$' + number(state.cash) : '—');
  text('army', state ? `유닛 ${number(state.owned_unit_count)} · 건물 ${number(state.owned_building_count)}` : '게임 상태 대기');
  text('orders', number(evidence.filter(item => item.event === 'order_issued').length));
}
function render(data) {
  snapshot = data;
  const { decisions, evidence } = currentEvents(data);
  updateMetrics(data, decisions, evidence);
  const mode = runMode(decisions), single = mode === 'single';
  presentMode(mode);
  const rounds = [...new Set(decisions.filter(item => Number.isInteger(item.round) && item.round > 0).map(item => item.round))].sort((a, b) => a - b);
  if ($('follow-round').checked || !rounds.includes(selectedRound)) selectedRound = rounds.at(-1);
  const events = decisions.filter(item => item.round === selectedRound);
  const models = modelNames(decisions.filter(item => !Number.isInteger(item.round) || item.round <= (selectedRound ?? Infinity)));
  for (const role of Object.keys(roles)) text('model-' + role, models[role] || '모델 확인 중');
  $('execution-mode').hidden = decisions.findLast(item => item.event === 'controller_started')?.execution_mode !== 'local_only';
  const closed = evidence.some(item => item.event === 'shutdown_requested') ||
    (decisions.some(item => ['controller_finished', 'controller_failed', 'game_ended'].includes(item.event)) &&
      (!data.state_updated_at || Date.now() - Date.parse(data.state_updated_at) >= 15000));
  const unconfirmed = data.truncated?.evidence || closed;
  const [label, state] = roundStatus(events, evidence, unconfirmed);
  const nextNav = JSON.stringify([rounds, decisions.map(item => [item.event, item.round]), evidence.map(item => [item.event, item.sequence, item.tick]), selectedRound, unconfirmed]);
  if (nextNav !== navSignature) {
    renderRounds($('rounds'), rounds, decisions, evidence, selectedRound, round => {
      selectedRound = round;
      $('follow-round').checked = false;
      render(snapshot);
    }, unconfirmed);
    navSignature = nextNav;
  }
  if (!selectedRound) {
    text('round-label', 'WAITING FOR A GAME'); text('round-title', '첫 판단을 기다리고 있어요');
    text('round-context', '모델 준비가 끝나고 게임 상태가 들어오면 판단 내용이 표시됩니다.');
    text('round-state', '대기'); $('round-state').className = 'pill';
    if (messageSignature) $('messages').replaceChildren();
    messageSignature = '';
    return;
  }
  text('round-label', 'ROUND ' + String(selectedRound).padStart(2, '0'));
  text('round-title', `${selectedRound}번째 ${single ? '단독' : '공동'} 판단`);
  text('round-state', label); $('round-state').className = 'pill ' + state;
  const start = events.find(item => item.event === 'round_started');
  text('round-context', start ? `${single ? '단일 모델이 전체 행동을 선택합니다' : '같은 게임 상태를 바탕으로 제안합니다'} · 관찰 tick ${number(start.state?.tick)} · 자원 ${number(start.state?.cash)}` : single ? '단일 모델의 판단과 게임 실행 결과를 확인하세요.' : '전문 모델의 제안과 조정 결과를 연결해 확인하세요.');
  const command = events.findLast(item => item.event === 'command_written');
  const related = evidence.filter(item => command && item.sequence === command.sequence);
  const signature = JSON.stringify([currentRun, selectedRound, events, related, unconfirmed, models, mode]);
  if (signature !== messageSignature) {
    renderMessages($('messages'), events, evidence, selectedRound, unconfirmed, models, mode);
    messageSignature = signature;
  }
}
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const list = await get('/api/runs');
    updateRuns(list);
    const requested = currentRun;
    if (requested) {
      const data = await get('/api/run?name=' + encodeURIComponent(requested));
      if (currentRun === requested) render(data);
    }
    $('connection').className = 'connection online';
    text('connection', '관찰 화면 연결됨');
    const truncated = snapshot?.truncated?.decisions || snapshot?.truncated?.evidence;
    const errors = snapshot?.errors || [];
    $('notice').hidden = !truncated && !errors.length;
    if (errors.length) text('notice', '일부 기록을 아직 읽지 못했습니다. 준비 중이면 자동으로 다시 확인합니다.');
    else if (truncated) text('notice', '오래된 경기의 일부 기록만 표시 중입니다. 명령 수와 회차 목록도 표시된 범위에 해당합니다.');
  } catch (error) {
    $('connection').className = 'connection offline';
    text('connection', '기록 연결 확인 중');
    $('notice').hidden = false;
    text('notice', '기록을 읽지 못했습니다. 관찰 화면 실행 도구를 다시 열면 자동으로 연결됩니다. ' + error.message);
  } finally { polling = false; }
}
await poll();
setInterval(poll, 1000);
