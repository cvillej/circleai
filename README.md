# circleai

Shape Up project management: Postgres schema `shapeup`, Alembic migrations, and CLI (`repomagic-shapeup`).

Extracted from [repomagic](https://github.com/cvillej/repomagic). See [docs/SHAPEUP_SDLC.md](docs/SHAPEUP_SDLC.md) for the SDLC overview and [docs/SHAPEUP.md](docs/SHAPEUP.md) for CLI usage.

## Quick start

```bash
cp .env.example .env
docker compose --env-file .env -f docker/compose.yml up -d
uv sync --extra dev
uv run alembic upgrade head
uv run repomagic-shapeup seed
uv run repomagic-shapeup next
```

## Import data from repomagic

After migrating an empty database, restore shapeup data exported from repomagic:

```bash
psql "$DATABASE_URL" -f dumps/shapeup_data_YYYYMMDD_HHMMSS.sql
```

Export from repomagic (non-destructive):

```bash
./scripts/dump_shapeup_data.sh
```
