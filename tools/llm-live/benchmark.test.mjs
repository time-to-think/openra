import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, unlink, rmdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { makePlan, analyzeRun, summarizeRun, renderReport } from './benchmark.mjs';

function fixture({ tick = 3001, win = 'Undefined', mode = 'single', seed = 104729 } = {}) {
  const session_id = 'current-session';
  const tank = { id: 1, type: '2tnk', owned: true, movable: true, can_attack: true, owner: 'Llm', x: 1, y: 1, health: 100 };
  const factory = { id: 2, type: 'weap', owned: true, is_building: true, owner: 'Llm', x: 2, y: 2, health: 100 };
  const observation = (at, actors, state = 'Undefined') => ({ event: 'observation', session_id,
    state: { session_id, tick: at, cash: at === 1 ? 10000 : 9500, random_seed: seed,
      bot_random_seed: seed ^ 0x5EED1234, actors, win_state: state } });
  const decisions = [
    { event: 'controller_started', mode, seed, max_tick: 3000, decision_ticks: 250, roles: { baseline: 'qwen3:4b-instruct' } },
    { event: 'game_connected', session_id },
    { event: 'model_call_started', role: 'baseline', request_id: 'baseline:1' },
    { event: 'model_call_finished', role: 'baseline', request_id: 'baseline:1', milliseconds: 1000, input_tokens: 100, output_tokens: 10 },
    { event: 'baseline_response', milliseconds: 1000, input_tokens: 100, output_tokens: 10 },
    { event: 'baseline_decision', milliseconds: 1000, input_tokens: 100, output_tokens: 10 },
    { event: 'command_written', session_id, sequence: 1, actions: [{ kind: 'produce', unit_type: 'e1' }] },
    { event: 'controller_finished', rounds: 1, successful_rounds: 1 },
  ];
  const evidence = [observation(1, [tank, factory]),
    { event: 'order_issued', session_id, tick: 50, sequence: 1, action: { kind: 'produce', unit_type: 'e1' } },
    observation(tick, [factory, { ...tank, id: 3, type: 'e1' },
      { ...factory, id: 4, type: 'brik' }], win)];
  return { decisions, evidence, expected: { mode, seed, max_tick: 3000, decision_ticks: 250 } };
}

test('pairs all seeds and alternates order without claiming perfect odd-pair balance', () => {
  const plan = makePlan();
  assert.deepEqual(plan.map(r => r.mode), ['single', 'multi', 'multi', 'single', 'single', 'multi']);
  assert.equal(new Set(plan.map(r => r.id)).size, 6);
  assert.throws(() => makePlan([1, 1, 2]), /distinct/);
  assert.throws(() => makePlan([1, 2]), /three/);
  assert.throws(() => makePlan([1, 2, 2147483648]), /Int32/);
});

test('single model execution is audited without requiring a multi-role chain', () => {
  const f = fixture(), result = analyzeRun(f.decisions, f.evidence, f.expected);
  assert.equal(result.valid, true);
  assert.equal(result.execution_verified, true);
  assert.equal(result.outcome, 'unfinished');
  assert.equal(result.model_calls, 1);
  assert.equal(result.per_role[0].input_tokens, 100);
  assert.equal(result.per_role[0].output_tokens, 10);
  assert.equal(result.latency.count, 1);
});

test('separates military gains, walls, cash balance, and net surviving army', () => {
  const f = fixture(), result = analyzeRun(f.decisions, f.evidence, f.expected);
  assert.equal(result.observed_new_owned_actors.army, 1);
  assert.equal(result.observed_new_owned_actors.walls, 1);
  assert.equal(result.observed_new_owned_actors.buildings, 0);
  assert.equal(result.delta.army, 0);
  assert.equal(result.final.cash, 9500);
  assert.equal(result.final.buildings, 1);
});

