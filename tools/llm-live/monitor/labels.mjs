export const roles = {
  economy: { name: '경제' },
  production: { name: '생산' },
  combat: { name: '전투' },
  coordinator: { name: '조정 모델' },
  baseline: { name: '단독 모델' },
};
export function runMode(events) {
  const index = events.findLastIndex(item => item.event === 'controller_started');
  const current = events.slice(Math.max(0, index));
  const start = current.find(item => item.event === 'controller_started');
  if (start?.mode) return start.mode === 'single' ? 'single' : 'multi';
  return start?.roles?.baseline || current.some(item => ['baseline_response', 'baseline_decision'].includes(item.event)) ? 'single' : 'multi';
}
export function modelNames(events) {
  const index = events.findLastIndex(item => item.event === 'controller_started');
  const current = events.slice(Math.max(0, index));
  const configured = current.find(item => item.event === 'controller_started')?.roles || {};
  const models = {};
  for (const role of Object.keys(roles))
    if (typeof configured[role] === 'string' && configured[role]) models[role] = configured[role];
  for (const event of current) {
    const role = event.role || (['coordinator_response', 'coordinator_decision'].includes(event.event) ? 'coordinator' :
      ['baseline_response', 'baseline_decision'].includes(event.event) ? 'baseline' : null);
    if (Object.hasOwn(roles, role) && typeof event.model === 'string' && event.model)
      models[role] = event.model;
  }
  return models;
}
const names = {
  powr: '발전소', apwr: '고급 발전소', proc: '정제소', silo: '저장고', harv: '수확 차량',
  tent: '막사', barr: '막사', weap: '차량 공장', dome: '레이더', fix: '수리소',
  e1: '소총 보병', e2: '척탄병', e3: '로켓 보병', e4: '화염방사병', e6: '공병',
  '1tnk': '경전차', '2tnk': '중형 전차', '3tnk': '중전차', jeep: '레인저 차량',
  pbox: '필박스', hbox: '위장 필박스', gun: '포탑', medi: '의무병', mech: '정비병',
  mcv: '이동 건설 차량', syrd: '조선소', lst: '수송선', truk: '보급 차량',
};
export const unitName = value => names[value] || value || '유닛';
export const number = value => Number.isFinite(value) ? value.toLocaleString('ko-KR') : '—';
export const time = value => value ? new Date(value).toLocaleTimeString('ko-KR', { hour12: false }) : '';
export function actionLabel(action = {}) {
  if (action.kind === 'produce') return unitName(action.unit_type) + ' 생산';
  const count = action.actor_ids?.length || (action.actor_id ? 1 : 0);
  const target = action.target_id ? '목표 #' + action.target_id : `(${action.x}, ${action.y})`;
  if (action.kind === 'attack_move') return `${count}기 → ${target} 공격 이동`;
  if (action.kind === 'move') return `${count}기 → ${target} 이동`;
  if (action.kind === 'stop') return `${count}기 현재 위치 정지`;
  if (action.kind === 'deploy') return '이동 건설 차량 배치';
  if (action.kind === 'harvest') return '자원 수확';
  return action.kind || '행동 대기';
}
export function errorLabel(error = '') {
  if (error.includes('Two commands compete')) return '같은 생산 대기열을 사용하는 제안이 겹쳐 이번 계획을 실행하지 않았습니다.';
  if (error.includes('Unknown candidate')) return '현재 선택지에 없는 행동이어서 실행하지 않았습니다.';
  if (error.includes('exceeds current')) return '현재 자원으로 실행할 수 없는 계획입니다.';
  if (error.includes('allowed state age')) return '모델 응답을 기다리는 동안 게임 상태가 오래되어 이번 계획을 보류했습니다.';
  if (error.includes('observation stopped')) return '게임 상태가 갱신되지 않고 있습니다.';
  return error || '기록된 오류 내용을 확인하세요.';
}
export function roundStatus(events, evidence, truncated = false) {
  if (events.some(item => item.event === 'round_failed')) return ['보류됨', 'warn'];
  const command = events.find(item => item.event === 'command_written');
  if (command && evidence.some(item => item.sequence === command.sequence && ['order_rejected', 'command_rejected'].includes(item.event))) return ['명령 거절 있음', 'warn'];
  if (command && !command.actions?.length) return ['행동 대기', ''];
  if (command && evidence.some(item => item.sequence === command.sequence && item.event === 'order_issued')) return ['명령 발행됨', 'good'];
  if (command) return [truncated ? '처리 기록 없음' : '게임 반영 대기', ''];
  if (events.some(item => item.event === 'baseline_decision')) return ['단독 판단 완료', ''];
  if (events.some(item => item.event === 'baseline_response')) return ['실행 검증 중', ''];
  if (events.some(item => item.event === 'coordinator_decision')) return ['조정 완료', ''];
  if (events.filter(item => item.event === 'specialist_proposal').length === 3) return ['조정 모델 판단 중', ''];
  return ['모델 응답 중', ''];
}
