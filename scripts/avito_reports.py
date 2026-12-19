"""Render private reports on one independent SQLite reader."""
from contextlib import closing
import sqlite3

import avito_hourly as a
import avito_flow as flow
from avito_preliminary import build
from avito_audit import save
from avito_stream import dashboard


def render(run, groups, cfg, final_phase=False):
    path = (a.HOME / "market.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(path, uri=True, timeout=10)) as source, closing(sqlite3.connect("")) as db:
        # Kit analysis rebuilds derived tables. Keep those writes off the live collector.
        source.backup(db,pages=256)
        db.row_factory = sqlite3.Row
        flow.status(db, run, a.write, cfg)
        if cfg.get("audit_revision"):
            import avito_sweep
            avito_sweep.report(db,cfg)
        flow.regions(db, a.write)
        items = list(a.snapshot(db, run))
        save(db, run, a.write, items)
        dashboard(db, run, items, a.write)
        if cfg.get("cycle_audit_since"):
            import avito_cycle_audit
            avito_cycle_audit.refresh(a.HOME, groups, cfg["cycle_audit_since"], a.write)
        from avito_health import health, prepare
        health(db)
        if final_phase and cfg.get("prepare_next"):
            prepare(db,run)
        return build(db)
