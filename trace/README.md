# KARG Trace

A map of every prompt, reply and file from all of your AI tools and accounts. It runs on your own computer and sends nothing anywhere.

## Open it
It is part of KARG, under Trace. To run it alone, use `npm start` and open http://localhost:4747. The first time, choose a name and password. Needs Node.js 22.15 or newer.

## What it reads
| Tool | How |
|---|---|
| Claude Code, Codex, KARG | Automatically, every 15 seconds while the app is open |
| Antigravity | Automatically. Its oldest chats are locked, so those need the free [agy-reader](https://github.com/mjacobs/agy-reader) tool |
| Claude and ChatGPT apps | Add the .zip from each account's Export data, under Connections |
| Any other AI | MCP, or the small web API shown under Connections |

It only reads the tools' own history files. It never changes or deletes them. Once a chat is on the map it stays, even if the tool deletes its copy.

## Sharing your history with your AI apps
Under Connections, click **Connect** next to an app. It can then look up your past chats, whichever AI they were in. Apps that can connect: KARG, Claude Code, Codex, Antigravity, the Claude app, Cursor, VS Code, Windsurf, Gemini CLI, LM Studio and OpenCode. Others can use the settings under "Any other AI". The ChatGPT website can't connect.

Every app is off until you connect it. Before a cloud app is connected, KARG Trace says who receives what it looks up. Turning an app off stops it at once, but can't take back what was already sent. An app connected with an older version may keep access until you restart it.

New chats in Claude Code and Codex also start with your newest work in that folder. KARG gets a shorter note. Antigravity gets a rule asking it to check first.

## Accounts
Codex records which account a chat belongs to. Claude Code does not, so its older chats start in one group. New Claude chats are labeled with the account that is signed in at the time. You can move a chat to another account from its card, and double-click an account to rename it.

## Good to know
- The password locks the map in the browser. It does not encrypt the archive, `~/.karg-trace/history.db`, which only your Mac user can open.
- Common kinds of keys and tokens are masked before they are stored. Unusual ones may not be recognized.
- Settings files are copied to `<name>.before-karg-trace` before the first change.
- To remove it, turn the connections off, then delete this folder and `~/.karg-trace`.

Developers: `npm test`.
