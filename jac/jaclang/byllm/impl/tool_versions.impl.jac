impl SQLiteToolVersions._connect -> any {
    import sqlite3;
    return sqlite3.connect(self.path, isolation_level=None);
}

impl SQLiteToolVersions.postinit -> None {
    if not os.path.isabs(self.path) {
        raise ValueError("Use an absolute path to a local versions database");
    }
    with closing(self._connect()) as db, db {
        db.execute("BEGIN IMMEDIATE");
        db.execute(
            "CREATE TABLE IF NOT EXISTS tool_versions (resource TEXT PRIMARY KEY, revision TEXT NOT NULL)"
        );
        db.execute(
            "CREATE TABLE IF NOT EXISTS tool_writers (token TEXT, resource TEXT, PRIMARY KEY(token, resource))"
        );
        db.executemany(
            "INSERT OR IGNORE INTO tool_versions VALUES (?, ?)",
            [(key, uuid.uuid4().hex) for key in ("*", "")]
        );
    }
}

impl SQLiteToolVersions.snapshot(resources: tuple[str, ...]) -> tuple[any, ...] | None {
    with closing(self._connect()) as db, db {
        db.execute("BEGIN");
        if db.execute("SELECT 1 FROM tool_writers LIMIT 1").fetchone() {
            return None;
        }
        versions: list[any] = [];
        watch = ("", ) if "*" in resources else resources;
        for key in ["*", *watch] {
            row = db.execute(
                "SELECT revision FROM tool_versions WHERE resource=?", (key, )
            ).fetchone();
            if row is None and key in ("*", "") {
                return None;
            }
            versions.append(row);
        }
        return tuple(versions);
    }
}

impl SQLiteToolVersions.begin_write(resources: tuple[str, ...]) -> str {
    token = uuid.uuid4().hex;
    with closing(self._connect()) as db, db {
        db.execute("BEGIN IMMEDIATE");
        db.executemany(
            "INSERT INTO tool_writers VALUES (?, ?)",
            [(token, name) for name in set(resources or ("*", ))]
        );
    }
    return token;
}

impl SQLiteToolVersions.finish_write(token: str) -> None {
    with closing(self._connect()) as db, db {
        db.execute("BEGIN IMMEDIATE");
        rows = db.execute(
            "SELECT resource FROM tool_writers WHERE token=?", (token, )
        ).fetchall();
        if not rows {
            raise ValueError("Unknown or already completed write");
        }
        db.executemany(
            "INSERT OR REPLACE INTO tool_versions VALUES (?, ?)",
            [(row[0], token) for row in rows] + [("", token)]
        );
        db.execute("DELETE FROM tool_writers WHERE token=?", (token, ));
    }
}

impl file_version(resource: str) -> tuple[any, ...] | None {
    import hashlib;
    if not resource.startswith("file:") {
        return None;
    }
    path = resource[5:];
    if not os.path.isabs(path) or not stat.S_ISREG(os.stat(path).st_mode) {
        return None;
    }
    def stamp(data: any) -> tuple[any, ...] {
        return (
            data.st_dev,
            data.st_ino,
            data.st_size,
            data.st_mtime_ns,
            data.st_ctime_ns,
            data.st_mode
        );
    }
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0));
    with os.fdopen(fd, "rb") as stream {
        info = os.fstat(fd);
        if not stat.S_ISREG(info.st_mode) {
            return None;
        }
        digest = hashlib.file_digest(stream, "sha256").digest();
        if stamp(info) != stamp(os.fstat(fd)) or stamp(info) != stamp(os.stat(path)) {
            return None;
        }
        return (stamp(info), digest);
    }
}
