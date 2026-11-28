import { roles, actionLabel, errorLabel, time, roundStatus } from './labels.mjs';
const node = (tag, className, text) => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
};
function rawDetails(value, key, label = '모델 응답 원문 보기') {
  const details = node('details', 'raw');
  details.dataset.key = key;
  details.append(node('summary', '', label));
  details.append(node('pre', '', typeof value === 'string' ? value : JSON.stringify(value, null, 2)));
  return details;
}
function message(role, event, heading, model) {
  const card = node('article', 'message ' + role);
  const header = node('div', 'message-head');
  const identity = node('div', 'identity');
  identity.append(node('span', 'role-name', heading || roles[role]?.name || '게임'));
  identity.append(node('span', 'direction', role === 'baseline' ? '단독 모델 → 게임' : role === 'coordinator' ? '조정 모델 → 게임' : '전문 모델 → 조정 모델'));
  const name = event?.model || model;
  if (name) identity.append(node('span', 'model', name));
  header.append(identity, node('span', 'time', time(event?.time)));
  card.append(header);
  return card;
}
function chips(card, selected, accepted, label) {
  const list = node('div', 'actions');
  for (const item of selected || []) {
    const state = accepted ? accepted.has(item.id) ? 'accepted' : 'skipped' : '';
    const chip = node('span', 'action ' + state);
    chip.append(node('b', '', accepted ? accepted.has(item.id) ? '채택' : '미채택' : label || '제안'));
    chip.append(node('span', '', actionLabel(item.action)));
    list.append(chip);
  }
  card.append(list);
}
export function renderMessages(container, events, evidence, round, truncated = false, models = {}, mode = 'multi') {
  const open = new Set([...container.querySelectorAll('details[open]')].map(item => item.dataset.key));
  const fragment = document.createDocumentFragment();
  const proposals = events.filter(item => item.event === 'specialist_proposal');
  const single = mode === 'single' || events.some(item => ['baseline_response', 'baseline_decision'].includes(item.event));
  const decision = events.findLast(item => item.event === (single ? 'baseline_decision' : 'coordinator_decision'));
  const response = decision || events.findLast(item => item.event === (single ? 'baseline_response' : 'coordinator_response'));
  const accepted = decision ? new Set(decision.selected?.map(item => item.id)) : null;
  const failure = events.findLast(item => item.event === 'round_failed');
  if (single) {
    const rejected = events.findLast(item => item.event === 'model_response_rejected' && item.role === 'baseline');
    const card = message('baseline', response || rejected, roles.baseline.name, models.baseline);
    if (response) {
      card.append(node('p', 'summary', response.answer?.summary || '응답 내용을 확인하세요.'));
      if (decision) chips(card, decision.selected, null, '선택');
      if (decision && !decision.selected?.length) card.append(node('p', 'minor', '이번 회차에는 추가 행동 없이 대기하기로 했습니다.'));
      if (!decision) card.append(node('p', 'minor', failure ? '검증을 통과하지 못해 이 계획을 실행하지 않았습니다.' : '응답의 실행 가능 여부를 검증하고 있습니다.'));
      card.append(node('p', 'minor', '응답 ' + ((response.milliseconds || 0) / 1000).toFixed(1) + '초 · 설명 원문'));
      card.append(rawDetails(response.raw, round + 'baseline'));
    } else if (rejected) {
      card.classList.add('error');
      card.append(node('p', 'summary', errorLabel(rejected.error)), rawDetails(rejected.raw, round + 'baseline-rejected'));
    } else {
      card.classList.add('waiting');
      card.append(node('p', 'summary', failure ? '이 회차에서 유효한 판단을 받지 못했습니다.' : (models.baseline || '단독 모델') + '이 경제·생산·전투 행동을 선택하고 있습니다…'));
    }
    fragment.append(card);
  } else {
    for (const role of ['economy', 'production', 'combat']) {
      const proposal = proposals.findLast(item => item.role === role);
      const rejected = events.findLast(item => item.event === 'model_response_rejected' && item.role === role);
      const card = message(role, proposal || rejected, roles[role].name, models[role]);
      if (proposal) {
        card.append(node('p', 'summary', proposal.answer?.summary || '설명이 없는 응답입니다.'));
        chips(card, proposal.selected, accepted);
        if (!proposal.selected?.length) card.append(node('p', 'minor', '이번 회차에는 행동을 제안하지 않았습니다.'));
        card.append(node('p', 'minor', `응답 ${((proposal.milliseconds || 0) / 1000).toFixed(1)}초 · 설명 원문`));
        card.append(rawDetails(proposal.raw, round + role));
      } else if (rejected) {
        card.classList.add('error');
        card.append(node('p', 'summary', errorLabel(rejected.error)));
        card.append(rawDetails(rejected.raw, round + role));
      } else {
        card.classList.add('waiting');
        card.append(node('p', 'summary', failure ? '이 회차에서 유효한 응답을 받지 못했습니다.' : `${models[role] || roles[role].name + ' 모델'}의 제안을 기다리고 있습니다…`));
      }
      fragment.append(card);
    }
    const rejectedCoordinator = events.findLast(item => item.event === 'model_response_rejected' && item.role === 'coordinator');
    const coordinator = message('coordinator', response || rejectedCoordinator, roles.coordinator.name, models.coordinator);
    if (response) {
      coordinator.append(node('p', 'summary', response.answer?.summary || '응답 내용을 확인하세요.'));
      if (decision) chips(coordinator, decision.selected, null, '선택');
      if (!decision) coordinator.append(node('p', 'minor', failure ? '검증을 통과하지 못해 이 계획을 실행하지 않았습니다.' : '응답을 확인하고 실행 가능 여부를 검증하고 있습니다.'));
      coordinator.append(rawDetails(response.raw, round + 'coordinator'));
    } else {
      coordinator.classList.add('waiting');
      coordinator.append(node('p', 'summary', failure ? '이번 회차는 실행 전 보류되었습니다.' : proposals.length < 3 ? '세 전문 모델의 제안이 모이면 조정을 시작합니다.' : '세 제안을 비교하고 자원·생산 대기열의 충돌을 조정하고 있습니다…'));
    }
    if (proposals.length) coordinator.append(rawDetails(proposals.map(item => ({
      role: item.role, model: item.model, summary: item.answer?.summary, selected: item.selected,
    })), round + 'input', '조정 모델에 전달하는 제안 보기'));
    if (rejectedCoordinator && !response) coordinator.append(rawDetails(rejectedCoordinator.raw, round + 'rejected'));
    fragment.append(coordinator);
  }
  const command = events.findLast(item => item.event === 'command_written');
  if (command) {
    const related = evidence.filter(item => item.sequence === command.sequence);
    const orders = related.filter(item => ['order_issued', 'order_rejected'].includes(item.event));
    const game = message('system', command, 'OpenRA');
    game.querySelector('.direction').textContent = '게임 처리 기록';
    const rejected = related.findLast(item => item.event === 'command_rejected');
    const status = rejected ? '게임이 이 명령 묶음을 거절했습니다. 아래 사유를 확인하세요.' : orders.length ? '게임이 아래 명령을 처리했습니다.' : command.actions?.length ? truncated ? '명령은 전달했으나 게임에서 처리된 기록을 확인할 수 없습니다.' : '명령을 전달했습니다. 게임의 처리 기록을 기다립니다.' : '이번 회차는 추가 명령 없이 대기합니다.';
    game.append(node('p', 'summary', status));
    if (rejected) game.append(rawDetails(rejected, round + 'command-rejected', '명령 거절 사유 보기'));
    const list = node('ul', 'execution-list');
    for (const order of orders) {
      const issued = order.event === 'order_issued';
      list.append(node('li', issued ? 'issued' : 'rejected', `${issued ? '발행' : '거절'} · ${actionLabel(order.action)} · tick ${order.tick}${issued ? '' : ' · ' + order.reason}`));
    }
    game.append(list, node('p', 'minor', '명령 발행은 생산 완료나 전투 승리를 뜻하지 않습니다. 실제 움직임은 게임 화면에서 함께 확인하세요.'));
    game.append(rawDetails(command, round + 'command', '게임에 전달한 명령 원문 보기'));
    fragment.append(game);
  }
  if (failure) {
    const card = message('error', failure, '이번 판단 보류');
    card.querySelector('.direction').textContent = '실행 전 확인';
    card.append(node('p', 'summary', errorLabel(failure.error)), rawDetails(failure, round + 'failure', '오류 기록 보기'));
    fragment.append(card);
  }
  container.replaceChildren(fragment);
  for (const details of container.querySelectorAll('details')) details.open = open.has(details.dataset.key);
}
export function renderRounds(container, rounds, decisions, evidence, selected, choose, truncated = false) {
  const fragment = document.createDocumentFragment();
  for (const round of [...rounds].reverse()) {
    const events = decisions.filter(item => item.round === round);
    const [label, state] = roundStatus(events, evidence, truncated);
    const button = node('button', 'round-button' + (round === selected ? ' active' : ''));
    button.type = 'button';
    button.setAttribute('aria-current', round === selected ? 'true' : 'false');
    button.append(node('span', '', `${round}회차`), node('small', state === 'good' ? 'sent' : state === 'warn' ? 'failed' : '', label));
    button.addEventListener('click', () => choose(round));
    fragment.append(button);
  }
  if (!rounds.length) fragment.append(node('p', 'nav-empty', '첫 판단을 기다립니다.'));
  container.replaceChildren(fragment);
}
