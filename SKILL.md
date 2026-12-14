---
name: pkg-name-check
description: Use before running or writing any pip, pipx, uv, npm, npx, pnpm or yarn install line. Checks that the name exists on the registry and is not quarantined or a placeholder.
---

# pkg-name-check

An install line is only as good as the name in it. AI-written docs and skills often carry
`pip install <tool>` for a tool that was never published under that name. Anyone can register
the name, and whoever copies the line then runs their code.

## When

- Before running a command that installs from PyPI or npm: `pip install`, `python -m pip install`,
  `pipx install`, `pipx run`, `uv pip install`, `uv add`, `uvx`, `npm install`, `npm i`, `npx`,
  `pnpm add`, `pnpm dlx`, `yarn add`, `yarn dlx`, `bunx`.
- Before writing such a line into a README, runbook, skill or script.
- When reviewing someone else's skill or doc that tells the reader to install something.

## How

1. If `pkgcheck.py` sits next to this file, run it. It reads registry metadata and installs nothing.

   ```sh
   python3 pkgcheck.py --command "<the full shell command>"
   python3 pkgcheck.py pypi <name> npm <name>
   ```

   Exit code: 0 ok, 1 warn, 2 block, 3 the registry could not be asked.

2. Without the script, ask the registry directly and read the answer yourself.

   ```sh
   curl -s -H 'Accept: application/vnd.pypi.simple.v1+json' https://pypi.org/simple/<name>/
   curl -s https://registry.npmjs.org/<name>/latest
   ```

   PyPI: HTTP 404 means the name does not exist. In the JSON read `project-status.status`,
   `versions`, and the `size` and `upload-time` of each entry in `files`.
   npm: HTTP 404 means the name does not exist. In the JSON read `version` and `description`.

## Verdicts

| Result | Signs | What to do |
| --- | --- | --- |
| BLOCK, missing | The registry answers 404 | Do not install. The line is wrong. Find the tool's own repository and use the install method its README gives. |
| BLOCK, quarantined | `project-status.status` is `quarantined` | Do not install. Do not look for a mirror or an archived copy. Then as above. |
| WARN | No files; a single 0.0.x release; all files together under 10 kB; first upload under 90 days ago; summary or description says placeholder, reserved or defensive; npm version ending in `-security` | Stop and show the person the reasons. Go on only after they confirm that the project is the one they mean and its repository link matches. |
| OK | None of the signs | Go on. |

OK means the name belongs to an established project. It is not a malware scan and says nothing
about the code.

## Rules

- Never install a package to see what it is. Metadata only.
- Never register a free name, never suggest it, and never publish a list of free names.
- A failed lookup is not a pass: say that the registry could not be asked.
- When the wrong line lives in someone else's repository, tell the person so they can report it there.

## Enforcing it

A skill advises, it does not stop a command. To stop the command itself, register the script as a
Claude Code PreToolUse hook (see `hooks.example.json`): it denies a BLOCK result and asks the
person on a WARN.
