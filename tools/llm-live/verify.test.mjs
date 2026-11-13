import test from 'node:test';
import assert from 'node:assert/strict';
import { verifyEvidence } from './verify.mjs';

function fixture(session = 'session-a') {
  const economy = { id: 'e1', action: { kind: 'produce', actor_id: 8, unit_type: 'powr' } };
  const combat = { id: 'c2', action: { kind: 'attack_move', actor_ids: [2], x: 30, y: 30 } };
  const selected = [economy, combat];
  const response = (role, choices) => {
    const answer = { choices: choices.map(item => item.id), summary: role + ' decision' };
    return { model: role + '-model', answer, raw: JSON.stringify(answer), selected: choices };
  };
  const proposals = ['economy', 'production', 'combat'].map(role => ({
    event: 'specialist_proposal', round: 1, role,
    ...response(role, role === 'economy' ? [economy] : role === 'combat' ? [combat] : []),
  }));
  const coordinator = response('coordinator', selected);
  const collaboration = [...proposals, { role: 'coordinator', ...coordinator }].map(item => ({
    role: item.role, model: item.model, summary: item.answer.summary,
  }));
  const decisions = [
    { event: 'controller_started', roles: {} },
    { event: 'game_connected', session_id: session },
    ...proposals,
    { event: 'coordinator_decision', session_id: session, sequence: 1, round: 1,
      observed_tick: 0, ...coordinator },
    { event: 'command_written', session_id: session, sequence: 1, round: 1, observed_tick: 0,
      actions: selected.map(item => item.action), collaboration },
  ];
  const soldier = { id: 2, type: 'e1', owned: true, movable: true, can_attack: true,
    x: 10, y: 10, health: 100 };
  const observation = (tick, actors) => ({ event: 'observation', session_id: session, tick,
    state: { session_id: session, tick, actors } });
  const evidence = [
    observation(0, [soldier, { id: 7, type: 'powr', owned: true }]),
    { event: 'collaboration_received', session_id: session, sequence: 1, observed_tick: 0,
      tick: 5, collaboration },
    ...selected.map(item => ({ event: 'order_issued', session_id: session, sequence: 1,
      observed_tick: 0, tick: 5, action: item.action })),
    observation(20, [{ ...soldier, x: 12 }, { id: 9, type: 'powr', owned: true }]),
  ];
  return { decisions, evidence };
}

test('requires one correlated four-role chain and observable effects, including replacement production', () => {
  const { decisions, evidence } = fixture();
  const result = verifyEvidence(decisions, evidence);
  assert.equal(result.cooperation_verified, true);
  assert.deepEqual(result.correlated_sequences, [1]);
  assert.deepEqual(result.observed_actor_gains, { powr: 1 });
  assert.equal(result.production_witnesses[0].actor_id, 9);
  assert.equal(result.observed_combat_units_moved, 1);
});

test('writing decisions without actual issued game orders does not verify cooperation', () => {
  const { decisions, evidence } = fixture();
  const result = verifyEvidence(decisions, evidence.filter(event => event.event !== 'order_issued'));
  assert.equal(result.cooperation_verified, false);
  assert.equal(result.issued_orders, 0);
});

test('does not combine proposals and game effects from different sessions', () => {
  const first = fixture('old-session');
  const second = fixture('new-session');
  const result = verifyEvidence([...first.decisions, ...second.decisions],
    [...first.evidence, ...second.evidence.filter(event => event.event === 'observation')]);
  assert.equal(result.session_id, 'new-session');
  assert.equal(result.cooperation_verified, false);
});

test('does not reuse proposals from an earlier controller run in the same session', () => {
  const { decisions, evidence } = fixture();
  const restarted = decisions.filter(event => event.event !== 'specialist_proposal');
  const result = verifyEvidence([...decisions, ...restarted], evidence);
  assert.equal(result.cooperation_verified, false);
  assert.deepEqual(result.correlated_sequences, []);
});

test('rejects mismatched sequence, contribution, or accepted action', () => {
  for (const mutation of ['sequence', 'contribution', 'action']) {
    const { decisions, evidence } = fixture();
    if (mutation === 'sequence')
      evidence.filter(event => event.event === 'order_issued').forEach(event => { event.sequence = 2; });
    if (mutation === 'contribution')
      evidence.find(event => event.event === 'collaboration_received').collaboration =
        [{ role: 'coordinator', model: 'other', summary: 'unrelated' }];
    if (mutation === 'action')
      evidence.find(event => event.event === 'order_issued').action = { kind: 'stop', actor_ids: [2] };
    assert.equal(verifyEvidence(decisions, evidence).cooperation_verified, false, mutation);
  }
});

test('does not attribute existing actors, unrelated gains, or uncommanded movement to models', () => {
  const { decisions, evidence } = fixture();
  const later = evidence.at(-1).state.actors;
  later.find(actor => actor.id === 9).type = 'proc';
  later.find(actor => actor.id === 2).x = 10;
  later.push({ id: 3, type: 'e1', owned: true, movable: true, can_attack: true, x: 20, y: 20 });
  const result = verifyEvidence(decisions, evidence);
  assert.equal(result.cooperation_verified, false);
  assert.deepEqual(result.observed_actor_gains, {});
  assert.equal(result.observed_combat_units_moved, 0);
});

test('accepts full observations encoded as JSON strings', () => {
  const { decisions, evidence } = fixture();
  for (const event of evidence.filter(item => item.event === 'observation'))
    event.state = JSON.stringify(event.state);
  assert.equal(verifyEvidence(decisions, evidence).cooperation_verified, true);
});

test('does not report an earlier success when the latest controller fails to connect', () => {
  const { decisions, evidence } = fixture();
  decisions.push({ event: 'controller_started', roles: {} },
    { event: 'controller_failed', error: 'No live game state.' });
  const result = verifyEvidence(decisions, evidence);
  assert.equal(result.cooperation_verified, false);
  assert.equal(result.session_id, null);
});

test('attributes at most one new actor to each single-unit production order', () => {
  const { decisions, evidence } = fixture();
  evidence.at(-1).state.actors.push({ id: 10, type: 'powr', owned: true });
  const result = verifyEvidence(decisions, evidence);
  assert.deepEqual(result.observed_actor_gains, { powr: 1 });
});
