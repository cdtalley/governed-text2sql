from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest

from governed_text2sql import (
    Guard,
    Policy,
    ReadOnlyExecutor,
    SchemaCatalog,
    demo_db_path,
    demo_policy,
)
from governed_text2sql.demo_db import GLOSSARY, SYNONYMS, TABLE_DESCRIPTIONS


@pytest.fixture(scope="session")
def db_path():
    return demo_db_path()


@pytest.fixture(scope="session")
def policy() -> Policy:
    return dataclasses.replace(demo_policy(), query_timeout_s=1.0)


@pytest.fixture(scope="session")
def guard(policy: Policy) -> Guard:
    return Guard(policy)


@pytest.fixture(scope="session")
def catalog(db_path, policy) -> SchemaCatalog:
    return SchemaCatalog(db_path, policy, GLOSSARY, TABLE_DESCRIPTIONS, SYNONYMS)


@pytest.fixture
def executor(db_path, policy) -> Iterator[ReadOnlyExecutor]:
    with ReadOnlyExecutor(db_path, policy) as ex:
        yield ex
