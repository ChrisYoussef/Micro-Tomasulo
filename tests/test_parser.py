import tempfile
import unittest
from pathlib import Path

from src.engine import Config, TomasuloEngine
from src.issue.issue_stage import Instruction
from src.parser import ParseError, parse, parse_file, parse_program
from src.parser.parser import strip_comment

SPEC_EXAMPLE = """\
ADDI R1, R0, #0
ADDI R2, R0, #32
LOOP:
L.D F0, 0(R1)
MUL.D F2, F0, F4
ADD.D F2, F2, F6
S.D F2, 0(R1)
ADDI R1, R1, #8
BNE R1, R2, LOOP
"""

PROGRAMS = Path(__file__).resolve().parent.parent / "programs"


class EncodingTests(unittest.TestCase):
    def test_spec_example_encodes_every_instruction_kind(self):
        self.assertEqual(
            parse(SPEC_EXAMPLE),
            [
                Instruction("ADDI", "R1", "R0", None, 0, 0),
                Instruction("ADDI", "R2", "R0", None, 32, 4),
                Instruction("L.D", "F0", "R1", None, 0, 8),
                Instruction("MUL.D", "F2", "F0", "F4", None, 12),
                Instruction("ADD.D", "F2", "F2", "F6", None, 16),
                Instruction("S.D", "F2", "R1", None, 0, 20),
                Instruction("ADDI", "R1", "R1", None, 8, 24),
                Instruction("BNE", None, "R1", "R2", 8, 28),
            ],
        )

    def test_pcs_are_byte_addresses_and_labels_point_at_next_instruction(self):
        program = parse_program(SPEC_EXAMPLE)
        self.assertEqual([line.instruction.pc for line in program.lines], list(range(0, 32, 4)))
        self.assertEqual(program.labels, {"LOOP": 8})
        self.assertEqual(program.lines[2].labels, ("LOOP",))
        self.assertEqual(program.lines[2].line_number, 4)

    def test_all_fp_alu_ops_and_subi(self):
        program = parse("SUB.D F1, F2, F3\nDIV.D F4, F5, F6\nSUBI R3, R4, #2")
        self.assertEqual(program[0], Instruction("SUB.D", "F1", "F2", "F3", None, 0))
        self.assertEqual(program[1], Instruction("DIV.D", "F4", "F5", "F6", None, 4))
        self.assertEqual(program[2], Instruction("SUBI", "R3", "R4", None, 2, 8))

    def test_beq_and_forward_branch(self):
        program = parse("BEQ R1, R2, DONE\nADDI R1, R1, #1\nDONE: ADDI R2, R2, #1")
        self.assertEqual(program[0], Instruction("BEQ", None, "R1", "R2", 8, 0))

    def test_label_at_end_of_program_targets_one_past_last_instruction(self):
        program = parse_program("BNE R1, R2, END\nADDI R1, R1, #1\nEND:")
        self.assertEqual(program.labels["END"], 8)
        self.assertEqual(program.instructions[0].immediate, 8)

    def test_integer_loads_and_stores(self):
        program = parse("LW R1, 4(R2)\nLD R3, 8(R2)\nSW R1, 0(R2)\nSD R3, 16(R2)")
        self.assertEqual(program[0], Instruction("LW", "R1", "R2", None, 4, 0))
        self.assertEqual(program[1], Instruction("LD", "R3", "R2", None, 8, 4))
        self.assertEqual(program[2], Instruction("SW", "R1", "R2", None, 0, 8))
        self.assertEqual(program[3], Instruction("SD", "R3", "R2", None, 16, 12))


class SyntaxTests(unittest.TestCase):
    def test_immediate_forms(self):
        program = parse(
            "ADDI R1, R0, #8\nADDI R1, R0, 8\nADDI R1, R0, #-4\n"
            "ADDI R1, R0, #0x10\nADDI R1, R0, 0x1F\nADDI R1, R0, #+3\nADDI R1, R0, #08"
        )
        self.assertEqual([item.immediate for item in program], [8, 8, -4, 16, 31, 3, 8])
        for item in program:
            self.assertIs(type(item.immediate), int)

    def test_memory_operand_forms(self):
        program = parse(
            "L.D F0, 0(R1)\nL.D F0, -8(R2)\nL.D F0, (R3)\nL.D F0, 0x10( R4 )\nL.D F0, #8(R5)"
        )
        self.assertEqual(
            [(item.immediate, item.source1) for item in program],
            [(0, "R1"), (-8, "R2"), (0, "R3"), (16, "R4"), (8, "R5")],
        )

    def test_case_whitespace_and_tabs_are_ignored(self):
        program = parse("loop:\tadd.d\tf1 ,f2,  f3\n   bne r1,r2,Loop  ")
        self.assertEqual(program[0], Instruction("ADD.D", "F1", "F2", "F3", None, 0))
        self.assertEqual(program[1], Instruction("BNE", None, "R1", "R2", 0, 4))

    def test_label_on_same_line_and_stacked_labels(self):
        program = parse_program("A: B:\nC: ADDI R1, R1, #1\nBNE R1, R2, B")
        self.assertEqual(program.labels, {"A": 0, "B": 0, "C": 0})
        self.assertEqual(program.lines[0].labels, ("A", "B", "C"))

    def test_comments(self):
        source = """
        # a full-line comment
        ; another
        // and another
        ADDI R1, R0, #5   # 5 is an immediate, this is a comment
        ADD.D F1, F2, F3  ; trailing
        SUB.D F1, F2, F3  // trailing
        ADDI R2, R0, #3#no space comment
        """
        program = parse(source)
        self.assertEqual(len(program), 4)
        self.assertEqual(program[0].immediate, 5)
        self.assertEqual(program[3].immediate, 3)

    def test_strip_comment_keeps_immediates(self):
        self.assertEqual(strip_comment("ADDI R1, R0, #-4 # note").strip(), "ADDI R1, R0, #-4")
        self.assertEqual(strip_comment("#comment"), "")

    def test_zero_alias(self):
        self.assertEqual(parse("ADDI R1, ZERO, #1")[0].source1, "R0")

    def test_register_count_limits_register_names(self):
        self.assertEqual(parse("ADD.D F7, F0, F1", register_count=8)[0].destination, "F7")
        with self.assertRaisesRegex(ParseError, "F8 does not exist"):
            parse("ADD.D F8, F0, F1", register_count=8)


