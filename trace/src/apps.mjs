// AI apps that only need an entry in their own MCP settings file, and what each app does with the history it looks up.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const home = (...p) => path.join(os.homedir(), ...p);
const support = (...p) => home('Library/Application Support', ...p);
const there = (...list) => list.some((p) => p && fs.existsSync(p));
const app = (name) => [`/Applications/${name}.app`, home('Applications', `${name}.app`)];
const firstOf = (...list) => list.find((p) => fs.existsSync(p)) || list[0];
const plain = ({ command, args }) => ({ command, args });

/** Who receives what an app looks up. `local` apps run their models on this Mac. */
export const PRIVACY = {
  karg: { local: true, text: 'Its models run on this Mac.' },
  claude: { text: 'What it looks up is sent to Anthropic.' },
  'claude-app': { text: 'What it looks up is sent to Anthropic.' },
  codex: { text: 'What it looks up is sent to OpenAI.' },
  antigravity: { text: 'What it looks up is sent to Google, or to the maker of the model you chose.' },
  gemini: { text: 'What it looks up is sent to Google.' },
  cursor: { text: 'What it looks up is sent to Cursor and to the maker of the model you chose.' },
  windsurf: { text: 'What it looks up is sent to Windsurf and to the maker of the model you chose.' },
  vscode: { text: 'What it looks up is sent to GitHub, or to the maker of the model you chose.' },
  opencode: { text: 'What it looks up is sent to the maker of the model you chose. It stays here only if that model runs on this Mac.' },
  lmstudio: { local: true, text: 'Models you downloaded in LM Studio run on this Mac.' },
  other: { text: 'What it looks up is sent wherever that app sends your chats.' },
};

const lmStudio = () => { try { return fs.readFileSync(home('.lmstudio-home-pointer'), 'utf8').trim() || home('.lmstudio'); } catch { return home('.lmstudio'); } };

export const APPS = {
  'claude-app': {
    name: 'Claude app', file: () => support('Claude/claude_desktop_config.json'), key: 'mcpServers', entry: plain,
    found: () => there(...app('Claude')), quit: 'Claude', note: 'Quit the Claude app before you change this.',
  },
  cursor: { name: 'Cursor', file: () => home('.cursor/mcp.json'), key: 'mcpServers', entry: plain, found: () => there(home('.cursor'), ...app('Cursor')) },
  vscode: {
    name: 'VS Code', file: () => support('Code/User/mcp.json'), key: 'servers', entry: (m) => ({ type: 'stdio', ...plain(m) }),
    found: () => there(support('Code/User'), ...app('Visual Studio Code')),
  },
  windsurf: {
    name: 'Windsurf', file: () => firstOf(home('.codeium/windsurf/mcp_config.json'), home('.codeium/mcp_config.json')), key: 'mcpServers', entry: plain,
    found: () => there(home('.codeium/windsurf'), ...app('Windsurf')),
  },
  gemini: {
    name: 'Gemini CLI', file: () => home('.gemini/settings.json'), key: 'mcpServers', entry: plain,
    // Antigravity shares the .gemini folder, so the folder alone proves nothing.
    found: () => there(home('.gemini/settings.json'), '/opt/homebrew/bin/gemini', '/usr/local/bin/gemini', home('.local/bin/gemini')),
  },
  lmstudio: { name: 'LM Studio', file: () => path.join(lmStudio(), 'mcp.json'), key: 'mcpServers', entry: plain, found: () => there(...app('LM Studio')) },
  opencode: {
    name: 'OpenCode', file: () => firstOf(home('.config/opencode/opencode.json'), home('.config/opencode/opencode.jsonc')), key: 'mcp',
    entry: ({ command, args }) => ({ type: 'local', command: [command, ...args], enabled: true }), found: () => there(home('.config/opencode'), home('.opencode')),
  },
};
