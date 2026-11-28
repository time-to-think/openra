import path from 'node:path';
import { localEndpoint, localModelName } from './local-runtime.mjs';

export const localModels = {
  economy: { model: 'qwen2.5:1.5b' },
  production: { model: 'qwen3:1.7b', think: false },
  combat: { model: 'llama3.2:3b' },
  coordinator: { model: 'qwen3:4b-instruct' },
};

export function configuration(args = process.argv.slice(2)) {
  const values = {};
  for (let i = 0; i < args.length; i += 2) {
    if (!args[i].startsWith('--') || args[i + 1] === undefined)
      throw new Error('Arguments must be --name value pairs.');
    values[args[i].slice(2)] = args[i + 1];
  }
  const number = (name, fallback, min, max) => {
    const result = Number(values[name] ?? fallback);
    if (!Number.isInteger(result) || result < min || result > max) throw new Error('Invalid --' + name);
    return result;
  };
  const local = localEndpoint(process.env.OLLAMA_LOCAL_URL || 'http://127.0.0.1:11435');
  const mode = values.mode || 'multi';
  if (!['single', 'multi'].includes(mode)) throw new Error('Mode must be single or multi.');
  const profile = mode === 'single' ? { baseline: { model: values.baseline || localModels.coordinator.model } } : localModels;
  const roles = Object.fromEntries(Object.entries(profile).map(([role, spec]) =>
    [role, { ...spec, model: localModelName(values[role] || spec.model), url: local }]));
  if (mode === 'multi' && new Set(Object.values(roles).map(spec => spec.model)).size !== 4)
    throw new Error('The cooperation profile requires four different local model tags.');
  return {
    directory: path.resolve(values.dir || 'Support/llm-live'),
    seconds: number('seconds', 600, 1, 7200), interval: number('interval', 12, 1, 120),
    timeout: number('timeout', 90, 1, 300), max_tick: number('max-tick', 0, 0, 1000000),
    decision_ticks: number('decision-ticks', 0, 0, 10000),
    failure_limit: number('failure-limit', 3, 1, 20),
    seed: values.seed === undefined ? null : number('seed', 0, -2147483648, 2147483647),
    mode, execution_mode: 'local_only', roles,
  };
}
