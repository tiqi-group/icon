from pathlib import Path

import sqlalchemy
from sqlalchemy.engine import Engine


def create_engine(path: str | Path) -> Engine:
    path = Path(path)
    if not path.parent.exists():
        path.parent.mkdir()
    return sqlalchemy.create_engine(f"sqlite:///{path}", echo=False)
