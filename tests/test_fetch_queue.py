import unittest

from src.frontend import FetchQueue, InstructionMemory
from src.parser import parse

PROGRAM = parse("ADDI R1, R0, #0\nLOOP: ADDI R1, R1, #8\nADD.D F1, F2, F3\nBNE R1, R2, LOOP")


class InstructionMemoryTests(unittest.TestCase):
    def test_instruction_at_byte_pc(self):
        memory = InstructionMemory(PROGRAM)
        self.assertEqual(memory.instruction_at(0).opcode, "ADDI")
        self.assertEqual(memory.instruction_at(8).opcode, "ADD.D")
        self.assertIsNone(memory.instruction_at(16))
        self.assertEqual(memory.end_pc, 16)

    def test_misaligned_or_negative_pc_is_rejected(self):
        memory = InstructionMemory(PROGRAM)
        for pc in (2, -4, 1.0):
            with self.subTest(pc=pc), self.assertRaises(ValueError):
                memory.instruction_at(pc)

    def test_pcs_are_renumbered(self):
        from dataclasses import replace

        shuffled = [replace(item, pc=99) for item in PROGRAM]
        self.assertEqual([item.pc for item in InstructionMemory(shuffled)], [0, 4, 8, 12])

    def test_rejects_text_and_non_instructions(self):
        with self.assertRaises(TypeError):
            InstructionMemory("ADDI R1, R0, #1")
        with self.assertRaises(TypeError):
            InstructionMemory([object()])


class FetchQueueTests(unittest.TestCase):
    def test_fetch_in_program_order_until_full(self):
        queue = FetchQueue(PROGRAM, capacity=2)
        self.assertEqual(queue.fill(cycle=1), 2)
        self.assertTrue(queue.full)
        self.assertEqual(queue.pc, 8)
        self.assertEqual(queue.pop().pc, 0)
        self.assertEqual(queue.peek().pc, 4)
        self.assertEqual(queue.snapshot()[0], {"pc": 4, "opcode": "ADDI", "fetched": 1})

    def test_fetch_stops_at_end_of_program(self):
        queue = FetchQueue(PROGRAM, capacity=None)
        self.assertEqual(queue.fill(), 4)
        self.assertTrue(queue.fetch_done)
        self.assertIsNone(queue.fetch())
        while not queue.empty:
            queue.pop()
        self.assertTrue(queue.done)

    def test_redirect_flushes_and_jumps(self):
        queue = FetchQueue(PROGRAM, capacity=None)
        queue.fill()
        self.assertEqual(queue.redirect(4), 4)
        self.assertTrue(queue.empty)
        self.assertEqual(queue.flushed, 4)
        self.assertEqual(queue.fetch().pc, 4)

    def test_redirect_past_end_means_fall_off(self):
        queue = FetchQueue(PROGRAM)
        queue.redirect(16)
        self.assertTrue(queue.done)
        with self.assertRaises(ValueError):
            queue.redirect(20)
        with self.assertRaises(ValueError):
            queue.redirect(6)

    def test_pop_empty_raises_and_reset_restarts(self):
        queue = FetchQueue(PROGRAM)
        with self.assertRaises(IndexError):
            queue.pop()
        queue.fill()
        queue.reset()
        self.assertEqual((queue.pc, len(queue)), (0, 0))

    def test_invalid_capacity(self):
        for capacity in (0, -1, 1.5):
            with self.subTest(capacity=capacity), self.assertRaises(ValueError):
                FetchQueue(PROGRAM, capacity=capacity)


if __name__ == "__main__":
    unittest.main()
