# Changelog

## 0.2.0 - 2026-12-29

The hook missed most common ways of writing an install, for example `sudo -H pip install`,
`pip -q install` and `npm create`. It saw nothing to check and let the command run.

- `pkgcheck.py`: a new command reader. It splits the line as a shell does, skips the options of each
  package manager, and looks behind `sudo`, `env`, `timeout`, `bash -c`, `$(...)` and similar.
- New commands read: `npm create`, `npm init <name>`, `npm exec`, `pip download`, `pip wheel`,
  `pipx inject`, `uv run --with`, `yarn global add`, `yarn workspace <w> add`, `pnpx`, `bun x` and the
  `create` commands.
- An npm alias (`a@npm:b`) is checked under the name that is really installed.
- No longer read as names: the file after `>`, the `2` of `2>&1`, the file of `npx tsc -p <file>`,
  GitHub `user/repo` and folders, commands inside quoted text.
- A name held in a variable makes the hook ask the person. Before, it was denied as a missing name.
- `--selftest`: 47 command lines, from 10.

## 0.1.0 - 2026-12-14

First public version.

- `pkgcheck.py`: looks names up on PyPI and npm, reads the names out of an install command,
  works as a Claude Code PreToolUse hook, and carries an offline self-test.
- `SKILL.md`: the agent skill, usable with or without the script.
- `hooks.example.json`: the hook registration.
