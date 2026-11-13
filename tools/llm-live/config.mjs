import path from 'node:path';

export function configuration(args = process.argv.slice(2)) {
  const values = {};
  for (let i = 0; i < args.length; i += 2) {
    if (!args[i].startsWith('--') || args[i + 1] === undefined)
      throw new Error('Arguments must be --name value pairs.');
    values[args[i].slice(2)] = args[i + 1];
  }
  const local = process.env.OLLAMA_LOCAL_URL || 'http://127.0.0.1:11434';
  const cloud = process.env.OLLAMA_CLOUD_URL || 'https://ollama.com';
  return {
    directory: path.resolve(values.dir || 'Support/llm-live'),
    seconds: Number(values.seconds || 600),
    interval: Number(values.interval || 12),
    timeout: Number(values.timeout || 90),
    roles: {
      economy: { model: values.economy || 'qwen3:1.7b', url: local, think: false },
      production: { model: values.production || 'qwen3:4b-instruct', url: local },
      combat: { model: values.combat || 'deepseek-v4.1-flash', url: cloud, think: false },
      coordinator: { model: values.coordinator || 'glm-5.3', url: cloud, think: 'low' },
    },
  };
}
