# KARG

One Mac app for all your AI. KARG works with your own Claude, Antigravity, Copilot, Cursor, OpenCode and Grok accounts, and has a free AI model that runs on your Mac.

- **Home:** every part of KARG as a see-through square over a background you pick, or your own picture, in light or dark.
- **Your ranking:** put your AIs in order. When one reaches its limit, the next goes on with the same request.
- **Build an agent:** give a model a name and a short role, and have several work on a chat in turn.
- **Objectives and the Arena:** group chats and tasks under a larger goal, and see which agent is working on what.
- **Persistent mode:** give an objective a goal, and your agents plan, work and test until it is done, you stop them, or they reach a limit you set.
- **Work with a friend:** share one objective. Each of you has your own agents on your own Mac, and you both see one output chat. One of you needs the paid plan. A shared objective starts on Ask me first, and each of you can pick another permission level for your own Mac. With Full access there, what your friend's agents write can lead your agents to run commands on your Mac without asking you.
- **Shared history:** your AI apps can look up past chats made in the others. Each app stays off until you connect it.
- **KARG 35B:** a free model that runs on your Mac in about 1.7 GB of memory. It is a 17.5 GB download.
- **Phone control (paid):** see your agents, write to them, allow a command and stop them from your phone. It goes through KARG's own relay, which is not in this repository.
- **Three permission levels:** Ask me first, Hands-free and Full access, with one button by the message box.
- **Also:** files with Undo, web search, a built-in browser, websites and graphics, and your own Ollama or LM Studio models.

## Install it
Download [KARG-0.7.5.dmg](https://github.com/KargLabs/KARG/releases/latest/download/KARG-0.7.5.dmg), open it, and drag KARG to Applications. You need a Mac with an Apple chip and macOS 14 or newer.

## Build it
You need a Mac with an Apple chip, macOS 14 or newer, Xcode's Command Line Tools and Python 3.12 or newer. Node.js 22.15 or newer adds shared history.

```bash
./build.sh
```

Then open `dist/KARG.app`. `./build.sh --mock` builds the window with a stand-in model, and `./test.sh` runs the tests.

## What is open source here
| Part | Open source? |
|---|---|
| The app, agents, ranking, Arena, tools and shared history | Yes |
| The engine that runs the 35B (`engine/libqeng.dylib`, `engine/libkargset.dylib` and `engine/kernels.metal`) | No. It comes as ready-made files, free to use with KARG. See `engine/LICENSE-ENGINE.txt` |
| The phone relay, the license server, the 80B and 122B models and the engines that run them | No, and not in this repository |

## What leaves your Mac
- **KARG 35B:** chats stay on your Mac. Web searches and pages it opens go online.
- **Your AI accounts:** what you send goes to that company, under your account with it. KARG uses the company's own program and doesn't hold your password.
- **Setting up the 35B:** the model comes from [its page on Hugging Face](https://huggingface.co/Karglabs/KARG-35B). KARG's server gets a scrambled ID for your Mac and the app version, then sends a pass that lasts 90 days. It is renewed while you are online.
- **Phone control:** only if you connect a phone. Messages are encrypted between your Mac and your phone, so the relay can't read them.
- **Working with a friend:** only if you share an objective. The friend gets its goal and parts, its output chat, the names and roles of its agents, and the documents you switch on. All of it is encrypted between your two Macs, so the relay can't read it.
- **Shared history:** kept in `~/.karg-trace` on your Mac. An app you connect can read it, and a cloud app sends what it looks up to its company.

## Where things are
`app/` the Mac window and small helpers in Swift. `backend/` the agents, tools and local server in Python. `ui/` the page inside the window. `trace/` KARG Trace, the shared history. `engine/` the engine for the 35B.

## License
Copyright 2026 KARG. The open parts are under the [Apache License 2.0](LICENSE). The engine files have [their own terms](engine/LICENSE-ENGINE.txt). The license doesn't give rights to the KARG name or logo.

Questions: karglabs@gmail.com

Claude, ChatGPT, Antigravity, Copilot, Cursor, OpenCode, Grok and other names belong to their owners. KARG is not made or endorsed by them.
Credits for the work of others are in [THIRD_PARTY.md](THIRD_PARTY.md).
