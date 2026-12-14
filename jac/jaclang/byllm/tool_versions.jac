import os;
import stat;
import uuid;
import from contextlib { closing }

obj SQLiteToolVersions {
    has path: str;

    def postinit -> None;
    def _connect -> any;
    def snapshot(resources: tuple[str, ...]) -> tuple[any, ...] | None;
    def begin_write(resources: tuple[str, ...]) -> str;
    def finish_write(token: str) -> None;
}

def file_version(resource: str) -> tuple[any, ...] | None;