test('records only explicit in-horizon terminal states as wins or losses', () => {
  for (const [win, outcome] of [['Won', 'win'], ['Lost', 'loss']]) {
    const f = fixture({ tick: 1251, win }), result = analyzeRun(f.decisions, f.evidence, f.expected);
    assert.equal(result.outcome, outcome);
    assert.equal(result.valid, true);
    assert.equal(result.horizon_reached, false);
  }
  const late = fixture({ win: 'Won' });
  assert.equal(analyzeRun(late.decisions, late.evidence, late.expected).outcome, 'unfinished');
});

test('unfinished early stops and overly late observations invalidate paired endpoint comparisons', () => {
  for (const tick of [2501, 3200]) {
    const f = fixture({ tick });
    assert.equal(analyzeRun(f.decisions, f.evidence, f.expected).valid, false);
  }
});

test('requires observed shared and normal-bot seeds plus the requested decision schedule', () => {
  for (const field of ['random_seed', 'bot_random_seed']) {
    const f = fixture(); f.evidence[0].state[field]++;
    assert.equal(analyzeRun(f.decisions, f.evidence, f.expected).valid, false);
  }
  const f = fixture(); f.decisions[0].decision_ticks = 500;
  assert.equal(analyzeRun(f.decisions, f.evidence, f.expected).valid, false);
});

test('failed requests remain separate from response rejection and round failure', () => {
  const f = fixture();
  f.decisions.splice(-1, 0, { event: 'model_call_started', role: 'baseline', request_id: 'baseline:251' },
    { event: 'model_call_failed', role: 'baseline', request_id: 'baseline:251', milliseconds: 90000 },
    { event: 'model_response_rejected' }, { event: 'round_failed' });
  const r = analyzeRun(f.decisions, f.evidence, f.expected);
  assert.equal(r.model_calls, 2);
  assert.equal(r.model_call_failures, 1);
  assert.equal(r.response_rejections, 1);
  assert.equal(r.failed_rounds, 1);
  assert.equal(r.per_role[0].token_reporting_calls, 1);
  assert.equal(r.latency.p95_ms, 90000);
});

test('does not borrow orders or model calls from an earlier session/controller', () => {
  const f = fixture();
  const decisions = [{ event: 'controller_started' }, { event: 'model_call_started', role: 'old' }, ...f.decisions];
  const evidence = f.evidence.map(e => e.event === 'order_issued' ? { ...e, session_id: 'old-session' } : e);
  const r = analyzeRun(decisions, evidence, f.expected);
  assert.equal(r.model_calls, 1);
  assert.equal(r.issued_orders, 0);
  assert.equal(r.execution_verified, false);
});

test('summarizes raw disk records, and refuses silently corrupted JSONL', async () => {
  const directory = await mkdtemp(path.join(tmpdir(), 'openra-benchmark-'));
  const sub = path.join(directory, 'Llm'); await mkdir(sub);
  const decisionFile = path.join(directory, 'decisions.jsonl'), evidenceFile = path.join(sub, 'evidence.jsonl');
  try {
    const f = fixture();
    await writeFile(decisionFile, f.decisions.map(JSON.stringify).join('\n') + '\n');
    await writeFile(evidenceFile, f.evidence.map(JSON.stringify).join('\n') + '\n');
    assert.equal((await summarizeRun(directory, f.expected)).valid, true);
    await writeFile(decisionFile, '{unfinished');
    await assert.rejects(summarizeRun(directory), SyntaxError);
  } finally { await unlink(decisionFile); await unlink(evidenceFile); await rmdir(sub); await rmdir(directory); }
});

test('report labels time-limited runs unfinished and distinguishes walls from useful structures', () => {
  const f = fixture(), run = { id: 'test', ...analyzeRun(f.decisions, f.evidence, f.expected) };
  const text = renderReport({ config_hash: 'abc', runs: [run] });
  assert.match(text, /unfinished/);
  assert.match(text, /never a draw/);
  assert.match(text, /New buildings \/ walls/);
  assert.match(text, /Cash balance is not income/);
});
