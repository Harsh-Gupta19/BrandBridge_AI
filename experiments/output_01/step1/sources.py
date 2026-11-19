"""Explicit workbook and PostgreSQL adapters. Never initialize or mutate sources."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO
from zipfile import ZipFile

from experiments.output_01.audit import NS, digest


class HashedReader:
    def __init__(self, stream: BinaryIO):
        self.stream = stream
        self.hash = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.hash.update(data)
        return data


class Workbook:
    """Read a declared unpacked XLSX or XLSX file, without format fallback."""

    def __init__(self, path: Path, kind: str):
        if kind not in {"unpacked_xlsx", "xlsx"}:
            raise ValueError("explicit workbook format must be unpacked_xlsx or xlsx")
        self.path = path.resolve()
        self.kind = kind
        self.file_hashes: dict[str, str] = {}
        self.sheet_paths: dict[str, str] = {}
        self.shared: list[str] = []

    @contextmanager
    def open(self, name: str) -> Iterator[BinaryIO]:
        if name.startswith("/") or ".." in Path(name).parts:
            raise ValueError("workbook relationship leaves source root")
        if self.kind == "xlsx":
            with ZipFile(self.path, "r") as archive, archive.open(name, "r") as stream:
                yield stream
        else:
            full = (self.path / name).resolve()
            if not full.is_relative_to(self.path):
                raise ValueError("workbook part leaves source root")
            with full.open("rb") as stream:
                yield stream

    def bytes(self, name: str) -> bytes:
        with self.open(name) as stream:
            data = stream.read()
        self.file_hashes[name] = hashlib.sha256(data).hexdigest()
        return data

    def discover(self) -> None:
        root = ET.fromstring(self.bytes("xl/workbook.xml"))
        rels = ET.fromstring(self.bytes("xl/_rels/workbook.xml.rels"))
        targets = {r.attrib["Id"]: r.attrib["Target"] for r in rels}
        for sheet in root.find(NS + "sheets"):
            rid = sheet.attrib[
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            ]
            target = targets[rid]
            self.sheet_paths[sheet.attrib["name"]] = (
                target.lstrip("/") if target.startswith("/") else "xl/" + target
            )
        if self.kind == "xlsx":
            with ZipFile(self.path, "r") as archive:
                has_shared = "xl/sharedStrings.xml" in archive.namelist()
        else:
            has_shared = (self.path / "xl/sharedStrings.xml").exists()
        if has_shared:
            shared = ET.fromstring(self.bytes("xl/sharedStrings.xml"))
            self.shared = [
                "".join(n.text or "" for n in item.iter(NS + "t")) for item in shared
            ]

    def rows(self, sheet: str, id_column: str = "post_id") -> Iterator[dict[str, str]]:
        rel = self.sheet_paths[sheet]
        with self.open(rel) as stream:
            reader = HashedReader(stream)
            parser = ET.iterparse(reader, events=("start", "end"))
            _, root = next(parser)
            header = None
            for event, row in parser:
                if event != "end" or row.tag != NS + "row":
                    continue
                values = {}
                types = {}
                for cell in row:
                    if cell.find(NS + "f") is not None:
                        raise ValueError(
                            f"formula in source data sheet {sheet}; no formula execution"
                        )
                    col = 0
                    for ch in cell.attrib["r"]:
                        if ch.isalpha():
                            col = col * 26 + ord(ch.upper()) - 64
                    text = "".join(
                        x.text or ""
                        for x in cell.iter()
                        if x.tag in {NS + "t", NS + "v"}
                    )
                    if cell.attrib.get("t") == "s":
                        text = self.shared[int(text)]
                    values[col - 1] = text
                    types[col - 1] = cell.attrib.get("t")
                if values:
                    if header is None:
                        header = [values.get(i, "") for i in range(max(values) + 1)]
                        if any(not h for h in header) or len(header) != len(
                            set(header)
                        ):
                            raise ValueError(f"blank/duplicate headers in {sheet}")
                    else:
                        if id_column not in header:
                            raise ValueError(
                                f"declared ID column absent in {sheet}: {id_column}"
                            )
                        if types.get(header.index(id_column)) not in {
                            "inlineStr",
                            "s",
                            "str",
                        }:
                            raise ValueError(
                                f"post ID cell must be a string in {sheet}"
                            )
                        yield {h: values.get(i, "") for i, h in enumerate(header)}
                row.clear()
                root.clear()
            self.file_hashes[rel] = reader.hash.hexdigest()

    def identity(self) -> dict[str, Any]:
        return {
            "format": self.kind,
            "path": str(self.path),
            "filename": self.path.name,
            "file_sha256": digest(self.path) if self.kind == "xlsx" else None,
            "unpacked_parts_sha256": self.file_hashes,
            "sheets": self.sheet_paths,
        }


def credentials(path: Path, key: str) -> str:
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            name, value = line.split("=", 1)
            values[name.strip()] = value.strip().strip("\"'")
    if key not in values:
        raise ValueError("declared reader credential key is absent")
    return values[key]


@contextmanager
def database(source: dict, holder: Path):
    import psycopg
    from psycopg.rows import dict_row

    # This explicit source never reads the application's DATABASE_URL.
    password = credentials(holder / source["credential_file"], source["password_key"])
    try:
        connection = psycopg.connect(
            host=source["host"],
            port=source["port"],
            dbname=source["database"],
            user=source["user"],
            password=password,
            row_factory=dict_row,
            options="-c default_transaction_read_only=on",
            connect_timeout=10,
        )
    except psycopg.OperationalError:
        raise RuntimeError(
            "Declared read-only training database unavailable; no fallback or restoration attempted"
        ) from None
    with connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if (
            connection.execute("SHOW transaction_read_only").fetchone()[
                "transaction_read_only"
            ]
            != "on"
        ):
            raise RuntimeError("read-only transaction required")
        yield connection