class ErrorTests(unittest.TestCase):
    def assertParseError(self, source, pattern, line):
        with self.assertRaisesRegex(ParseError, pattern) as context:
            parse(source)
        self.assertEqual(context.exception.line_number, line)
        return context.exception

    def test_unknown_opcode_reports_line_and_text(self):
        error = self.assertParseError("ADDI R1, R0, #1\n\nFOO R1, R2", "unsupported opcode FOO", 3)
        self.assertIn("FOO R1, R2", str(error))
        self.assertIn("line 3", str(error))

    def test_single_precision_gets_a_hint(self):
        self.assertParseError("L.S F0, 0(R1)", "single precision", 1)
        self.assertParseError("ADD.S F0, F1, F2", "use ADD.D", 1)

    def test_undefined_label(self):
        self.assertParseError("ADDI R1, R1, #1\nBNE R1, R2, NOWHERE", "undefined label NOWHERE", 2)

    def test_duplicate_label(self):
        self.assertParseError("L: ADDI R1, R1, #1\nL: ADDI R1, R1, #1", "already defined on line 1", 2)

    def test_reserved_label_names(self):
        self.assertParseError("R1: ADDI R1, R1, #1", "cannot be used as a label", 1)
        self.assertParseError("ADDI: ADDI R1, R1, #1", "cannot be used as a label", 1)

    def test_wrong_register_bank(self):
        self.assertParseError("ADD.D R1, F2, F3", "floating-point", 1)
        self.assertParseError("ADDI F1, R2, #1", "integer", 1)
        self.assertParseError("L.D R1, 0(R2)", "floating-point", 1)
        self.assertParseError("LW F1, 0(R2)", "integer", 1)
        self.assertParseError("L.D F1, 0(F2)", "base register", 1)
        self.assertParseError("BNE F1, R2, X\nX:", "integer", 1)

    def test_operand_count(self):
        self.assertParseError("ADD.D F1, F2", "expects 3 operands", 1)
        self.assertParseError("L.D F1", "expects 2 operands", 1)
        self.assertParseError("ADD.D F1, , F3", "empty operand", 1)

    def test_bad_immediates(self):
        self.assertParseError("ADDI R1, R0, #1.5", "must be an integer", 1)
        self.assertParseError("ADDI R1, R0, R2", "must be an integer", 1)
        self.assertParseError("ADDI R1, R0, #abc", "must be an integer", 1)

    def test_bad_memory_operand(self):
        self.assertParseError("L.D F0, 0[R1]", r"offset\(Rs\)", 1)
        self.assertParseError("L.D F0, R1", r"offset\(Rs\)", 1)

    def test_branch_target_must_be_a_label(self):
        self.assertParseError("BNE R1, R2, 8", "must be a label", 1)

    def test_bad_register_name(self):
        self.assertParseError("ADD.D F1, F2, X3", "must be a register", 1)

    def test_empty_program(self):
        self.assertParseError("# nothing here\n\n", "no instructions", 1)

    def test_parse_error_is_a_value_error(self):
        self.assertTrue(issubclass(ParseError, ValueError))


class FileTests(unittest.TestCase):
    def test_parse_file_reads_from_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "p.asm"
            path.write_text(SPEC_EXAMPLE, encoding="utf-8")
            self.assertEqual(parse_file(path), parse(SPEC_EXAMPLE))
            self.assertEqual(parse_file(str(path)), parse(SPEC_EXAMPLE))

    def test_notepad_file_with_bom_and_crlf_loads(self):
        # Notepad "UTF-8 with BOM" + Windows line endings
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "p.asm"
            path.write_bytes(b"\xef\xbb\xbf" + SPEC_EXAMPLE.replace("\n", "\r\n").encode())
            self.assertEqual(parse_file(path), parse(SPEC_EXAMPLE))

    def test_every_bundled_program_parses_and_runs_to_completion(self):
        files = sorted(PROGRAMS.glob("*.asm"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(program=path.name):
                # non-zero FP registers, so a DIV.D never divides by zero
                values = {f"F{index}": 2.0 for index in range(1, 32)}
                engine = TomasuloEngine(Config(fp_initial_values=values))
                engine.load_program(parse_file(path))
                snapshot = engine.run()
                self.assertTrue(snapshot.halted)
                self.assertEqual(snapshot.note, "")


if __name__ == "__main__":
    unittest.main()
