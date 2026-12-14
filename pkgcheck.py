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
import datetime as dt
import json
import re
import shlex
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
UA = {"User-Agent": "pkgcheck/0.1"}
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
PIP_VALUE_OPTS = {
    "-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url",
    "--extra-index-url", "-f", "--find-links", "-t", "--target", "--prefix", "--root",
    "--platform", "--python-version", "--implementation", "--abi", "--cache-dir", "--src",
    "--upgrade-strategy", "--only-binary", "--no-binary", "--config-settings", "--report",
    "--trusted-host", "--proxy", "--cert", "--client-cert", "--log", "--python", "-p", "--with",
}
NPM_VALUE_OPTS = {"--prefix", "--registry", "--tag", "--cache", "-w", "--workspace", "-C", "--dir"}
LOCAL = re.compile(r"^(\.|/|~|[a-z+]+://|git\+|git@|file:|github:)|\.(whl|tar\.gz|tgz|zip)$", re.I)


def positionals(args, value_opts):
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in value_opts:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def pip_name(spec):
    return re.split(r"[\[<>=!~;@ ]", spec, maxsplit=1)[0]


def npm_name(spec):
    at = spec.find("@", 1)  # a leading @ is the scope, a later one starts the version
    return spec[:at] if at > 0 else spec


def names_in_command(command):
    """Return [(registry, name)] for every registry install in a shell command."""
    found = []
    for part in re.split(r"&&|\|\||[;|\n]", command):
        try:
            argv = shlex.split(part, comments=True)
        except ValueError:
            continue
        while argv and (argv[0] in ("sudo", "doas", "env", "time") or re.match(r"^\w+=", argv[0])):
            argv = argv[1:]
        if not argv:
            continue
        tool, rest = argv[0].rsplit("/", 1)[-1], argv[1:]
        if re.fullmatch(r"python[\d.]*|py", tool) and rest[:2] == ["-m", "pip"]:
            tool, rest = "pip", rest[2:]
        if tool == "uv" and rest[:1] == ["pip"]:
            tool, rest = "pip", rest[1:]
        if tool == "uv" and rest[:1] == ["tool"]:
            tool, rest = "pipx", rest[1:]
        specs, registry = [], None
        if re.fullmatch(r"pip[\d.]*", tool) and rest[:1] == ["install"]:
            registry, specs = "pypi", positionals(rest[1:], PIP_VALUE_OPTS)
        elif tool in ("uv", "pipx") and rest[:1] and rest[0] in ("add", "install"):
            registry, specs = "pypi", positionals(rest[1:], PIP_VALUE_OPTS)
        elif tool == "uvx" or (tool == "pipx" and rest[:1] == ["run"]):
            registry = "pypi"
            specs = positionals(rest if tool == "uvx" else rest[1:], PIP_VALUE_OPTS)[:1]
        elif tool in ("npm", "pnpm", "yarn", "bun") and rest[:1] and rest[0] in ("install", "i", "add"):
            registry, specs = "npm", positionals(rest[1:], NPM_VALUE_OPTS)
        elif tool in ("npx", "bunx") or (tool in ("pnpm", "yarn") and rest[:1] == ["dlx"]):
            registry = "npm"
            args = rest if tool in ("npx", "bunx") else rest[1:]
            packages = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-p", "--package")]
            # with -p the first word is a command inside those packages, not a package name
            specs = packages or positionals(args, NPM_VALUE_OPTS)[:1]
        for spec in specs:
            if LOCAL.search(spec):
                continue  # a path, URL or archive is not a registry name
            name = pip_name(spec) if registry == "pypi" else npm_name(spec)
            if name and (registry, name) not in found:
                found.append((registry, name))
    return found


def run(pairs):
    results = []
    for registry, name in pairs:
        try:
            level, why = CHECKS[registry](name)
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
    cmd = names_in_command
    # Examples use long-established packages on purpose: anyone can register a made-up name found in a public file.
    assert cmd("pip install requests") == [("pypi", "requests")]
    assert cmd("sudo python3 -m pip install -U 'requests[socks]>=2.0' -r req.txt ./local.whl") == [("pypi", "requests")]
    assert cmd("cd x && uv pip install flask==3.0 numpy; uvx ruff check .") == [
        ("pypi", "flask"), ("pypi", "numpy"), ("pypi", "ruff")]
    assert cmd("pip install --index-url https://example.org/simple requests") == [("pypi", "requests")]
    assert cmd("npm i -D @types/node@22.1.0 left-pad && npx -y create-vite@latest app") == [
        ("npm", "@types/node"), ("npm", "left-pad"), ("npm", "create-vite")]
    assert cmd("npx -p typescript@5 tsc --version") == [("npm", "typescript")]
    assert cmd("npm install") == [] and cmd("pip install -e .") == [] and cmd("echo pip install requests") == []
    assert cmd("pip install git+https://github.com/psf/requests.git") == []
    assert normalize_pypi("Foo_.Bar") == "foo-bar"
    print("selftest: all checks passed")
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
