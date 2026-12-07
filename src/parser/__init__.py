"""Assembly front-end: text file -> list of Instructions (Person 1)."""

from .parser import (
    INSTRUCTION_BYTES,
    SUPPORTED_OPCODES,
    ParseError,
    Program,
    SourceLine,
    parse,
    parse_file,
    parse_program,
    parse_program_file,
)

__all__ = [
    "INSTRUCTION_BYTES",
    "SUPPORTED_OPCODES",
    "ParseError",
    "Program",
    "SourceLine",
    "parse",
    "parse_file",
    "parse_program",
    "parse_program_file",
]
