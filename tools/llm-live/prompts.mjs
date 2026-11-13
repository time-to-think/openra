const response = 'Return only one JSON object: {"choices":["ID"],"summary":"brief reason"}. ' +
  'Use only IDs from the supplied menu. An empty choices array is valid. Never invent an action or ID.';
const responsibilities = {
  economy: 'Manage power, income and storage. Expand income when useful; maintain adequate power. ' +
    'Choose at most one economic action. Explain how it supports production or combat.',
  production: 'Manage army production and supporting military buildings. Choose at most two actions ' +
    'from different queues, keep the total affordable, and avoid excess duplicate production buildings.',
  combat: 'Command the existing army. Choose at most one action, considering enemy pressure, army size, ' +
    'defending the base, and scouting. Do not command harvesters.',
};

export function specialistPrompt(role) {
  return 'You are the ' + role + ' specialist controlling an actual running OpenRA Red Alert game. ' +
    'Every selected action may execute in the live game. ' + responsibilities[role] + ' ' + response;
}

export const coordinatorPrompt =
  'You are the final coordinator for an actual running OpenRA Red Alert game. ' +
  'Three independent specialists have proposed actions using the SAME observation. ' +
  'Resolve shared-resource and unit conflicts. Accept a coordinated subset of their proposed IDs only, ' +
  'at most four actions. You may reject all. Never add a candidate that no specialist proposed. ' +
  'Prioritize keeping the base powered, useful army production and sensible combat. ' +
  'Check affordability and use at most one action per production queue and one combat action. ' +
  'Explain the tradeoff and which specialists you accepted. ' + response;

export function roleInput(state, menu, previous) {
  return JSON.stringify({
    game: state, menu: menu.map(({ id, description, cost }) => ({ id, description, cost })),
    previous: previous || null,
  });
}
