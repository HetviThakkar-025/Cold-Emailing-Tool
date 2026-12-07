import re
from collections.abc import Generator

from sqlalchemy import Connection, Engine, Table, create_engine, inspect, text
from sqlalchemy.schema import CreateTable
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

engine = create_engine(
    get_settings().database_url,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db(bind: Engine | None = None) -> None:
    from . import models  # noqa: F401  (register tables)

    bind = bind or engine
    Base.metadata.create_all(bind=bind)
    migrate(bind)


def migrate(bind: Engine) -> None:
    """Lightweight migrations for an existing SQLite DB.

    - Columns that exist in the models but not in the DB are added.
    - A table whose DB column is NOT NULL while the model now allows NULL is rebuilt
      (SQLite cannot relax a constraint with ALTER). Row ids are preserved, so foreign
      keys from other tables stay valid.
    """
    with bind.begin() as conn:
        insp = inspect(conn)
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            db_cols = {c["name"]: c for c in insp.get_columns(table.name)}
            needs_rebuild = conn.dialect.name == "sqlite" and any(
                col.nullable and not col.primary_key and col.name in db_cols and not db_cols[col.name]["nullable"]
                for col in table.columns
            )
            if needs_rebuild:
                _rebuild_sqlite_table(conn, table, list(db_cols))
                continue
            for col in table.columns:
                if col.name in db_cols:
                    continue
                col_type = col.type.compile(dialect=conn.dialect)
                default = ""
                if not col.nullable and col_type.upper().startswith(("TEXT", "VARCHAR")):
                    default = " DEFAULT ''"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}{default}'))
            for index in table.indexes:  # indexes on newly added columns
                index.create(conn, checkfirst=True)


def _rebuild_sqlite_table(conn: Connection, table: Table, db_columns: list[str]) -> None:
    tmp = f"{table.name}__rebuild"
    ddl = str(CreateTable(table).compile(dialect=conn.dialect))
    ddl, n = re.subn(rf'^\s*CREATE TABLE\s+"?{re.escape(table.name)}"?\s*\(', f'CREATE TABLE "{tmp}" (', ddl, count=1)
    if n != 1:
        raise RuntimeError(f"Could not prepare rebuild DDL for {table.name}")
    conn.exec_driver_sql(f'DROP TABLE IF EXISTS "{tmp}"')
    conn.exec_driver_sql(ddl)
    common = ", ".join(f'"{c.name}"' for c in table.columns if c.name in db_columns)
    conn.exec_driver_sql(f'INSERT INTO "{tmp}" ({common}) SELECT {common} FROM "{table.name}"')
    conn.exec_driver_sql(f'DROP TABLE "{table.name}"')
    conn.exec_driver_sql(f'ALTER TABLE "{tmp}" RENAME TO "{table.name}"')
    for index in table.indexes:
        index.create(conn, checkfirst=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
