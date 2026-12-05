#!/usr/bin/env python3
"""TOML 1.0 config reader for hosts predating the standard-library tomllib."""
from __future__ import annotations

from datetime import date, datetime, time
import json
import re
from typing import Any


_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_SPACE = re.compile(r"[ \t]*")
_STRING = re.compile(
    r'''"""(?:[^"\\]|\\[\s\S]|"(?!")|""(?!"))*?"{3,5}'''
    r"""|'''[\s\S]*?'{3,5}"""
    r'''|"(?:[^\n"\\]|\\[^\n])*"'''
    r"""|'[^'\n]*'"""
)
_ESCAPE = re.compile(r"\\([btnfr\"\\]|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[ \t]*\n[ \t\n]*|[\s\S]?)")
_SCALAR = re.compile(r"(?:\d{4}-\d\d-\d\d )?[^ \t\n#,\]}]+")
_DIGITS = r"[0-9](?:_?[0-9])*"
_DECIMAL = r"(?:0|[1-9](?:_?[0-9])*)"
_NUMBER = re.compile(
    rf"[+-]?(?:inf|nan|{_DECIMAL}(?:\.{_DIGITS})?(?:[eE][+-]?{_DIGITS})?)"
    r"|0x[0-9a-fA-F](?:_?[0-9a-fA-F])*|0o[0-7](?:_?[0-7])*|0b[01](?:_?[01])*"
)
_DATE = r"\d{4}-\d\d-\d\d"
_TIME = r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?"
_TEMPORAL = re.compile(rf"({_DATE})(?:[Tt ]({_TIME})([Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?|({_TIME})")


