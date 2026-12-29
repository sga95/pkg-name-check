#!/usr/bin/env python3
"""pkgcheck: look a package name up on its registry before anything installs it.

Standard library only, one file, never installs or imports the package it checks.
It reads public registry metadata (PyPI simple API and JSON API, npm registry).

    pkgcheck.py pypi requests npm left-pad              check names
    pkgcheck.py --command "pip install requests flask"  check every name in a shell command
    pkgcheck.py --hook                                   Claude Code PreToolUse hook (JSON on stdin)
    pkgcheck.py --selftest                               offline checks of the rules

Exit code: 0 ok, 1 warn, 2 block, 3 the registry could not be asked.
"""
import collections
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

YOUNG_DAYS = 90      # a first upload younger than this gets a warning
TINY_BYTES = 10_000  # every file of every release together
PLACEHOLDER = re.compile(
    r"placeholder|reserved|name reservation|defensive|security holding|dependency confusion|"
    r"no functionality|not yet (released|implemented)|coming soon", re.I)
PLACEHOLDER_VERSION = re.compile(r"^0\.0\.[01]([.-].*)?$|^99+\.|^999")
UA = {"User-Agent": "pkgcheck/0.2"}
ORDER = {"ok": 0, "warn": 1, "block": 2, "error": 3}


