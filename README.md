# pkg-name-check

Check a package name on PyPI or npm before anything installs it.

One Python file, standard library only. It reads public registry metadata and never installs,
imports or runs the package it checks. It works as a command, as an agent skill (`SKILL.md`) and
as a Claude Code hook that stops the install command itself.

## Why

Docs and AI agent skills often carry `pip install <tool>` for a tool that was never published
under that name. Whoever registers the name first receives every install that copies the line.
The case that started this is told in
[Vibe coding is fun and games until you don't know what you're doing at all](https://sgalliani.com/publications/vibe-coding-fun-and-games).

Counts made on 2026-12-14 from public data:

- PyPI has quarantined 5,274 projects since August 2024, 4,361 of them in 2026
  (PyPI's public change log).
- 104 empty placeholder projects, registered by one account under names found in such install
  lines, were downloaded 93,778 times (pypistats.org, mirrors excluded, 180 days to 2026-12-14).
- Of 622 npm package names found in install lines of ten public collections of agent skills,
  44 did not exist on npm.

pip already refuses a quarantined project, because PyPI serves no files for it. What pip does not
say is that the line is wrong, that the name is free for anyone to take, or that the project about
to be installed is a week-old placeholder. This tool says it before the install runs.

## Get it

On 2026-12-14 this tool is not published on PyPI or npm. A package called `pkg-name-check` on a
registry does not come from this project, and the `pkgcheck` project on PyPI is a different,
unrelated tool. Take the file from this repository and read it first: it is under 300 lines.

```sh
git clone https://github.com/sga95/pkg-name-check
python3 pkg-name-check/pkgcheck.py --selftest
```

It needs Python 3 and nothing else. The self-test passes on Python 3.11, 3.12 and 3.13.

## Use

```sh
python3 pkgcheck.py pypi requests npm left-pad              # check names
python3 pkgcheck.py --command "pip install requests flask"  # check every name in a shell command
python3 pkgcheck.py --json pypi requests                    # machine-readable
python3 pkgcheck.py --selftest                              # offline checks of the rules
```

```text
$ python3 pkgcheck.py pypi requests npm left-pad pypi graphql-cop
OK    pypi requests
OK    npm left-pad
BLOCK pypi graphql-cop: quarantined on PyPI
```

Exit code: 0 ok, 1 warn, 2 block, 3 the registry could not be asked. The script reads
`https://pypi.org/simple/<name>/` (JSON form), `https://pypi.org/pypi/<name>/json` and
`https://registry.npmjs.org/<name>/latest`, and nothing else.

Commands it understands: `pip install`, `python -m pip install`, `pipx install`, `pipx run`,
`uv pip install`, `uv add`, `uv tool install`, `uvx`, `npm install`, `npm i`, `npx`, `pnpm add`,
`pnpm dlx`, `yarn add`, `yarn dlx`, `bun add`, `bunx`.

## As an agent skill

`SKILL.md` tells an AI coding agent when to check and what to do with each verdict. It also works
without the script, with two curl commands. For Claude Code, put the repository in the skills
folder of a project:

```sh
git clone https://github.com/sga95/pkg-name-check .claude/skills/pkg-name-check
```

## As a hook

A skill advises, it does not stop a command. To stop the install itself in Claude Code, merge
`hooks.example.json` into `.claude/settings.json`. The hook reads each shell command before it
runs and checks every package name in it. It denies the command on a BLOCK and asks the person on
a WARN or when the registry could not be asked. A command that installs nothing passes without
any lookup.

## Verdicts

| Level | PyPI | npm |
| --- | --- | --- |
| BLOCK | name not found (404); project quarantined | name not found (404) |
| WARN | no installable files; single 0.0.0 or 0.0.1 release; all files under 10 kB; first upload under 90 days ago; status archived or deprecated; summary reads as a placeholder | version ending in `-security`; description reads as a placeholder |
| OK | none of the above | none of the above |

OK means the name belongs to an established project. It is not a malware scan and says nothing
about the code.

## Tests, 2026-12-14

Live lookups only, nothing installed.

| Set | Names | Result |
| --- | --- | --- |
| Placeholder names quarantined together on 2026-09-16 | 104 | 104 BLOCK, quarantined |
| Placeholder names quarantined together on 2026-03-31 | 101 | 101 BLOCK, quarantined |
| Well-known PyPI packages | 30 | 30 OK |
| Hand cases | 9 | missing name BLOCK on both registries; registered name without files WARN; npm placeholder `0.0.1-security` WARN; requests, react and @types/node OK |
| Hook mode | 4 commands | deny with a quarantined name, ask with an npm placeholder, no decision for a clean install and for a command that installs nothing |
| `--selftest` | 19 assertions | passed |

## Limits

- PyPI and npm only. crates.io, RubyGems and Go modules are not checked.
- npm package age is not read (it needs the full package document, megabytes for large packages).
- A custom index (`--index-url`) is ignored: the name is looked up on pypi.org.
- Requirements files (`-r`) and lockfiles are not opened.
- Command parsing is simple. An install hidden in a variable, `xargs`, `eval` or a script is not
  seen: the hook is a seat belt, not a sandbox.
- A young but genuine package gets a WARN. That is intended: a person confirms.
- The hook adds one or two registry requests per package name, only on install commands.

## Other tools

Tools with a similar goal exist, for example Aikido Safe Chain. They are installed through the
registries they protect and were not tested here. This one is a single file that can be read in a
few minutes and copied by hand.

## Files

- `pkgcheck.py`: the checker, the hook mode and the self-test.
- `SKILL.md`: the skill text.
- `hooks.example.json`: the PreToolUse registration.
- `CHANGELOG.md`: what changed and when.

## License

See `LICENSE`.