class _ConfigParser:
    def __init__(self, text: str) -> None:
        self.text = text.replace("\r\n", "\n")
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", self.text):
            raise ValueError("Invalid control character in TOML")
        self.pos = 0
        self.root: dict[str, Any] = {}
        self.array_tables: set[int] = set()
        self.explicit_tables: set[int] = set()
        self.dotted_tables: set[int] = set()
        self.inline_tables: set[int] = set()

    def _match(self, pattern: re.Pattern[str]) -> str:
        match = pattern.match(self.text, self.pos)
        if not match:
            raise ValueError(f"Invalid TOML at offset {self.pos}")
        self.pos = match.end()
        return match[0]

    def _take(self, literal: str) -> bool:
        if not self.text.startswith(literal, self.pos):
            return False
        self.pos += len(literal)
        return True

    def _require(self, literal: str) -> None:
        if not self._take(literal):
            raise ValueError(f"Expected {literal!r} at TOML offset {self.pos}")

    def _line_end(self) -> bool:
        self._match(_SPACE)
        if self._take("#"):
            self.pos = self.text.find("\n", self.pos)
            if self.pos == -1:
                self.pos = len(self.text)
        return self._take("\n") or self.pos == len(self.text)

    def _space_in_array(self) -> None:
        while self.pos < len(self.text) and self._line_end():
            pass

    def _string(self, *, key: bool = False) -> str:
        literal = self._match(_STRING)
        multilined = literal.startswith(('"""', "'''"))
        if multilined and key:
            raise ValueError("Multiline TOML key")
        if multilined:
            value = literal[3:-3].removeprefix("\n")
        else:
            value = literal[1:-1]
        if literal[0] == "'":
            return value

        def decode(match: re.Match[str]) -> str:
            esc = match[1]
            if esc and esc[0] in "uU":
                codepoint = int(esc[1:], 16)
                if 0xD800 <= codepoint <= 0xDFFF:
                    raise ValueError("Invalid Unicode scalar in TOML")
                return chr(codepoint)
            if multilined and "\n" in esc:
                return ""
            if esc not in ('b', 't', 'n', 'f', 'r', '"', '\\'):
                raise ValueError("Invalid TOML escape")
            return json.loads(f'"\\{esc}"')

        return _ESCAPE.sub(decode, value)

    def _key(self) -> list[str]:
        parts = []
        while True:
            self._match(_SPACE)
            if self.text[self.pos:self.pos + 1] in ('"', "'"):
                parts.append(self._string(key=True))
            else:
                parts.append(self._match(_BARE_KEY))
            self._match(_SPACE)
            if not self._take("."):
                return parts

    def _parent(self, table: dict[str, Any], parts: list[str], *, dotted: bool) -> dict[str, Any]:
        for key in parts:
            table = table.setdefault(key, {})
            if not dotted and id(table) in self.array_tables:
                table = table[-1]
            if not isinstance(table, dict) or id(table) in self.inline_tables:
                raise ValueError("Cannot extend a TOML value as a table")
            if dotted:
                if id(table) in self.explicit_tables:
                    raise ValueError("Cannot redeclare a TOML table with dotted keys")
                self.dotted_tables.add(id(table))
        return table

    def _assign(self, table: dict[str, Any]) -> None:
        *path, key = self._key()
        self._require("=")
        value = self._value()
        target = self._parent(table, path, dotted=True)
        if key in target:
            raise ValueError("Duplicate TOML key")
        target[key] = value

    def _value(self) -> Any:
        self._match(_SPACE)
        if self.text[self.pos:self.pos + 1] in ('"', "'"):
            return self._string()
        if self._take("["):
            values = []
            self._space_in_array()
            while not self._take("]"):
                values.append(self._value())
                self._space_in_array()
                if self._take("]"):
                    break
                self._require(",")
                self._space_in_array()
            return values
        if self._take("{"):
            table: dict[str, Any] = {}
            self._match(_SPACE)
            if not self._take("}"):
                while True:
                    self._assign(table)
                    self._match(_SPACE)
                    if self._take("}"):
                        break
                    self._require(",")
            self.inline_tables.add(id(table))
            return table
        literal = self._match(_SCALAR)
        if literal in ("true", "false"):
            return literal == "true"
        if _NUMBER.fullmatch(literal):
            if literal.startswith(("0x", "0o", "0b")):
                return int(literal, 0)
            if re.search(r"[.eE]", literal) or literal.lstrip("+-") in ("inf", "nan"):
                return float(literal)
            return int(literal)
        match = _TEMPORAL.fullmatch(literal)
        if not match:
            raise ValueError(f"Invalid TOML value at offset {self.pos}")
        day, clock, tz, local_time = match.groups()
        clock = clock or local_time
        if clock:
            clock = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), clock)
        if day and clock:
            return datetime.fromisoformat(day + "T" + clock + ("+00:00" if tz in ("Z", "z") else (tz or "")))
        return date.fromisoformat(day) if day else time.fromisoformat(clock)

    def parse(self) -> dict[str, Any]:
        current = self.root
        while self.pos < len(self.text):
            if self._line_end():
                continue
            if self._take("["):
                array = self._take("[")
                *path, name = self._key()
                self._require("]]" if array else "]")
                parent = self._parent(self.root, path, dotted=False)
                if array:
                    if name not in parent:
                        parent[name] = []
                        self.array_tables.add(id(parent[name]))
                    entries = parent[name]
                    if id(entries) not in self.array_tables:
                        raise ValueError("Cannot redeclare TOML value as array of tables")
                    current = {}
                    entries.append(current)
                else:
                    current = parent.setdefault(name, {})
                    if not isinstance(current, dict) or id(current) in (
                        self.explicit_tables | self.inline_tables | self.dotted_tables
                    ):
                        raise ValueError("Cannot redeclare TOML table")
                    self.explicit_tables.add(id(current))
            else:
                self._assign(current)
            if not self._line_end():
                raise ValueError(f"Unexpected content at TOML offset {self.pos}")
        return self.root


def parse_config(text: str) -> dict[str, Any]:
    return _ConfigParser(text).parse()
