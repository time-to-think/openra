import test from 'node:test';
import assert from 'node:assert/strict';
import { access } from 'node:fs/promises';
import path from 'node:path';
import { buildCandidates, failureCategory } from './tuning-candidates.mjs';
import { auditRun, argumentsForAudit } from './tuning-audit.mjs';

function fixture() {
  const item = { id: 'p1', description: 'Produce Concrete Wall (brik) via Defense', cost: 100,
    action: { kind: 'produce', actor_id: 3, unit_type: 'brik' } };
  const response = { model: 'local-model', answer: { choices: ['p1'], summary: 'Build a wall.' },
    raw: '{"choices":["p1"],"summary":"Build a wall."}', selected: [item] };
  const decisions = [
    { event: 'controller_started' }, { event: 'game_connected', session_id: 'a' },
    { event: 'round_started', session_id: 'a', round: 1,
      state: { session_id: 'a', tick: 10, cash: 1000, owned_counts: { brik: 0 } },
      menus: { production: [item], economy: [], combat: [] } },
    { event: 'specialist_proposal', session_id: 'a', round: 1, role: 'production', ...response },
    { event: 'coordinator_response', session_id: 'a', round: 1, ...response },
    { event: 'coordinator_decision', session_id: 'a', round: 1, sequence: 1, observed_tick: 10, ...response },
    { event: 'command_written', session_id: 'a', round: 1, sequence: 1, observed_tick: 10, actions: [item.action] },
  ];
  const evidence = [{ event: 'order_issued', session_id: 'a', sequence: 1,
    observed_tick: 10, tick: 15, action: item.action }];
  const verified = { session_id: 'a', run: 1, correlated_sequences: [1],
    production_witnesses: [{ sequence: 1, type: 'brik', actor_id: 100, first_seen_tick: 30 }],
    combat_witnesses: [] };
  return { decisions, evidence, verified, item };
}
test('legal executed walls remain unreviewed and never become gold examples', () => {
  const f = fixture();
  const result = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
  assert.equal(result.samples.length, 2);
  assert.equal(result.stats.considered_responses, 2);
  for (const sample of result.samples) {
    assert.equal(sample.quality.gold, false);
    assert.equal(sample.quality.strategy_quality, 'unreviewed');
    assert.equal(sample.quality.execution_label, 'verified_execution');
    assert.ok(sample.quality.review_flags.includes('wall_construction_requires_strategy_review'));
  }
  assert.equal(result.stats.gold_samples, 0);
});
test('same sequence from another session cannot verify an action', () => {
  const f = fixture();
  f.evidence[0].session_id = 'other';
  const result = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
  assert.ok(result.samples.every(sample => sample.quality.execution_label === 'unverified'));
});
test('unknown IDs, invalid JSON, and empty choices are excluded from candidate output', () => {
  for (const raw of ['{"choices":["invented"],"summary":"bad"}', 'not JSON', '{"choices":[],"summary":"wait"}']) {
    const f = fixture();
    f.decisions.find(event => event.event === 'specialist_proposal').raw = raw;
    const result = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
    assert.equal(result.samples.some(sample => sample.role === 'production'), false, raw);
    assert.ok(Object.keys(result.stats.excluded).length > 0);
  }
});
test('distinguishes empty valid menus from unexplained abstention with available actions', () => {
  const f = fixture();
  const proposal = f.decisions.find(event => event.event === 'specialist_proposal');
  proposal.raw = '{"choices":[],"summary":"wait"}';
  const withOptions = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
  assert.equal(withOptions.stats.role_activity.production.empty_with_options, 1);
  f.decisions.find(event => event.event === 'round_started').menus.production = [];
  const emptyMenu = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
  assert.equal(emptyMenu.stats.role_activity.production.empty_menu, 1);
});
test('a duplicate production queue is a legal-plan error, not a gold response', () => {
  const f = fixture();
  const other = { ...f.item, id: 'p2', action: { ...f.item.action, unit_type: 'pbox' } };
  f.decisions.find(event => event.event === 'round_started').menus.production.push(other);
  f.decisions.find(event => event.event === 'specialist_proposal').raw =
    '{"choices":["p1","p2"],"summary":"Both use one queue."}';
  const result = buildCandidates(f.decisions, f.evidence, f.verified, 'run');
  assert.equal(result.stats.excluded.illegal_or_unknown_choice, 1);
  assert.equal(result.samples.some(sample => sample.role === 'production'), false);
});
test('future observed effects stay outside reconstructed model input', () => {
  const f = fixture();
  const sample = buildCandidates(f.decisions, f.evidence, f.verified, 'run').samples[0];
  assert.equal(sample.input.game.tick, 10);
  assert.equal(sample.input.previous, null);
  assert.equal(JSON.stringify(sample.input).includes('first_seen_tick'), false);
  assert.equal(sample.audit_outcomes_not_model_input.production[0].first_seen_tick, 30);
  assert.equal(sample.split_group, 'a');
});
test('later controller attempts cannot reuse old response records', () => {
  const f = fixture();
  f.decisions.push({ event: 'controller_started' }, { event: 'game_connected', session_id: 'a' });
  const result = buildCandidates(f.decisions, f.evidence, { ...f.verified, run: 2 }, 'run');
  assert.equal(result.samples.length, 0);
});
test('candidate limits are explicit and preserve the no-gold invariant', () => {
  const f = fixture();
  const result = buildCandidates(f.decisions, f.evidence, f.verified, 'run', 1);
  assert.equal(result.samples.length, 1);
  assert.equal(result.stats.excluded.candidate_limit, 1);
  assert.equal(result.stats.gold_samples, 0);
});
test('runtime failures are distinguished from queue legality and response format', () => {
  assert.equal(failureCategory('The operation was aborted due to timeout'), 'runtime_or_freshness');
  assert.equal(failureCategory('Two commands compete for one production queue.'), 'legality_or_live_state');
  assert.equal(failureCategory('Unknown candidate ID.'), 'format_or_menu');
});
test('CLI rejects invalid export limits and duplicate source runs', () => {
  assert.throws(() => argumentsForAudit(['--run', 'x', '--out', 'y', '--limit', '1001']));
  assert.throws(() => argumentsForAudit(['--run', 'x', '--run', 'x', '--out', 'y']));
  assert.equal(argumentsForAudit(['--run', 'x', '--out', 'y']).limit, 200);
});
test('recorded all-local run is audited offline with no gold or invented success', async t => {
  const directory = path.resolve('Support/llm-live/runs/local-only-02');
  try { await access(path.join(directory, 'decisions.jsonl')); }
  catch { t.skip('Recorded local-only fixture is unavailable.'); return; }
  const result = await auditRun(directory, 200);
  assert.equal(result.summary.gold_samples, 0);
  assert.equal(result.summary.role_activity.economy.empty_with_options, 12);
  assert.equal(result.summary.selected_actions['production:produce:brik'], 12);
  assert.ok(result.samples.every(sample => sample.quality.gold === false));
});

