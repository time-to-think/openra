import test from 'node:test';
import assert from 'node:assert/strict';
import { parseObject } from './ollama.mjs';
import { makeCandidates, selectCandidates, validatePlan } from './candidates.mjs';

test('extracts JSON through markdown and braces in strings', () => {
  assert.deepEqual(parseObject('<think>reason</think>\n```json\n{"choices":[],"summary":"a } brace"}\n```'),
    { choices: [], summary: 'a } brace' });
  assert.throws(() => parseObject('{"choices":['));
});
test('rejects invented model actions and conflicts instead of silently executing defaults', () => {
  const menu = [{ id: 'p1', cost: 100, description: 'Rifle via Infantry',
    action: { kind: 'produce', actor_id: 5, unit_type: 'e1' } }];
  assert.throws(() => selectCandidates({ choices: ['p999'], summary: 'invented' }, menu, 2));
  assert.throws(() => validatePlan([menu[0], { ...menu[0], id: 'p2' }], 1000));
  assert.throws(() => validatePlan(menu, 50));
});
test('only offers idle affordable queues and excludes harvesters from combat', () => {
  const state = {
    cash: 500, actors: [
      { id: 1, type: 'harv', owned: true, movable: true, can_attack: false, harvester: true },
      { id: 2, type: 'e1', owned: true, movable: true, can_attack: true },
    ],
    queues: [
      { actor_id: 4, type: 'Building', queued: [], buildable: [
        { name: 'powr', cost: 300 }, { name: 'proc', cost: 1400 }] },
      { actor_id: 5, type: 'Infantry', queued: [{ name: 'e1' }],
        buildable: [{ name: 'e1', cost: 100 }] },
    ],
  };
  const menus = makeCandidates(state);
  assert.deepEqual(menus.economy.map(item => item.action.unit_type), ['powr']);
  assert.equal(menus.production.length, 0);
  assert.ok(menus.combat.every(item => item.action.actor_ids.every(id => id === 2)));
});

test('uses actual map bounds and clamps base defense targets inside the map', () => {
  const state = {
    cash: 0, queues: [], map: { left: 10, top: 20, right: 30, bottom: 40 },
    actors: [
      { id: 1, type: 'fact', owned: true, is_building: true, x: 28, y: 38 },
      { id: 2, type: 'e1', owned: true, movable: true, can_attack: true },
    ],
  };
  const menu = makeCandidates(state).combat;
  assert.deepEqual(menu.find(item => item.description.startsWith('Regroup')).action,
    { kind: 'attack_move', actor_ids: [2], x: 29, y: 39 });
  assert.deepEqual(menu.find(item => item.description.startsWith('Scout')).action,
    { kind: 'attack_move', actor_ids: [2], x: 20, y: 30 });
});

test('uses game-provided names and excludes buildings the placement adapter cannot place', () => {
  const state = { cash: 5000, actors: [], queues: [{ actor_id: 3, type: 'Building', queued: [],
    buildable: [
      { name: 'syrd', cost: 1000, is_building: true, placement_possible: false, display_name: 'Naval Yard' },
      { name: 'fix', cost: 1200, is_building: true, placement_possible: true, display_name: 'Service Depot' },
    ] }] };
  const menu = makeCandidates(state).production;
  assert.equal(menu.length, 1);
  assert.equal(menu[0].action.unit_type, 'fix');
  assert.match(menu[0].description, /Service Depot/);
});
