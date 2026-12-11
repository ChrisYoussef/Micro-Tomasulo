"""MIPS assembly text -> list[Instruction].

Input format (Lectures 1-3)::

    ADDI R1, R0, #0         ; immediates may be written with or without '#'
    LOOP:                   ; a label on its own line ...
    L.D  F0, 0(R1)          ; ... or in front of an instruction: "LOOP: L.D F0, 0(R1)"
    MUL.D F2, F0, F4
    S.D  F2, 0(R1)
    BNE  R1, R2, LOOP

Output encoding (the contract with the issue stage, memory unit and branch unit):

=================  ==============================================================
Instruction        Instruction(opcode, destination, source1, source2, immediate, pc)
=================  ==============================================================
ADD.D F1, F2, F3   ("ADD.D", "F1", "F2", "F3", None)
ADDI R1, R2, #8    ("ADDI", "R1", "R2", None, 8)            immediate is an int
L.D F0, 8(R1)      ("L.D", "F0", "R1", None, 8)             destination = loaded reg
S.D F2, -8(R1)     ("S.D", "F2", "R1", None, -8)            destination = stored reg
BNE R1, R2, LOOP   ("BNE", None, "R1", "R2", <LOOP's pc>)   absolute byte address
=================  ==============================================================

PCs are byte addresses: instruction ``i`` (counting from 0) has ``pc = 4 * i``, and
a label is the pc of the next instruction after it.

Comments start with ``;``, ``//`` or ``#``. A ``#`` directly followed by a digit or
a sign is an immediate (``#8``, ``#-4``, ``#0x10``), and so is a ``#`` right after a
comma or ``(``; any other ``#`` starts a comment.
Everything is case-insensitive; registers and opcodes come out in upper case.

Errors raise ``ParseError`` (a ``ValueError``) carrying the 1-based line number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from src.issue.issue_stage import Instruction

INSTRUCTION_BYTES = 4
DEFAULT_REGISTER_COUNT = 32

FP_ALU_OPCODES = frozenset({"ADD.D", "SUB.D", "MUL.D", "DIV.D"})
INT_IMMEDIATE_OPCODES = frozenset({"ADDI", "SUBI"})
BRANCH_OPCODES = frozenset({"BNE", "BEQ"})
# opcode -> register bank of the loaded/stored value
LOAD_OPCODES = {"L.D": "F", "LD": "R", "LW": "R"}
STORE_OPCODES = {"S.D": "F", "SD": "R", "SW": "R"}
SUPPORTED_OPCODES = (
    FP_ALU_OPCODES
    | INT_IMMEDIATE_OPCODES
    | BRANCH_OPCODES
    | LOAD_OPCODES.keys()
    | STORE_OPCODES.keys()
)

# Opcodes people commonly type that this simulator deliberately leaves out.
UNSUPPORTED_HINTS = {
    "L.S": "single precision is not supported; use L.D",
    "S.S": "single precision is not supported; use S.D",
    "ADD.S": "single precision is not supported; use ADD.D",
    "SUB.S": "single precision is not supported; use SUB.D",
    "MUL.S": "single precision is not supported; use MUL.D",
    "DIV.S": "single precision is not supported; use DIV.D",
    "ADD": "only ADDI/SUBI are supported for integers",
    "SUB": "only ADDI/SUBI are supported for integers",
    "DADDI": "use ADDI",
    "DSUBI": "use SUBI",
    "DADDUI": "use ADDI",
}

REGISTER_ALIASES = {"ZERO": "R0", "$ZERO": "R0", "$0": "R0"}

_LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")
_LABEL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_REGISTER = re.compile(r"^([FR])(\d+)$")
_INTEGER = re.compile(r"^[+-]?(0[xX][0-9A-Fa-f]+|0[bB][01]+|\d+)$")
_MEMORY = re.compile(r"^(?P<offset>[^()]*)\(\s*(?P<base>[^()\s]+)\s*\)$")
# A '#' that is not the start of an immediate (#8, #-4, #0x1f) starts a comment.
_HASH_COMMENT = re.compile(r"#(?![+-]?\d)")


class ParseError(ValueError):
    """A problem in the assembly source, tied to one line."""

    def __init__(self, line_number: int, message: str, line_text: str = "") -> None:
        self.line_number = line_number
        self.message = message
        self.line_text = line_text.strip()
        detail = f"line {line_number}: {message}"
        if self.line_text:
            detail += f"\n    {self.line_text}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class SourceLine:
    """One instruction together with where it came from."""

    instruction: Instruction
    line_number: int
    text: str
    labels: tuple[str, ...] = ()


@dataclass(slots=True)
class Program:
    """Everything the parser learned about a file."""

    lines: list[SourceLine] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)  # label -> byte pc

    @property
    def instructions(self) -> list[Instruction]:
        return [line.instruction for line in self.lines]

    def __len__(self) -> int:
        return len(self.lines)


@dataclass(slots=True)
class _Pending:
    line_number: int
    text: str
    opcode: str
    operands: list[str]
    labels: tuple[str, ...]


def parse(source: str, *, register_count: int = DEFAULT_REGISTER_COUNT) -> list[Instruction]:
    """Parse assembly text and return the instructions in program order."""
    return parse_program(source, register_count=register_count).instructions


def parse_file(path: str | Path, *, register_count: int = DEFAULT_REGISTER_COUNT) -> list[Instruction]:
    """Read and parse an assembly file."""
    return parse_program_file(path, register_count=register_count).instructions


def parse_program_file(
    path: str | Path, *, register_count: int = DEFAULT_REGISTER_COUNT
) -> Program:
    # utf-8-sig: Notepad momken ye7faz el file "UTF-8 with BOM"; el BOM byetshal hena
    text = Path(path).read_text(encoding="utf-8-sig")
    return parse_program(text, register_count=register_count)


def parse_program(source: str, *, register_count: int = DEFAULT_REGISTER_COUNT) -> Program:
    """Two passes: collect labels and instruction text, then build Instructions."""
    if not isinstance(source, str):
        raise TypeError("source must be a string of assembly text")
    if type(register_count) is not int or register_count < 1:
        raise ValueError("register_count must be a positive integer")
    source = source.lstrip("\ufeff")  # BOM fel awel el text (copy/paste men file Windows)

    pending, labels = _first_pass(source)
    if not pending:
        raise ParseError(1, "the program contains no instructions")

    program = Program(labels=labels)
    for index, item in enumerate(pending):
        instruction = _build(item, index * INSTRUCTION_BYTES, labels, register_count)
        program.lines.append(SourceLine(instruction, item.line_number, item.text, item.labels))
    return program


def strip_comment(line: str) -> str:
    """Remove a trailing comment (``;``, ``//`` or a non-immediate ``#``)."""
    cut = len(line)
    for marker in (";", "//"):
        position = line.find(marker)
        if position != -1:
            cut = min(cut, position)
    for match in _HASH_COMMENT.finditer(line):
        # "#abc" right after a comma or "(" is a (bad) operand: keep it so the
        # error says "immediate must be an integer" rather than "empty operand".
        if line[: match.start()].rstrip().endswith((",", "(")):
            continue
        cut = min(cut, match.start())
        break
    return line[:cut]


def _first_pass(source: str) -> tuple[list[_Pending], dict[str, int]]:
    pending: list[_Pending] = []
    labels: dict[str, int] = {}
    label_lines: dict[str, int] = {}
    waiting_labels: list[str] = []

    for line_number, raw in enumerate(source.splitlines(), start=1):
        text = strip_comment(raw).strip()
        # Peel off any number of leading labels: "A: B: ADDI R1, R1, #1".
        while True:
            match = _LABEL.match(text)
            if not match:
                break
            name, text = match.group(1).upper(), match.group(2).strip()
            if name in labels:
                raise ParseError(
                    line_number,
                    f"label {name} is already defined on line {label_lines[name]}",
                    raw,
                )
            if _REGISTER.match(name) or name in SUPPORTED_OPCODES or name in REGISTER_ALIASES:
                raise ParseError(line_number, f"{name} cannot be used as a label name", raw)
            labels[name] = len(pending) * INSTRUCTION_BYTES
            label_lines[name] = line_number
            waiting_labels.append(name)
        if not text:
            continue
        if ":" in text:
            raise ParseError(line_number, "invalid label (use letters, digits and _)", raw)

        opcode, rest = (re.split(r"\s+", text, maxsplit=1) + [""])[:2]
        opcode = opcode.upper()
        operands = [part.strip() for part in rest.split(",")] if rest.strip() else []
        pending.append(_Pending(line_number, raw.strip(), opcode, operands, tuple(waiting_labels)))
        waiting_labels = []

    # Labels after the last instruction point one past the end (a clean exit target).
    return pending, labels


def _build(item: _Pending, pc: int, labels: dict[str, int], register_count: int) -> Instruction:
    opcode, operands = item.opcode, item.operands

    def fail(message: str) -> ParseError:
        return ParseError(item.line_number, message, item.text)

    if opcode not in SUPPORTED_OPCODES:
        hint = UNSUPPORTED_HINTS.get(opcode)
        supported = ", ".join(sorted(SUPPORTED_OPCODES))
        raise fail(
            f"unsupported opcode {opcode}" + (f" ({hint})" if hint else f"; supported: {supported}")
        )
    if any(not operand for operand in operands):
        raise fail(f"{opcode} has an empty operand (check the commas)")

    def expect(count: int, shape: str) -> None:
        if len(operands) != count:
            raise fail(f"{opcode} expects {count} operands ({opcode} {shape}), got {len(operands)}")

    def register(text: str, bank: str, role: str) -> str:
        return _register(text, bank, role, opcode, register_count, fail)

    if opcode in FP_ALU_OPCODES:
        expect(3, "Fd, Fs, Ft")
        return Instruction(
            opcode,
            register(operands[0], "F", "destination"),
            register(operands[1], "F", "first source"),
            register(operands[2], "F", "second source"),
            None,
            pc,
        )

    if opcode in INT_IMMEDIATE_OPCODES:
        expect(3, "Rd, Rs, #imm")
        return Instruction(
            opcode,
            register(operands[0], "R", "destination"),
            register(operands[1], "R", "source"),
            None,
            _integer(operands[2], f"{opcode} immediate", fail),
            pc,
        )

    if opcode in LOAD_OPCODES or opcode in STORE_OPCODES:
        is_load = opcode in LOAD_OPCODES
        bank = LOAD_OPCODES[opcode] if is_load else STORE_OPCODES[opcode]
        expect(2, f"{bank}t, offset(Rs)")
        data = register(operands[0], bank, "destination" if is_load else "value")
        offset, base = _memory_operand(operands[1], opcode, register_count, fail)
        return Instruction(opcode, data, base, None, offset, pc)

    # Branches
    expect(3, "Rs, Rt, LABEL")
    first = register(operands[0], "R", "first source")
    second = register(operands[1], "R", "second source")
    target_name = operands[2].upper()
    if not _LABEL_NAME.match(target_name):
        raise fail(f"{opcode} target must be a label, got {operands[2]!r}")
    if target_name not in labels:
        raise fail(f"undefined label {target_name}")
    return Instruction(opcode, None, first, second, labels[target_name], pc)


def _register(text, bank, role, opcode, register_count, fail) -> str:
    name = REGISTER_ALIASES.get(text.strip().upper(), text.strip().upper())
    match = _REGISTER.match(name)
    if not match:
        raise fail(f"{opcode} {role} must be a register like {bank}1, got {text.strip()!r}")
    if match.group(1) != bank:
        kind = "a floating-point (F)" if bank == "F" else "an integer (R)"
        raise fail(f"{opcode} {role} must be {kind} register, got {name}")
    number = int(match.group(2))
    if number >= register_count:
        raise fail(f"register {name} does not exist ({bank}0-{bank}{register_count - 1})")
    return f"{bank}{number}"


def _integer(text: str, role: str, fail) -> int:
    cleaned = text.strip()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:].strip()
    if not _INTEGER.match(cleaned):
        raise fail(f"{role} must be an integer like #8, #-4 or #0x10, got {text.strip()!r}")
    # Base 0 understands 0x/0b but rejects "08", so plain decimals use base 10.
    return int(cleaned, 0) if re.search(r"0[xXbB]", cleaned) else int(cleaned, 10)


def _memory_operand(text: str, opcode: str, register_count: int, fail) -> tuple[int, str]:
    match = _MEMORY.match(text.strip())
    if not match:
        raise fail(f"{opcode} address must look like offset(Rs), e.g. 8(R1), got {text.strip()!r}")
    offset_text = match.group("offset").strip()
    offset = _integer(offset_text, f"{opcode} offset", fail) if offset_text else 0
    base = _register(match.group("base"), "R", "base register", opcode, register_count, fail)
    return offset, base