def fetch(url, accept="application/json"):
    """Return (http status, parsed JSON or None)."""
    req = urllib.request.Request(url, headers={**UA, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def normalize_pypi(name):
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503


def judge_pypi(status, simple, summary=None, today=None):
    """Pure rule: registry answers in, (level, [reasons]) out."""
    today = today or dt.datetime.now(dt.timezone.utc)
    if status == 404:
        return "block", ["no project with this name on PyPI: the install line is wrong, "
                         "and anyone could register the name"]
    if status != 200 or simple is None:
        return "error", [f"PyPI answered HTTP {status}"]
    state = (simple.get("project-status") or {}).get("status", "active")
    if state == "quarantined":
        return "block", ["quarantined on PyPI"]
    files = [f for f in simple.get("files", []) if not f.get("yanked")]
    if not files:
        return "warn", ["registered but no installable files"]
    why = []
    if state != "active":
        why.append(f"project status is {state}")
    versions = simple.get("versions") or []
    if len(versions) == 1 and PLACEHOLDER_VERSION.search(versions[0]):
        why.append(f"single release {versions[0]}")
    if sum(f.get("size") or 0 for f in files) < TINY_BYTES:
        why.append(f"all files together are under {TINY_BYTES} bytes")
    times = [f["upload-time"] for f in files if f.get("upload-time")]
    if times:
        first = dt.datetime.fromisoformat(min(times).replace("Z", "+00:00"))
        age = (today - first).days
        if age < YOUNG_DAYS:
            why.append(f"first upload {age} days ago")
    if summary and PLACEHOLDER.search(summary):
        why.append(f"summary reads as a placeholder: {summary[:80]!r}")
    return ("warn", why) if why else ("ok", [])


def check_pypi(name):
    q = urllib.parse.quote(normalize_pypi(name))
    status, simple = fetch(f"https://pypi.org/simple/{q}/", "application/vnd.pypi.simple.v1+json")
    summary = None
    if status == 200:
        s2, meta = fetch(f"https://pypi.org/pypi/{q}/json")
        if s2 == 200 and meta:
            summary = (meta.get("info") or {}).get("summary")
    return judge_pypi(status, simple, summary)


def judge_npm(status, latest):
    if status == 404:
        return "block", ["no package with this name on npm: the install line is wrong, "
                         "and anyone could register the name"]
    if status != 200 or latest is None:
        return "error", [f"npm answered HTTP {status}"]
    why = []
    version = str(latest.get("version", ""))
    if version.endswith("-security"):
        why.append(f"version {version} is a security holding package")
    desc = latest.get("description") or ""
    if PLACEHOLDER.search(desc):
        why.append(f"description reads as a placeholder: {desc[:80]!r}")
    # shortcut: package age is not read (needs the full packument, megabytes for big packages),
    # upgrade when young but real-looking npm packages must be caught.
    return ("warn", why) if why else ("ok", [])


def check_npm(name):
    q = urllib.parse.quote(name, safe="@")
    return judge_npm(*fetch(f"https://registry.npmjs.org/{q}/latest"))


CHECKS = {"pypi": check_pypi, "npm": check_npm}

# Options that take a value, so the next word is not a package name.
PIP_VALUE_OPTS = set("""
    -r --requirement -c --constraint -e --editable -i --index-url --extra-index-url -f --find-links -t --target
    --prefix --root --platform --python-version --implementation --abi --cache-dir --src --upgrade-strategy
    --only-binary --no-binary -C --config-settings --config-setting --report --trusted-host --proxy --cert
    --client-cert --log --timeout --retries --progress-bar --exists-action --use-feature --root-user-action
    --keyring-provider -d --dest -w --wheel-dir --group --python -p --with --with-requirements --with-editable --from
    --spec --preinstall --suffix --pip-args --extra --optional --index --default-index --rev --tag --branch
    --directory --project --config-file --env-file --exclude-newer --link-mode --resolution --prerelease -P
    --upgrade-package --reinstall-package --refresh-package --no-build-package --no-binary-package --override
    --overrides -b --build-constraints --script --package --marker -m --default-timeout --global-option --build-option
    --log-file --local-log --pypi-url --source --source-dir --source-directory --destination-dir
    --destination-directory --use-deprecated --allow-insecure-host --color --bounds --config-settings-package
    --constraints --requirements --excludes --exclude-newer-package --fork-strategy --index-strategy
    --no-build-isolation-package --no-editable-package --no-sources-package --no-install-package --python-platform
    --torch-backend --upgrade-group --no-extra --no-group --only-group --with-executables-from""".split())
NPM_VALUE_OPTS = {tool: set("""
    --registry --tag --cache --loglevel --cpu --os --libc --otp --proxy --https-proxy --cafile --ca --omit
    """.split() + opts.split()) for tool, opts in {
    "npm": """
        --prefix -C -w --workspace --include --before --install-strategy --location -L --scope --depth --userconfig
        --globalconfig --script-shell --node-options --noproxy --maxsockets --fetch-timeout --fetch-retries
        --fetch-retry-factor --fetch-retry-mintimeout --fetch-retry-maxtimeout --cache-min --cache-max --cert --key
        --local-address --lockfile-version --logs-dir --logs-max --save-prefix --user-agent --umask --audit-level
        --auth-type --access --also --only --git --shell --init-module""",
    "pnpm": """
        -C --dir --filter -F --filter-prod --store-dir --virtual-store-dir --reporter --lockfile-dir --modules-dir
        --changed-files-ignore-pattern --test-pattern --save-catalog-name --fetch-timeout --fetch-retries""",
    "yarn": """
        --cwd --modules-folder --cache-folder --preferred-cache-folder --global-folder --link-folder --network-timeout
        --network-concurrency --mutex --mode --emoji --use-yarnrc --scripts-prepend-node-path""",
    "bun": """
        --cwd --backend --cache-dir --linker --filter -F --network-concurrency --concurrent-scripts --config -c
        --catalog --env-file --minimum-release-age --minimum-release-age-excludes"""}.items()}
NPM_INSTALL = set("install i add a in ins inst insta instal isnt isnta isntal isntall install-test it".split())
RUNNERS = {"npx": "npm", "pnpx": "pnpm", "bunx": "bun"}  # each is another name for: npm exec, pnpm dlx, bun x

# Programs and shell words that start the rest of the line, with their own options that take a value.
WRAPPERS = {name: set(opts.split()) for name, opts in {
    "sudo": "-u --user -g --group -h --host -p --prompt -C -D --chdir -R --chroot -T -U -r -t", "doas": "-u -C",
    "env": "-u --unset -C --chdir", "time": "-f -o", "nice": "-n", "ionice": "-c -n", "stdbuf": "-i -o -e",
    "timeout": "-s --signal -k --kill-after", "xargs": "-a -d -E -I -L -n -P -s", "exec": "-a", "nohup": "",
    "command": "", "builtin": "", "if": "", "then": "", "elif": "", "else": "", "while": "", "until": "", "do": "",
    "!": "", "{": ""}.items()}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ash", "fish", "su"}
LOCAL = re.compile(r"^(\.|/|~|[a-z+]+://|git\+|git@|(file|link|workspace|github|gitlab|bitbucket|gist|jsr):)"
                   r"|\.(whl|tar\.gz|tgz|zip)$", re.I)
REDIRECT = re.compile(r"&>>?|<<<|<<-?|<>|>>|>\||[<>]&|[<>]")
HEREDOC_MARK = re.compile(r"[ \t]*['\"\\]?([\w.-]+)")
PLAIN = re.compile(r"[^\s'\"\\`$#<>&;|()]+")  # characters that mean nothing to the shell


def shell_commands(text):
    """Return (commands, lines): the simple commands of a shell text, each a list of words, also those inside
    $(...), `...` and (...), and the lines of its here-documents, which may be a script."""
    text = re.sub(r"\\\r?\n", "", text) + "\n"
    commands, lines, heredocs, outer, i = [], [], [], [], 0
    argv, word, quote, target = [], None, "", False  # target: the next word is a file, after > or <

    def end_word():
        nonlocal word, target
        if word is not None:
            if not target:
                argv.append("".join(word))
            word, target = None, False

    def end_command():
        nonlocal argv, target
        end_word()
        if argv:
            commands.append(argv)
        argv, target = [], False

    def add(piece):
        nonlocal word
        word = [] if word is None else word
        word.append(piece)

    while i < len(text):
        plain = PLAIN.match(text, i)
        if plain and not quote:
            add(plain.group())
            i = plain.end()
            continue
        c, two, i = text[i], text[i:i + 2], i + 1
        if quote == "'":
            end = text.find("'", i - 1)
            add(text[i - 1:end])
            quote, i = ("", end + 1) if end >= 0 else (quote, len(text))
        elif c == "\\" and i < len(text):
            add(("\\" if quote and text[i] not in '"\\$`' else "") + text[i])
            i += 1
        elif c == '"':
            add("")
            quote = "" if quote else '"'
        elif c == "`" and outer and outer[-1][0] == "`" or c == ")" and not quote and outer and outer[-1][0] == "(":
            end_command()
            _, argv, word, quote, target = outer.pop()
        elif c == "`" or two == "$(" or (two in ("<(", ">(") or c == "(") and not quote:
            if two in ("$(", "<(", ">("):
                i += 1
            if c == "(":
                end_command()
            else:
                add("$()")
            outer.append(("`" if c == "`" else "(", argv, word, quote, target))
            argv, word, quote, target = [], None, "", False
        elif quote:
            add(c)
        elif c == "'":
            add("")
            quote = "'"
        elif c == "#" and word is None:
            i = text.index("\n", i - 1)
        elif c in "<>" or two == "&>":
            if word and "".join(word).isdigit():
                word = None  # the 2 of 2>
            end_word()
            op = REDIRECT.match(text, i - 1).group()
            i, target = i - 1 + len(op), True
            mark = HEREDOC_MARK.match(text, i) if op in ("<<", "<<-") else None
            heredocs += [mark[1]] if mark else []
        elif c == "\n":
            end_command()
            for mark in heredocs:
                while i < len(text):
                    start, i = i, text.index("\n", i) + 1
                    if text[start:i].strip() == mark:
                        break
                    lines.append(re.sub("`[^`]*`", "``", text[start:i - 1]))  # in prose, `...` is only a quote
            heredocs = []
        elif c in ";|&)":
            end_command()
        elif c.isspace():
            end_word()
        else:
            add(c)
    unclosed = quote or any(frame[3] for frame in outer)
    end_command()
    while outer:
        _, argv, word, quote, target = outer.pop()
        end_command()
    if unclosed and text.count("\n") > 1:
        return [], text.splitlines()  # a quote never closed: read each line on its own
    return commands, lines


def after_options(args, value_opts):
    """Drop the options at the start of args."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in value_opts else 1
    return args[i:]


def positionals(args, value_opts):
    out, value = [], False
    for arg in args:
        if not value and not arg.startswith("-"):
            out.append(arg)
        value = not value and arg in value_opts
    return out


def option_values(args, *names):
    """The values of an option, written as --with a or --with=a,b."""
    found = []
    for i, arg in enumerate(args):
        name, equals, value = arg.partition("=")
        if name in names:
            found += value.split(",") if equals else ",".join(args[i + 1:i + 2]).split(",")
    return found


def pip_name(spec):
    return re.split(r"[\[<>=!~;@ ]", spec, maxsplit=1)[0]


def npm_name(spec):
    spec = spec.split("@npm:", 1)[-1]  # an alias: what is installed is the name after npm:
    at = spec.find("@", 1)  # a leading @ is the scope, a later one starts the version
    return spec[:at] if at > 0 else spec


def create_name(tool, spec):
    """npm create vite runs create-vite, npm create @scope/app runs @scope/create-app."""
    scope, slash, name = spec.rpartition("/")
    if spec.startswith("@") and not slash:
        return npm_name(spec) + "/create"
    given = tool in ("pnpm", "bun") and name.startswith("create-")  # npm and yarn add the prefix every time
    return scope + slash + (name if given else "create-" + name)


def program(word):
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", re.split(r"[/\\]", word)[-1], flags=re.I)


def unwrap(argv):
    """Drop what stands before the real command: variables, sudo -H, env, timeout 60, then, do."""
    while argv:
        if re.match(r"^\w+\+?=", argv[0]):
            argv = argv[1:]
        elif program(argv[0]) in WRAPPERS:
            name = program(argv[0])
            argv = after_options(argv[1:], WRAPPERS[name])[1 if name == "timeout" else 0:]
        else:
            break
    return argv


def python_module(args):
    """python3 -I -m pip install x: ("pip", ["install", "x"])."""
    while args and args[0].startswith("-") and args[0] != "-c":
        module = re.fullmatch(r"-[bBdEiIOPqsSuvx]*m(.*)", args[0])
        if module:
            args = [module[1]] * bool(module[1]) + args[1:]
            return args[0] if args else "", args[1:]
        args = args[2 if args[0] in ("-W", "-X") else 1:]
    return "", []


def installs(tool, args):
    """Return (registry, specs, rest): what one command installs, and the command it then starts, if any."""
    if re.fullmatch(r"python[\d.]*[dtw]?|pypy[\d.]*|py", tool):
        tool, args = python_module(args)
    if re.fullmatch(r"pip[\d.]*", tool):
        tool = "pip"
    if tool in ("pip", "pipx", "uv", "uvx"):
        opts = PIP_VALUE_OPTS
        args = after_options(args, opts) if tool != "uvx" else ["run"] + args
        if tool == "uv" and args[:1] in (["pip"], ["tool"]):
            tool, args = "pip" if args[0] == "pip" else "uvx", after_options(args[1:], opts)
        sub, args = "".join(args[:1]), args[1:]
        opts = opts if tool == "pip" else opts - {"--no-binary"}  # here it takes no value
        if tool == "pip":
            return "pypi", positionals(args, opts) if sub in ("install", "download", "wheel") else [], []
        if sub in ("add", "install"):
            extra = option_values(args, "--with", "--with-executables-from", "--preinstall", *["-w"] * (tool != "pipx"))
            return "pypi", positionals(args, opts) + extra, []
        if tool == "pipx" and sub == "inject":
            return "pypi", positionals(args, opts)[1:], []
        if sub == "run":
            rest = after_options(args, opts)
            before = args[:len(args) - len(rest)]
            extra = option_values(before, "--with", "-w")
            if tool == "uv":  # uv run starts a command of the project
                return "pypi", extra, rest
            return "pypi", (option_values(before, "--from", "--spec") or rest[:1]) + extra, []
    if tool in RUNNERS:
        tool, args = RUNNERS[tool], ["dlx"] + args
    if tool in NPM_VALUE_OPTS:
        opts, run_opts = NPM_VALUE_OPTS[tool], NPM_VALUE_OPTS[tool] | {"-p", "--package", "-c", "--call"}
        first = after_options(args, opts | {"--package"})
        before, sub, args = args[:len(args) - len(first)], "".join(first[:1]), first[1:]
        while tool == "yarn" and sub in ("global", "workspace"):
            args = args[sub == "workspace":]
            sub, args = "".join(args[:1]), args[1:]
        if sub in NPM_INSTALL:
            return "npm", positionals(args, opts), []
        if sub == "dlx" or (tool, sub) in (("npm", "exec"), ("npm", "x"), ("bun", "x")):
            rest = after_options(args, run_opts)
            before += args[:len(args) - len(rest)]
            # with -p the first word is a command inside those packages, not a package name
            return "npm", option_values(before, "-p", "--package") or rest[:1], []
        if sub == "create" or (tool == "npm" and sub in ("init", "innit")):
            return "npm", [create_name(tool, s) for s in after_options(args, opts)[:1] if not LOCAL.search(s)], []
    return None, [], []


def names_in_command(command):
    """Return [(registry, name)] for every registry install in a shell command."""
    found, texts = [], collections.deque([command])
    while texts:
        commands, lines = shell_commands(texts.popleft())
        texts += lines
        commands = collections.deque(commands)
        while commands:
            argv = unwrap(commands.popleft())
            if not argv:
                continue
            tool, args = program(argv[0]), argv[1:]
            if tool == "eval":
                texts.append(re.sub(r"^(eval )+", "", " ".join(args)))
            elif tool in SHELLS:  # bash -lc "pip install x"
                texts += [code for flag, code in zip(args, args[1:]) if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", flag)][:1]
            registry, specs, rest = installs(tool, args)
            if rest:
                commands.appendleft(rest)
            for spec in specs:
                if LOCAL.search(spec) or spec.startswith("-"):
                    continue  # a path, URL, archive or option is not a registry name
                name = pip_name(spec) if registry == "pypi" else npm_name(spec)
                if "/" in name and not name.startswith("@"):
                    continue  # a folder, or a GitHub user/repository
                if name and (registry, name) not in found:
                    found.append((registry, name))
    return found


def run(pairs):
    results = []
    for registry, name in pairs:
        try:
            level, why = ("error", ["the name comes from a variable or another command, so it cannot be looked up"]
                          ) if "$" in name else CHECKS[registry](name)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            level, why = "error", [f"lookup failed: {e}"]
        results.append({"registry": registry, "name": name, "level": level, "why": why})
    return results


def worst(results):
    return max((r["level"] for r in results), key=ORDER.get, default="ok")


def render(r):
    return f"{r['level'].upper():5} {r['registry']} {r['name']}" + (": " + "; ".join(r["why"]) if r["why"] else "")


def hook():
    event = json.load(sys.stdin)
    command = (event.get("tool_input") or {}).get("command") or ""
    results = [r for r in run(names_in_command(command)) if r["level"] != "ok"]
    if not results:
        return 0  # no decision: the normal permission flow applies
    # any blocked name denies, even when another lookup failed
    decision = "deny" if any(r["level"] == "block" for r in results) else "ask"
    reason = "pkgcheck: " + " | ".join(render(r) for r in results)
    if decision == "deny":
        reason += " | Do not retry and do not register the name: read the tool's own README for its install method."
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision,
        "permissionDecisionReason": reason}}))
    return 0


COMMANDS = {  # for the self-test: a shell command, and the names it installs
    # plain
    "pip install requests": "pypi:requests",
    "sudo python3 -m pip install -U 'requests[socks]>=2.0' -r req.txt ./local.whl": "pypi:requests",
    "cd x && uv pip install flask==3.0 numpy; uvx ruff check .": "pypi:flask pypi:numpy pypi:ruff",
    "pip install --index-url https://example.org/simple requests": "pypi:requests",
    "npm i -D @types/node@22.1.0 left-pad && npx -y create-vite@latest app":
        "npm:@types/node npm:left-pad npm:create-vite",
    "npx -p typescript@5 tsc --version": "npm:typescript",
    # options before the subcommand, and other names of it
    "pip -q install requests": "pypi:requests",
    "pip3.12 --proxy http://127.0.0.1:3128 install requests": "pypi:requests",
    "python3 -I -m pip install requests": "pypi:requests",
    "python3 -W ignore -mpip install requests": "pypi:requests",
    "py -3.12 -m pip.exe install x || pip.exe install requests": "pypi:requests",
    "pip download requests -d out": "pypi:requests",
    "npm --silent install left-pad": "npm:left-pad",
    "npm --prefix web install left-pad": "npm:left-pad",
    "npm in left-pad; npm isntall chalk": "npm:left-pad npm:chalk",
    "pnpm -C web add -w left-pad": "npm:left-pad",
    "yarn --cwd web add left-pad; yarn global add chalk; yarn workspace web add react":
        "npm:left-pad npm:chalk npm:react",
    "uv --quiet add --group lint --no-binary ruff; uv pip install --no-binary x flask": "pypi:ruff pypi:flask",
    # a package under another name
    "npm create vite@latest app -- --template react": "npm:create-vite",
    "npm init @eslint/config; npm init @scope@1; yarn create react-app x":
        "npm:@eslint/create-config npm:@scope/create npm:create-react-app",
    "npm exec --package=typescript -- tsc; npm x cowsay hi": "npm:typescript npm:cowsay",
    "npm install lodash4@npm:lodash@4": "npm:lodash",
    "pnpm --package=typescript dlx tsc; bun x cowsay; pnpx chalk": "npm:typescript npm:cowsay npm:chalk",
    "uvx --from 'httpie>=3' http example.org": "pypi:httpie",
    "uv tool run ruff; uv tool install --with a11y,flask black": "pypi:ruff pypi:black pypi:a11y pypi:flask",
    "uv run --with requests python3 -m pip install flask": "pypi:requests pypi:flask",
    "pipx run --spec black blackd; pipx inject black flask": "pypi:black pypi:flask",
    # inside something else
    "sudo -H pip install requests": "pypi:requests",
    "sudo -u www -- env -u HOME A=1 pip install requests": "pypi:requests",
    "timeout -k 5 60 nice -n 5 nohup pip install requests": "pypi:requests",
    "bash -lc 'pip install requests'; eval \"npm i left-pad\"": "pypi:requests npm:left-pad",
    "(pip install requests) & { npm i left-pad; }": "pypi:requests npm:left-pad",
    "if true; then pip install requests; fi": "pypi:requests",
    "for i in 1 2; do pip install requests; done": "pypi:requests",
    "echo \"$(pip install requests)\" `npm i left-pad`": "pypi:requests npm:left-pad",
    "pip install \\\n  requests \\\n  flask # don't\nnpm i left-pad": "pypi:requests pypi:flask npm:left-pad",
    "bash <<'EOF'\necho it's\npip install requests\nEOF\nnpm i left-pad": "npm:left-pad pypi:requests",
    "git commit -F - <<'EOF'\nThe line `pip install x` was wrong\nEOF": "",
    "echo flask | xargs -n 1 pip install requests": "pypi:requests",
    # redirections are not names
    "pip install requests 2>&1 | tee log.txt": "pypi:requests",
    "pip install requests > log.txt 2> err.txt; pip install flask &> log.txt": "pypi:requests pypi:flask",
    # nothing to look up
    "npm install; pip install -e .; npm ci; npm init -y; npm create": "",
    "pip install git+https://github.com/psf/requests.git": "",
    "npm i psf/requests github:psf/requests ./a file:../b; pip install src/app": "",
    "npx tsc -p tsconfig.json": "npm:tsc",
    "echo pip install requests; git commit -m 'x; pip install requests; y'": "",
    "pip list; npm run install; uv sync; python3 -c 'import pip' install x; command -v pip": "",
}


def selftest():
    now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
    old = {"filename": "a-2.0.tar.gz", "size": 90_000, "upload-time": "2019-01-01T00:00:00.000000Z"}
    tiny = {"filename": "a-0.0.1-py3-none-any.whl", "size": 1318, "upload-time": "2026-11-20T11:00:15.123456Z"}
    assert judge_pypi(404, None)[0] == "block"
    assert judge_pypi(200, {"project-status": {"status": "quarantined"}, "files": []})[0] == "block"
    assert judge_pypi(200, {"files": [], "versions": []})[0] == "warn"
    assert judge_pypi(200, {"files": [old], "versions": ["1.0", "2.0"]}, "HTTP for humans", now) == ("ok", [])
    level, why = judge_pypi(200, {"files": [tiny], "versions": ["0.0.1"]},
                            "Reserved name placeholder. No functionality.", now)
    assert level == "warn" and len(why) == 4, why
    assert judge_pypi(503, None)[0] == "error"
    assert judge_npm(404, None)[0] == "block"
    assert judge_npm(200, {"version": "0.0.1-security", "description": "security holding package"})[0] == "warn"
    assert judge_npm(200, {"version": "0.0.1", "description": "A tiny real tool"}) == ("ok", [])
    assert judge_npm(200, {"version": "19.2.0", "description": "React is a JavaScript library"}) == ("ok", [])
    # Examples use long-established packages on purpose: anyone can register a made-up name found in a public file.
    for command, expected in COMMANDS.items():
        got = " ".join(f"{registry}:{name}" for registry, name in names_in_command(command))
        assert got == expected, f"{command!r}: found {got!r}, expected {expected!r}"
    assert run([("pypi", "$PKG")])[0]["level"] == "error"
    assert normalize_pypi("Foo_.Bar") == "foo-bar"
    print(f"selftest: all checks passed, {len(COMMANDS)} commands read")
    return 0


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    if argv[:1] == ["--hook"]:
        return hook()
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if argv[:1] == ["--command"] and len(argv) == 2:
        pairs = names_in_command(argv[1])
    elif argv and len(argv) % 2 == 0 and all(r in CHECKS for r in argv[::2]):
        pairs = list(zip(argv[::2], argv[1::2]))
    else:
        print(__doc__, file=sys.stderr)
        return 64
    results = run(pairs)
    print(json.dumps(results, indent=2) if as_json else "\n".join(render(r) for r in results) or "no registry install found")
    return ORDER[worst(results)]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
