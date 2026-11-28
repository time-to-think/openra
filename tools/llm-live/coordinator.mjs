import { readFile, writeFile, rename, appendFile, mkdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { configuration } from './config.mjs';
import { askModel } from './ollama.mjs';
import { makeCandidates, compactState, selectCandidates, validatePlan } from './candidates.mjs';
import { specialistPrompt, coordinatorPrompt, roleInput } from './prompts.mjs';

function choiceSchema(candidates, limit) {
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
const emptyMenuInstruction = ' The current menu is empty. Return choices: [] and explain why you are waiting. ' +
  'Do not reuse candidate IDs from previous rounds.';
const config = configuration();
const playerDirectory = path.join(config.directory, 'Llm');
const statePath = path.join(playerDirectory, 'state.json');
await mkdir(config.directory, { recursive: true });
const eventPath = path.join(config.directory, 'decisions.jsonl');
const log = async (event, fields = {}) => {
  const record = { time: new Date().toISOString(), event, ...fields };
  await appendFile(eventPath, JSON.stringify(record) + '\n');
  console.log(JSON.stringify(record));
};
let stopped = false;
process.on('SIGINT', () => { stopped = true; });
process.on('SIGTERM', () => { stopped = true; });
const readState = async () => {
  const metadata = await stat(statePath);
  if (Date.now() - metadata.mtimeMs > 15000) throw new Error('Live game observation stopped updating.');
  return JSON.parse(await readFile(statePath, 'utf8'));
};
let state;
const waitingSince = Date.now();
await log('controller_started', {
  roles: Object.fromEntries(Object.entries(config.roles).map(([role, spec]) => [role, spec.model])),
  max_seconds: config.seconds, execution_mode: config.execution_mode,
  endpoints: Object.fromEntries(Object.entries(config.roles).map(([role, spec]) => [role, spec.url])),
});
while (!state && !stopped && Date.now() - waitingSince < 120000) {
  try { state = await readState(); } catch { await delay(500); }
}
if (!state) {
  await log('controller_failed', { error: 'No live OpenRA state appeared within 120 seconds.' });
  process.exitCode = 1;
} else {
  const session = state.session_id;
  let sequence = state.last_sequence || 0;
  let round = 0, previous = null, successful = 0, pendingSince = 0;
  const deadline = Date.now() + config.seconds * 1000;
  await log('game_connected', { session_id: session, state: compactState(state) });
  while (!stopped && Date.now() < deadline) {
    try {
      state = await readState();
      if (state.session_id !== session) throw new Error('Game session changed; restart controller.');
      if (state.game_over || ['Won', 'Lost'].includes(state.win_state)) {
        await log('game_ended', { tick: state.tick, win_state: state.win_state });
        break;
      }
      if ((state.last_sequence || 0) < sequence && pendingSince) {
        if (Date.now() - pendingSince < 15000) { await delay(500); continue; }
        await log('ack_timeout', { session_id: session, sequence, tick: state.tick });
      }
      pendingSince = 0;
      round++;
      const observed = compactState(state);
      const menus = makeCandidates(state);
      await log('round_started', { round, session_id: session, state: observed, menus });
      const currentRound = round;
      const results = await Promise.allSettled(Object.entries(menus).map(async ([role, menu]) => {
        const limit = role === 'production' ? 2 : 1;
        const prompt = specialistPrompt(role) + (menu.length ? '' : emptyMenuInstruction);
        const result = await askModel(config.roles[role], prompt,
          roleInput(observed, menu, previous), config.timeout, choiceSchema(menu, limit));
        let selected;
        try { selected = selectCandidates(result.answer, menu, limit); }
        catch (error) {
          await log('model_response_rejected', { round: currentRound, session_id: session,
            role, model: result.model, raw: result.raw, error: error.message });
          throw error;
        }
        const proposal = { role, ...result, selected };
        await log('specialist_proposal', { round: currentRound, session_id: session, ...proposal });
        return proposal;
      }));
      const failed = results.filter(result => result.status === 'rejected');
      if (failed.length) throw new Error(failed.map(result => result.reason.message).join('; '));
      const proposals = results.map(result => result.value);
      const offered = proposals.flatMap(p => p.selected);
      const input = JSON.stringify({
        game: observed, proposals: proposals.map(p => ({
          role: p.role, model: p.model, summary: p.answer.summary, selected: p.selected,
        })), previous,
      });
      const finalPrompt = coordinatorPrompt + (offered.length ? '' : emptyMenuInstruction);
      const decision = await askModel(config.roles.coordinator, finalPrompt, input,
        config.timeout, choiceSchema(offered, 4));
      await log('coordinator_response', { round, session_id: session, ...decision });
      let selected;
      try { selected = selectCandidates(decision.answer, offered, 4); }
      catch (error) {
        await log('model_response_rejected', { round, session_id: session,
          role: 'coordinator', model: decision.model, raw: decision.raw, error: error.message });
        throw error;
      }
      const latest = await readState();
      if (latest.session_id !== session) throw new Error('Session changed during inference.');
      if (latest.game_over || ['Won', 'Lost'].includes(latest.win_state)) break;
      if (latest.tick - state.tick > 2250) throw new Error('Model decision exceeded allowed state age.');
      validatePlan(selected, latest.cash);
      const nextSequence = sequence + 1;
      const collaboration = proposals.map(p => ({
        role: p.role, model: p.model, summary: p.answer.summary,
      }));
      collaboration.push({
        role: 'coordinator', model: decision.model, summary: decision.answer.summary,
      });
      const command = {
        version: 1, session_id: session, observed_tick: state.tick, sequence: nextSequence,
        actions: selected.map(p => p.action), collaboration,
      };
      await log('coordinator_decision', {
        round, sequence: nextSequence, session_id: session, ...decision, selected,
        observed_tick: state.tick, decision_tick: latest.tick,
      });
      const temporary = path.join(playerDirectory, 'command.pending.json');
      await writeFile(temporary, JSON.stringify(command));
      for (let attempt = 0; ; attempt++) {
        try { await rename(temporary, path.join(playerDirectory, 'command.json')); break; }
        catch (error) { if (attempt >= 4) throw error; await delay(100); }
      }
      sequence = nextSequence;
      pendingSince = Date.now();
      await log('command_written', { round, ...command });
      previous = { round, summary: decision.answer.summary, actions: command.actions };
      successful++;
    } catch (error) {
      await log('round_failed', { round, session_id: session, error: error.message });
      if (/session changed/i.test(error.message)) break;
    }
    await delay(Math.min(config.interval * 1000, Math.max(0, deadline - Date.now())));
  }
  await log('controller_finished', { rounds: round, successful_rounds: successful, sequence });
  if (!successful) process.exitCode = 1;
}
