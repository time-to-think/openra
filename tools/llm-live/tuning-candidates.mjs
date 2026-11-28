import { parseObject } from './ollama.mjs';
import { selectCandidates, validatePlan } from './candidates.mjs';

export const actionKey = action => JSON.stringify({
  kind: action.kind,
  ...(action.kind === 'produce' ? { actor_id: action.actor_id, unit_type: action.unit_type } :
    { actor_ids: (action.actor_ids?.length ? action.actor_ids : [action.actor_id]).slice().sort((a, b) => a - b) }),
  ...(['move', 'attack_move', 'harvest'].includes(action.kind) ?
    action.target_id ? { target_id: action.target_id } : { x: action.x, y: action.y } : {}),
});
export function failureCategory(message = '') {
  if (/timeout|aborted|HTTP|fetch|network|observation stopped|state age/i.test(message)) return 'runtime_or_freshness';
  if (/queue|afford|exceeds current|Conflicting|unowned|unavailable|outside map/i.test(message)) return 'legality_or_live_state';
  if (/JSON|candidate|Expected|Too many|output limit|response exceeded/i.test(message)) return 'format_or_menu';
  return 'other';
}
const count = (object, key) => { object[key] = (object[key] || 0) + 1; };
const menuView = menu => menu.map(({ id, description, cost }) => ({ id, description, cost }));
function outcomes(selected, command, evidence, verified) {
  if (!command) return { label: 'unverified', issued: [], rejected: [], production: [], combat: [] };
  const keys = new Set(selected.map(item => actionKey(item.action)));
  const related = evidence.filter(event => event.session_id === command.session_id &&
    event.sequence === command.sequence && event.observed_tick === command.observed_tick);
  const issued = related.filter(event => event.event === 'order_issued' && keys.has(actionKey(event.action)));
  const rejected = related.filter(event => event.event === 'command_rejected' ||
    (event.event === 'order_rejected' && keys.has(actionKey(event.action))));
  const correlated = verified.correlated_sequences.includes(command.sequence);
  const production = correlated ? verified.production_witnesses.filter(witness =>
    witness.sequence === command.sequence && issued.some(order =>
      order.action.kind === 'produce' && order.action.unit_type === witness.type)) : [];
  const combat = correlated ? verified.combat_witnesses.filter(witness =>
    witness.sequence === command.sequence && issued.some(order =>
      (order.action.actor_ids || [order.action.actor_id]).includes(witness.actor_id))) : [];
  const brief = event => ({ tick: event.tick, action: event.action, reason: event.reason });
  return {
    label: rejected.length ? 'rejected' : production.length || combat.length ? 'verified_execution' : 'unverified',
    sequence: command.sequence, issued: issued.map(brief), rejected: rejected.map(brief), production, combat,
  };
}
export function buildCandidates(decisions, evidence, verified, runId, limit = 200) {
  const startIndex = decisions.findLastIndex(event => event.event === 'controller_started');
  const events = decisions.slice(Math.max(0, startIndex)).map((event, index) => ({ ...event, index }))
    .filter(event => !event.session_id || event.session_id === verified.session_id);
  const responses = new Map();
  for (const event of events) {
    const role = event.event === 'specialist_proposal' ? event.role :
      ['coordinator_response', 'coordinator_decision'].includes(event.event) ? 'coordinator' :
      ['baseline_response', 'baseline_decision'].includes(event.event) ? 'baseline' : null;
    if (role) responses.set(role + ':' + event.round, { ...event, role });
  }
  const stats = {
    considered_responses: responses.size, exported_candidates: 0, gold_samples: 0, excluded: {},
    model_response_rejections: events.filter(event => event.event === 'model_response_rejected').length,
    round_failures: {}, role_activity: {}, selected_actions: {}, review_flags: {},
  };
  for (const event of events.filter(item => item.event === 'round_failed'))
    count(stats.round_failures, failureCategory(event.error));
  const samples = [];
  for (const response of responses.values()) {
    const { role, round } = response;
    const activity = stats.role_activity[role] ||= { responses: 0, empty_with_options: 0, empty_menu: 0 };
    activity.responses++;
    const observed = events.find(event => event.event === 'round_started' && event.round === round);
    if (!observed?.state || !verified.session_id) { count(stats.excluded, 'missing_observation'); continue; }
    const proposals = events.filter(event => event.event === 'specialist_proposal' && event.round === round);
    const menu = role === 'coordinator' ? proposals.flatMap(event => event.selected || []) :
      role === 'baseline' ? Object.values(observed.menus || {}).flat() : observed.menus?.[role];
    if (!Array.isArray(menu)) { count(stats.excluded, 'missing_menu'); continue; }
    let answer, selected;
    try {
      if (typeof response.raw !== 'string') throw new Error('Missing raw response.');
      answer = parseObject(response.raw);
      if (!Array.isArray(answer?.choices) || answer.choices.some(id => typeof id !== 'string') ||
        new Set(answer.choices).size !== answer.choices.length || typeof answer.summary !== 'string')
        throw new Error('Invalid response structure.');
    } catch { count(stats.excluded, 'invalid_format'); continue; }
    try {
      selected = selectCandidates(answer, menu, role === 'production' ? 2 : ['coordinator', 'baseline'].includes(role) ? 4 : 1);
      for (const [name, choices] of Object.entries(observed.menus || {}))
        if (selected.filter(item => choices.some(choice => choice.id === item.id)).length > (name === 'production' ? 2 : 1))
          throw new Error('Role action limit exceeded.');
      validatePlan(selected, observed.state.cash);
    } catch { count(stats.excluded, 'illegal_or_unknown_choice'); continue; }
    if (!selected.length) {
      const reason = menu.length ? 'empty_with_options' : 'empty_menu';
      activity[reason]++; count(stats.excluded, reason); continue;
    }
    for (const item of selected)
      count(stats.selected_actions, role + ':' + item.action.kind + ':' + (item.action.unit_type || ''));
    const decision = events.find(event => ['coordinator_decision', 'baseline_decision'].includes(event.event) && event.round === round);
    const command = events.find(event => event.event === 'command_written' && event.round === round &&
      event.sequence === decision?.sequence);
    const prior = events.findLast(event => event.event === 'command_written' && event.index < observed.index);
    const priorDecision = events.find(event => ['coordinator_decision', 'baseline_decision'].includes(event.event) &&
      event.sequence === prior?.sequence);
    const previous = Object.hasOwn(observed, 'previous') ? observed.previous : prior && priorDecision ? {
      round: prior.round, summary: priorDecision.answer?.summary, actions: prior.actions,
    } : null;
    const reviewFlags = selected.some(item => ['brik', 'fenc', 'sbag', 'cycl'].includes(item.action.unit_type)) ?
      ['wall_construction_requires_strategy_review'] : [];
    for (const flag of reviewFlags) count(stats.review_flags, flag);
    const result = outcomes(selected, command, evidence, verified);
    const input = role === 'coordinator' ? {
      game: observed.state, proposals: proposals.map(event => ({
        role: event.role, model: event.model, summary: event.answer?.summary, selected: event.selected,
      })), previous,
    } : { game: observed.state, menu: menuView(menu), previous };
    const sample = {
      sample_id: [runId, verified.run, verified.session_id, round, role].join(':'),
      split_group: verified.session_id, source_run: runId, controller_run: verified.run,
      role, round, model: response.model, input,
      input_provenance: Object.hasOwn(observed, 'previous') ?
        'Recorded round input including previous feedback; system prompt text is not embedded in this export.' :
        'Reconstructed from recorded observation and prior command; historical system prompt version is not recorded.',
      model_choice: { choices: answer.choices, summary: answer.summary }, selected_actions: selected,
      audit_outcomes_not_model_input: result,
      quality: { gold: false, strategy_quality: 'unreviewed', training_use: 'human_review_only',
        execution_label: result.label, review_flags: reviewFlags },
    };
    if (Buffer.byteLength(JSON.stringify(sample)) > 65536) { count(stats.excluded, 'sample_exceeds_64KiB'); continue; }
    if (samples.length >= limit) { count(stats.excluded, 'candidate_limit'); continue; }
    samples.push(sample);
  }
  stats.exported_candidates = samples.length;
  return { samples, stats };
}
