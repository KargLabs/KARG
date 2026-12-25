"""Long tasks: a request that keeps going while the person is away. reg.job is the one that runs now, or None:
{'task': id or None, 'allow': commands may run without asking, 'model': what answers it when that is not the menu's choice}

What `allow` covers is what the person ticked: commands, and for cloud agents looking something up on the web. Everything KARG has a special
reason to ask about still asks: a command that already ran before a hand-over, private data leaving the Mac, files outside the folder, and
commands that look risky (RISKY). That list is a help, not a wall: a command can do harm in a way it does not know. While away nobody answers, so
a question left open for WAIT seconds counts as a no, and the agent goes on without that step."""
import re, subprocess, os, threading, time

WAIT = float(os.environ.get('KARG_JOB_WAIT') or 600)
ROUNDS = 40                                             # how often a model that stopped at its step limit is told to go on
GO_ON = 'Go on with the same task from where it stopped. Do not repeat what is done. When everything is finished, say so in a short summary.'
SKIPPED = 'Nobody answered for {} minutes, so KARG skipped this step. The task goes on without it.'
RISKY = re.compile(r'''\b(sudo|su|doas|ssh|scp|sftp|rsync|osascript|launchctl|crontab|diskutil|mkfs\S*|dd|shutdown|reboot|halt|killall|pkill|csrutil|spctl|tccutil|security|defaults|chown|xattr|nc|ncat|telnet|eval)\b
    |\brm\b(?=[^|;&]*(\s-\w*[rR]|\s--recursive|\s/|\s~|\s\.\.|\$|\*))|\bfind\b[^|;&]*(-delete|-exec)|\bgit\s+(\S+\s+)*?(push|clean|reset\s+--hard|filter-branch)\b
    |\b(npm|pnpm|yarn|cargo|gem|twine|poetry)\s+(publish|upload|push)\b|\b(gh|aws|gcloud|az|vercel|netlify|heroku|firebase|stripe|kubectl|terraform|docker\s+push)\b
    |\b(curl|wget)\b[^|;&]*(\s-X|\s--request|\s-d\b|\s--data|\s-F\b|\s--form|\s-T\b|\s--upload|\s--post)|\|\s*(ba|z|da)?sh\b|(ba|z|da)?sh\s+<\(|base64\s+(-d|-D|--decode)
    |>\s*/dev/|~/\.|\$HOME/\.|/etc/|/Library/|\.(ssh|aws|gnupg|netrc|karg-trace|zshrc|zprofile|bashrc|bash_profile)\b|\.env\b''', re.X)


def allows(job, name, args, why=''):
    """may this step go ahead because of what the person allowed when the task was set up?"""
    if not job or why: return False
    if name in ('fetch_url', 'web_search') and (job.get('allow') or job.get('goal')): return True
    if not job.get('allow'): return False
    c = str((args or {}).get('command') or '')
    return name == 'run' and bool(c.strip()) and not RISKY.search(c)


def hold(job):
    """seconds a question may stay open, or None for as long as it takes"""
    return WAIT if job and job.get('allow') else None


# ---- a goal (goal.py): a question is kept for the person instead of holding up the work
PARKED = 'Waiting for your OK'
LATER = 'This step needs the person\'s OK. KARG has asked, and the answer may take hours. Do not try it again or do it in another way now. Go on with other parts of the goal.'


def park(job, emit, name, args, why, preview, who):
    """may this step run? Yes only when the person already allowed exactly this one"""
    import goal
    ok, new = goal.ask(job['goal'], name, args, why, preview, who)
    if new: emit({'type': 'question', 'goal': job['goal'], **{k: new[k] for k in ('id', 'name', 'why', 'preview', 'who', 'at')}})
    return ok


def skipped(): return SKIPPED.format(max(1, round(WAIT / 60)))


# ---- the Mac stays awake while a long task runs. Like the switch, this pauses on battery at 20%, and the screen can still turn off
FLOOR = 20
_awake = [None]


def _low():
    try: t = subprocess.run(['/usr/bin/pmset', '-g', 'batt'], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError): return False
    m = re.search(r'(\d+)%', t); return 'Battery Power' in t and bool(m) and int(m[1]) <= FLOOR


def awake(on):
    old, _awake[0] = _awake[0], None
    if old: old.set()
    if not on: return
    end = _awake[0] = threading.Event()
    def go():
        p = None
        while not end.is_set():
            low = _low()
            if p is None and not low: p = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
            elif p is not None and low: p.terminate(); p.wait(); p = None
            end.wait(60)
        if p: p.terminate(); p.wait()
    threading.Thread(target=go, daemon=True).start()
