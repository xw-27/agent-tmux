# AGENTS.md

agent-tmux is a source patch for tmux 3.8a. It adds two commands, `overview` (a dashboard for people) and `wait-pane` (blocking waits for scripts and agents). Everything else is stock tmux.

## Layout

- `patches/tmux-3.8a-overview.patch`: the patch, applied to the tmux 3.8a tag
- `packaging/aur/`: Arch Linux PKGBUILD (`tmux-overview`); keeps its own copy of the patch with a pinned sha256
- `scripts/build-tmux.sh`: fetch tmux 3.8a, apply the patch, build into `.build/tmux-3.8a/tmux`
- `tests/run_integration.sh`: end-to-end tests against a patched binary (needs Python `pyte`); every test uses its own tmux socket
- `skills/agent-tmux/SKILL.md`: agent skill for driving CLI programs through tmux with `wait-pane`
- `docs/overview-design.md`: overview keys, options and design

## The skill

`skills/agent-tmux/` follows the Agent Skills layout (a folder with `SKILL.md` and YAML `name`/`description`). Install it with whatever the user prefers, for example:

```bash
npx skills add xw-27/agent-tmux            # skills CLI; update later with: npx skills update
cp -r skills/agent-tmux <your-skills-dir>/ # plain copy
```

Ask the user where skills should go if it is not obvious. The skill needs the patched tmux installed; check with `tmux wait-pane -h`.

## Changing the patch

Edit the sources in `.build/tmux-3.8a`, then regenerate the patch from that tree against tag `3.8a`, copy it to both locations, update `sha256sums` in `packaging/aur/PKGBUILD`, and regenerate `.SRCINFO` with `makepkg --printsrcinfo`. Run `tests/run_integration.sh` before committing.
