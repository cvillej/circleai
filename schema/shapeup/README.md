# Shape Up schema

Postgres schema `shapeup` holds project planning state (horizons, cycles, pitches, pitch dependencies, bets, scopes, hill updates, decisions).

- Migrations: [`alembic/versions/`](../../alembic/versions/)
- Application models: [`src/repomagic/shapeup/models.py`](../../src/repomagic/shapeup/models.py)
- Planning module: [`src/repomagic/shapeup/`](../../src/repomagic/shapeup/)

`pitch_dependency` records that a pitch must wait until another pitch is `DONE` before `next` recommends betting/activating it (e.g. P3 ← P1, P2).

All tables in this schema follow **3NF** unless explicitly approved otherwise (see [`docs/AGENT_NOTES.md`](../../docs/AGENT_NOTES.md)).