test('baseline candidates retain actual prior feedback and never claim four-role verification', () => {
  const f = fixture();
  const observed = f.decisions.find(event => event.event === 'round_started');
  observed.previous = { feedback: { acknowledgement: 'rejected', notes: ['Queue unavailable.'] }, consecutive_failures: 1 };
  const response = f.decisions.find(event => event.event === 'coordinator_decision');
  f.decisions = f.decisions.filter(event => !['specialist_proposal', 'coordinator_response', 'coordinator_decision'].includes(event.event));
  f.decisions.push({ ...response, event: 'baseline_response' }, { ...response, event: 'baseline_decision' });
  const verified = { ...f.verified, correlated_sequences: [], production_witnesses: [] };
  const result = buildCandidates(f.decisions, f.evidence, verified, 'single-run');
  assert.equal(result.samples.length, 1);
  assert.equal(result.samples[0].role, 'baseline');
  assert.deepEqual(result.samples[0].input.previous, observed.previous);
  assert.equal(result.samples[0].quality.execution_label, 'unverified');
  assert.equal(result.samples[0].quality.gold, false);
});

test('baseline output exceeding a role limit is excluded even within the overall limit', () => {
  const f = fixture();
  const observed = f.decisions.find(event => event.event === 'round_started');
  const choices = [1, 2].map(id => ({ id: 'e' + id, description: 'Economic move', cost: 0,
    action: { kind: 'move', actor_ids: [id], x: 10, y: 10 } }));
  observed.menus.economy = choices;
  f.decisions.push({ event: 'baseline_response', session_id: 'a', round: 1, model: 'local',
    raw: '{"choices":["e1","e2"],"summary":"Too many economy actions."}' });
  const result = buildCandidates(f.decisions, f.evidence, f.verified, 'single-run');
  assert.equal(result.samples.some(sample => sample.role === 'baseline'), false);
  assert.equal(result.stats.excluded.illegal_or_unknown_choice, 1);
});
