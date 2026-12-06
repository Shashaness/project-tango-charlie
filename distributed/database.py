"""Own a coordinator SQLite handle without extending any transaction lifetime."""

import os
import sqlite3
import stat
from contextlib import contextmanager
from threading import get_ident


def database_file_identity(path):
    try:
        info = path.lstat()
    except OSError as error:
        raise sqlite3.OperationalError("Database file unavailable") from error
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise sqlite3.OperationalError("Database file must be owner-only")
    return info.st_dev, info.st_ino


class PersistentConnection:
    def __init__(self, path, connect):
        self.path = path
        self.owner = get_ident()
        self.identity = database_file_identity(self.path)
        self.connection = connect()
        self.invalid = False
        self.borrowed = False
        try:
            self.verify_file()
        except BaseException:
            self.close()
            raise

    def verify_file(self):
        try:
            if database_file_identity(self.path) != self.identity:
                raise sqlite3.OperationalError("Database file was replaced")
        except sqlite3.Error:
            self.invalid = True
            raise

    def require_owner(self):
        if self.owner != get_ident():
            raise sqlite3.ProgrammingError("Database connection used outside its owner thread")

    @contextmanager
    def use(self):
        self.require_owner()
        if self.connection is None or self.invalid or self.borrowed:
            raise sqlite3.OperationalError("Persistent database connection unavailable")
        self.verify_file()
        self.borrowed = True
        try:
            yield self.connection
        finally:
            try:
                if self.connection.in_transaction:
                    self.connection.rollback()
                    raise sqlite3.OperationalError("Database operation left an open transaction")
            except sqlite3.Error:
                self.invalid = True
                raise
            finally:
                self.borrowed = False

    def close(self):
        self.require_owner()
        if self.borrowed:
            raise sqlite3.ProgrammingError("Cannot close a borrowed database connection")
        if self.connection is not None:
            connection, self.connection = self.connection, None
            connection.close()
