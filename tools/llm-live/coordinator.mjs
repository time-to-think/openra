import { readFile, writeFile, rename, appendFile, mkdir, stat } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { configuration } from './config.mjs';
import { makeCandidates, compactState, validatePlan } from './candidates.mjs';
import { planRound } from './planning.mjs';
import { buildFeedback, advanceFailureStreak, readEvidenceTail } from './feedback.mjs';

export function feedbackForModel(feedback) {
  return {
    acknowledgement: feedback.acknowledgement, failure: feedback.failure,
    state_changes: feedback.state_changes, notes: feedback.notes,
    actions: feedback.actions.map(({ action, status, reason, observed }) => ({
      kind: action.kind, unit_type: action.unit_type, status, reason,
      observations: Object.fromEntries(Object.entries(observed || {}).map(([key, ids]) => [key, ids.length])),
    })),
  };
}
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
  max_seconds: config.seconds, execution_mode: config.execution_mode, mode: config.mode,
  seed: config.seed, max_tick: config.max_tick, decision_ticks: config.decision_ticks, failure_limit: config.failure_limit,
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
  let round = 0, previous = null, successful = 0, pendingSince = 0, nextTick = 1;
  let lastCommand = null, commandState = null, lastError = null, streak = null, stopReason = 'time_limit';
  const deadline = Date.now() + config.seconds * 1000;
  await log('game_connected', { session_id: session, state: compactState(state), random_seed: state.random_seed,
    bot_random_seed: state.bot_random_seed });
  if (config.seed !== null && (state.random_seed !== config.seed || state.bot_random_seed !== (config.seed ^ 0x5EED1234)))
    throw new Error('Game RNG seeds do not match the comparison request.');
  const feedback = async latest => {
    const tail = await readEvidenceTail(path.join(playerDirectory, 'evidence.jsonl'), { session });
    const result = buildFeedback({ session, sequence, command: lastCommand, before: commandState,
      after: latest, events: tail.events, controllerError: lastError?.message });
    result.evidence_truncated = tail.truncated;
    result.evidence_unavailable = tail.unavailable;
    streak = advanceFailureStreak(streak, result, lastError ? 'error:' + lastError.round : 'command:' + sequence, config.failure_limit);
    previous = { ...(previous || {}), feedback: feedbackForModel(result), consecutive_failures: streak.count };
    await log('feedback_recorded', { round, session_id: session, feedback: result, failure_streak: streak.count });
    return result;
  };
  while (!stopped && Date.now() < deadline) {
    try {
      state = await readState();
      if (state.session_id !== session) throw new Error('Game session changed; restart controller.');
      if (state.game_over || ['Won', 'Lost'].includes(state.win_state)) {
        await log('game_ended', { tick: state.tick, win_state: state.win_state });
        stopReason = 'game_ended'; break;
      }
      if (config.max_tick && state.tick >= config.max_tick) { stopReason = 'tick_limit'; break; }
      if (config.decision_ticks && state.tick < nextTick) { await delay(100); continue; }
      if ((state.last_sequence || 0) < sequence && pendingSince) {
        if (Date.now() - pendingSince < 15000) { await delay(500); continue; }
        await log('ack_timeout', { session_id: session, sequence, tick: state.tick });
        lastError = { round, message: 'ack_timeout: previous command was not acknowledged' };
      }
      pendingSince = 0;
      if (lastCommand || lastError) await feedback(state);
      if (streak?.stop) { stopReason = 'failure_limit'; break; }
      round++;
      const observed = compactState(state), menus = makeCandidates(state);
      await log('round_started', { round, session_id: session, state: observed, menus, previous });
      const roundLog = (event, fields) => log(event, { round, session_id: session, ...fields });
      const plan = await planRound(config, observed, menus, previous, roundLog);
      const latest = await readState();
      if (latest.session_id !== session) throw new Error('Session changed during inference.');
      if (latest.game_over || ['Won', 'Lost'].includes(latest.win_state)) { stopReason = 'game_ended'; break; }
      if (config.max_tick && latest.tick >= config.max_tick) { stopReason = 'tick_limit'; break; }
      if (latest.tick - state.tick > 2250) throw new Error('Model decision exceeded allowed state age.');
      validatePlan(plan.selected, latest.cash);
      const command = {
        version: 1, session_id: session, observed_tick: state.tick, sequence: sequence + 1,
        actions: plan.selected.map(item => item.action), collaboration: plan.collaboration,
      };
      await log(config.mode === 'single' ? 'baseline_decision' : 'coordinator_decision', {
        round, sequence: command.sequence, session_id: session, ...plan.decision, selected: plan.selected,
        observed_tick: state.tick, decision_tick: latest.tick,
      });
      const temporary = path.join(playerDirectory, 'command.pending.json');
      await writeFile(temporary, JSON.stringify(command));
      for (let attempt = 0; ; attempt++) {
        try { await rename(temporary, path.join(playerDirectory, 'command.json')); break; }
        catch (error) { if (attempt >= 4) throw error; await delay(100); }
      }
      sequence = command.sequence;
      pendingSince = Date.now();
      lastCommand = command; commandState = state; lastError = null;
      await log('command_written', { round, ...command });
      previous = { round, summary: plan.decision.answer.summary, actions: command.actions };
      successful++;
    } catch (error) {
      lastError = { round, message: error.message };
      await log('round_failed', { round, session_id: session, error: error.message });
      await feedback(state);
      if (/session changed/i.test(error.message)) { stopReason = 'session_changed'; break; }
      if (streak.stop) { stopReason = 'failure_limit'; break; }
    }
    if (config.decision_ticks) nextTick = (Math.floor(state.tick / config.decision_ticks) + 1) * config.decision_ticks;
    else await delay(Math.min(config.interval * 1000, Math.max(0, deadline - Date.now())));
  }
  if (stopped) stopReason = 'interrupted';
  try { await feedback(await readState()); } catch {}
  await log('controller_finished', { rounds: round, successful_rounds: successful, sequence, stop_reason: stopReason,
    final_tick: state.tick, failure_streak: streak?.count || 0 });
  if (!successful || ['failure_limit', 'session_changed'].includes(stopReason)) process.exitCode = 1;
}
