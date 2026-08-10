# CircleAI Cursor Plugin

Installable Cursor Plugin for the CircleAI RepoPlan MCP control plane: MCP server config, agent rules, skill, and hooks synced from the monorepo `.cursor/` pack.

## What this plugin does

| Component | Purpose |
|-----------|---------|
| **MCP** (`mcp.json`) | Spawns `circleai-mcp` against your open workspace |
| **Rules** | HITL and SOR constraints for coding agents |
| **Skill** | `/circleai` workflow: orient, apply `file_bundle`, human-only gates |
| **Hooks** | Deny human-only MCP tools; remind agents to apply bundles |

## cwd vs CircleAI install

Two paths matter:

| Setting | Meaning |
|---------|---------|
| **`cwd` / `${workspaceFolder}`** | The git repo **under control** — where `.circleai/` and product files live. Usually your app repo or this dogfood checkout. |
| **`CIRCLEAI_INSTALL`** | Where the CircleAI package runs from — the checkout used for `uv run circleai-mcp`. Set in **Plugins → Configure**. |

When you open **my-app** and CircleAI is installed elsewhere: MCP runs with `cwd=my-app` and `--directory=${CIRCLEAI_INSTALL}` for the server binary.

## Configure

1. Install the plugin (Customize, team marketplace, or local symlink below).
2. Open **Plugins → Configure** and set **`CIRCLEAI_INSTALL`** to your CircleAI checkout (absolute path).
3. Reload MCP / restart Cursor.
4. Open the **controlled workspace** (not necessarily the CircleAI source tree unless you are dogfooding here).

## Plugin vs `circleai cursor install` (I02)

| Path | Best for |
|------|----------|
| **This plugin** | Cursor host onboarding: MCP + rules + skill + hooks in Customize |
| **`circleai cursor install`** (future) | Git-tracked pack in controlled product repos for teammates and Cloud Agents |

Cloud Agents run project git hooks and rules from the repo; they do **not** run desktop `beforeMCPExecution` hooks. Materialize the pack into app repos when you need Cloud parity.

## Local development (this monorepo)

```bash
# Refresh plugin pack from .cursor/
uv run python scripts/sync_cursor_plugin.py

# Symlink for local plugin load
mkdir -p ~/.cursor/plugins/local
ln -sfn "$(pwd)/plugins/circleai" ~/.cursor/plugins/local/circleai
```

Then set `CIRCLEAI_INSTALL` to this repo root, reload Cursor, and open the workspace you want to control.

## Acceptance checklist

- Plugin loads in Customize; MCP tools appear.
- MCP `cwd` is the open workspace, not CircleAI source (unless that workspace is CircleAI).
- Rules, skill, and hooks are active after install.

## Refresh after pack changes

Dogfood authoring lives in `.cursor/` at the repo root. After editing rules, skills, or hooks:

```bash
uv run python scripts/sync_cursor_plugin.py
```

Commit the updated `plugins/circleai/` tree so marketplace imports stay current.
