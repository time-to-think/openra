import { askModel } from './ollama.mjs';
import { selectCandidates } from './candidates.mjs';
import { specialistPrompt, coordinatorPrompt, baselinePrompt, roleInput } from './prompts.mjs';

export function choiceSchema(candidates, limit) {
  const ids = [...new Set(candidates.map(item => item.id))];
  return {
    type: 'object', additionalProperties: false, required: ['choices', 'summary'],
    properties: {
      choices: { type: 'array', minItems: 0, maxItems: Math.min(limit, ids.length),
        uniqueItems: true, items: { type: 'string', ...(ids.length ? { enum: ids } : {}) } },
      summary: { type: 'string', maxLength: 512 },
    },
  };
}
const emptyMenu = ' The current menu is empty. Return choices: [] and explain why you are waiting. Do not reuse old IDs.';
export function validateRoleLimits(selected, menus) {
  for (const [role, menu] of Object.entries(menus))
    if (selected.filter(item => menu.some(candidate => candidate.id === item.id)).length > (role === 'production' ? 2 : 1))
      throw new Error('Plan exceeds the ' + role + ' action limit.');
}

export async function planRound(config, observed, menus, previous, log, request = askModel) {
  const call = async (role, prompt, input, menu, limit) => {
    const spec = config.roles[role];
    const request_id = role + ':' + observed.tick;
    const started = Date.now();
    await log('model_call_started', { request_id, role, model: spec.model, endpoint: spec.url });
    let result;
    try {
      result = await request(spec, prompt + (menu.length ? '' : emptyMenu), input,
        config.timeout, choiceSchema(menu, limit));
      await log('model_call_finished', { request_id, role, ...result });
    } catch (error) {
      await log('model_call_failed', { request_id, role, model: spec.model,
        milliseconds: Date.now() - started, error: error.message });
      throw error;
    }
    return result;
  };
  const select = async (role, result, menu, limit) => {
    try { return selectCandidates(result.answer, menu, limit); }
    catch (error) {
      await log('model_response_rejected', { role, model: result.model, raw: result.raw, error: error.message });
      throw error;
    }
  };
  if (config.mode === 'single') {
    const offered = Object.values(menus).flat();
    const decision = await call('baseline', baselinePrompt, roleInput(observed, offered, previous), offered, 4);
    await log('baseline_response', decision);
    const selected = await select('baseline', decision, offered, 4);
    validateRoleLimits(selected, menus);
    return { decision, selected, collaboration: [{ role: 'baseline', model: decision.model, summary: decision.answer.summary }] };
  }
  const results = await Promise.allSettled(Object.entries(menus).map(async ([role, menu]) => {
    const limit = role === 'production' ? 2 : 1;
    const result = await call(role, specialistPrompt(role), roleInput(observed, menu, previous), menu, limit);
    const selected = await select(role, result, menu, limit);
    const proposal = { role, ...result, selected };
    await log('specialist_proposal', proposal);
    return proposal;
  }));
  const failed = results.filter(result => result.status === 'rejected');
  if (failed.length) throw new Error(failed.map(result => result.reason.message).join('; '));
  const proposals = results.map(result => result.value);
  const offered = proposals.flatMap(proposal => proposal.selected);
  const input = JSON.stringify({ game: observed, proposals: proposals.map(proposal => ({
    role: proposal.role, model: proposal.model, summary: proposal.answer.summary, selected: proposal.selected,
  })), previous });
  const decision = await call('coordinator', coordinatorPrompt, input, offered, 4);
  await log('coordinator_response', decision);
  const selected = await select('coordinator', decision, offered, 4);
  validateRoleLimits(selected, menus);
  return {
    decision, selected,
    collaboration: [...proposals.map(proposal => ({
      role: proposal.role, model: proposal.model, summary: proposal.answer.summary,
    })), { role: 'coordinator', model: decision.model, summary: decision.answer.summary }],
  };
}
