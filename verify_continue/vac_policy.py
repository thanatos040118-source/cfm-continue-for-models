"""Timing policy shared by the portable SDK and the standalone Skill."""

WINDOW = 24 * 60 * 60
REFRESH = 12 * 60 * 60
MAX_SLEEP = 12 * 60 * 60


def renew_at(anchor, now, interval=REFRESH):
    """Return one new anchor after an eligible interval, never replay missed ticks."""
    return now if interval and interval > 0 and now - anchor >= interval else anchor



def indexed(db, scope, digest):
    """Older checkpoints may predate the proof index. A read never creates it."""
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='proofs'").fetchone()
                and db.execute("SELECT 1 FROM proofs WHERE scope=? AND digest=?", (scope,digest)).fetchone())


def index_proof(db, marker, seq):
    """Store a digest once, in the same transaction as its checkpoint."""
    if marker:
        db.execute("CREATE TABLE IF NOT EXISTS proofs(scope TEXT, digest TEXT, seq INTEGER, "
                   "PRIMARY KEY(scope,digest)) WITHOUT ROWID")
        db.execute("INSERT OR IGNORE INTO proofs VALUES(?,?,?)", (*marker,seq))
