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
  const local = localEndpoint(process.env.OLLAMA_LOCAL_URL || 'http://127.0.0.1:11435');
  const roles = Object.fromEntries(Object.entries(localModels).map(([role, spec]) =>
    [role, { ...spec, model: localModelName(values[role] || spec.model), url: local }]));
  if (new Set(Object.values(roles).map(spec => spec.model)).size !== 4)
    throw new Error('The cooperation profile requires four different local model tags.');
  return {
    directory: path.resolve(values.dir || 'Support/llm-live'),
    seconds: Number(values.seconds || 600),
    interval: Number(values.interval || 12),
    timeout: Number(values.timeout || 90),
    execution_mode: 'local_only', roles,
  };
}
