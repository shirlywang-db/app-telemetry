"""Render reviewed SQL locally. Never creates remote objects or grants."""

import argparse
import re
from pathlib import Path


def render(*, catalog: str, schema: str, prefix: str, support_group: str) -> str:
    for value in (catalog, schema):
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,63}", value):
            raise ValueError("Catalog and schema must be lowercase UC identifiers")
    if prefix and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}_", prefix):
        raise ValueError("Prefix must be a lowercase identifier ending with underscore")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.@-]{0,127}", support_group):
        raise ValueError("Expected an approved account group name")
    result = (Path(__file__).resolve().parents[1] / "sql/views.sql").read_text()
    for key, value in {
        "CATALOG": f"`{catalog}`",
        "SCHEMA": f"`{schema}`",
        "PREFIX": prefix,
        "SUPPORT_GROUP": support_group,
    }.items():
        result = result.replace(f"__{key}__", value)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--schema", required=True)
    parser.add_argument("--prefix", default="")
    parser.add_argument("--support-group", required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    result = render(
        catalog=arguments.catalog,
        schema=arguments.schema,
        prefix=arguments.prefix,
        support_group=arguments.support_group,
    )
    arguments.output.write_text(result)
