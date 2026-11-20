"""Metadata-only XLSX reader: never resolves caption columns/shared-string cells."""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import xml.sax
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class Done(Exception):
    pass


class Strings(xml.sax.ContentHandler):
    def __init__(self, wanted: set[int]):
        super().__init__()
        self.wanted = wanted
        self.index = -1
        self.active = False
        self.in_text = False
        self.parts = []
        self.values = {}

    def startElement(self, name, attrs):
        name = name.split(":")[-1]
        if name == "si":
            self.index += 1
            self.active = self.index in self.wanted
            self.parts = []
        if name == "t":
            self.in_text = True

    def characters(self, value):
        if self.active and self.in_text:
            self.parts.append(value)

    def endElement(self, name):
        name = name.split(":")[-1]
        if name == "t":
            self.in_text = False
        if name == "si":
            if self.active:
                self.values[self.index] = "".join(self.parts)
            self.active = False
            self.parts = []


class Cells(xml.sax.ContentHandler):
    def __init__(self, columns: set[str] | None, header_only=False):
        super().__init__()
        self.columns = columns
        self.header_only = header_only
        self.rows = []
        self.current = {}
        self.cell = None
        self.field = None
        self.parts = []

    def startElement(self, name, attrs):
        name = name.split(":")[-1]
        if name == "row":
            self.current = {}
        if name == "c":
            col = re.match(r"[A-Za-z]+", attrs["r"]).group().upper()
            self.cell = (
                (col, attrs.get("t", "n"))
                if self.columns is None or col in self.columns
                else None
            )
            self.parts = []
        if name in ("v", "t"):
            self.field = name

    def characters(self, value):
        if self.cell and self.field:
            self.parts.append(value)

    def endElement(self, name):
        name = name.split(":")[-1]
        if name in ("v", "t"):
            self.field = None
        if name == "c":
            if self.cell:
                self.current[self.cell[0]] = (self.cell[1], "".join(self.parts))
            self.cell = None
            self.parts = []
        if name == "row" and self.current:
            self.rows.append(self.current)
            if self.header_only:
                raise Done()


def parse(stream, handler):
    parser = xml.sax.make_parser()
    parser.setFeature(xml.sax.handler.feature_external_ges, False)
    parser.setFeature(xml.sax.handler.feature_external_pes, False)
    parser.setContentHandler(handler)
    try:
        parser.parse(stream)
    except Done:
        pass


class MetadataWorkbook:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def open(self, name):
        if ".." in Path(name).parts or name.startswith("/"):
            raise ValueError("Unsafe workbook relationship")
        if self.path.is_dir():
            with (self.path / name).open("rb") as stream:
                yield stream
        else:
            with ZipFile(self.path) as archive, archive.open(name) as stream:
                yield stream

    def read(self, name):
        with self.open(name) as stream:
            return stream.read()

    def sheets(self):
        book = ET.fromstring(self.read("xl/workbook.xml"))
        rels = ET.fromstring(self.read("xl/_rels/workbook.xml.rels"))
        targets = {
            r.attrib["Id"]: r.attrib["Target"]
            for r in rels
            if r.attrib.get("TargetMode") != "External"
        }
        result = {}
        for sheet in book.find(NS + "sheets"):
            key = sheet.attrib[
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            ]
            target = targets[key]
            result[sheet.attrib["name"]] = (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath("xl/" + target)
            )
        return result

    def resolve(self, rows):
        wanted = {
            int(value) for row in rows for kind, value in row.values() if kind == "s"
        }
        strings = {}
        if wanted:
            handler = Strings(wanted)
            with self.open("xl/sharedStrings.xml") as stream:
                parse(stream, handler)
            strings = handler.values
            if wanted - set(strings):
                raise ValueError("Missing workbook shared string metadata")
        return [
            {
                key: strings[int(value)] if kind == "s" else value
                for key, (kind, value) in row.items()
            }
            for row in rows
        ]

    def headers(self, sheet="Post Rows (mapped)"):
        sheets = self.sheets()
        if sheet not in sheets:
            raise ValueError("Required Post Rows (mapped) sheet is absent")
        handler = Cells(None, True)
        with self.open(sheets[sheet]) as stream:
            parse(stream, handler)
        if not handler.rows:
            raise ValueError("Missing workbook header")
        header = self.resolve(handler.rows)[0]
        if len(set(header.values())) != len(header):
            raise ValueError("Duplicate workbook headers")
        return header

    def metadata(self, columns: set[str], sheet="Post Rows (mapped)"):
        header = self.headers(sheet)
        selected = {k for k, v in header.items() if v in columns}
        if columns - set(header.values()):
            raise ValueError(
                "Required metadata columns are absent: "
                + ", ".join(sorted(columns - set(header.values())))
            )
        handler = Cells(selected)
        with self.open(self.sheets()[sheet]) as stream:
            parse(stream, handler)
        # The first selected row is the header; all other retained cells are ID/label metadata.
        for row in self.resolve(handler.rows[1:]):
            yield {header[k]: v for k, v in row.items()}
