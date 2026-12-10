import pathlib

import sqlalchemy

from icon.config.config import Config


def create_engine(config: Config) -> sqlalchemy.engine.Engine:
    """Create the SQLite engine for the configured job database file.

    The parent directory of the database file is created if it does not exist.
    """
    sqlite_file = config.get().databases.sqlite.file
    sqlite_file_path = pathlib.Path(sqlite_file)
    if not sqlite_file_path.parent.exists():
        sqlite_file_path.parent.mkdir()

    return sqlalchemy.create_engine(f"sqlite:///{sqlite_file}", echo=False)
