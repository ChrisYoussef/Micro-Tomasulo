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


class EngineFetchQueueTests(unittest.TestCase):
    """The engine fetches through FetchQueue and shows it in every Snapshot."""

    @staticmethod
    def run_until(engine, predicate):
        while not engine.halted:
            snapshot = engine.step()
            if predicate(snapshot):
                return snapshot
        raise AssertionError("condition never met")

    def make_engine(self, source, **config):
        from src.engine import Config, TomasuloEngine

        engine = TomasuloEngine(Config(**config))
        engine.load_program(parse(source))
        return engine

    def test_queue_is_prefetched_and_advances_one_issue_per_cycle(self):
        engine = self.make_engine("ADDI R1, R0, #1\nADDI R2, R0, #2\nADDI R3, R0, #3\n"
                                  "ADDI R4, R0, #4\nADDI R5, R0, #5")
        before = engine.snapshot()
        self.assertEqual([entry["pc"] for entry in before.fetch_queue], [0, 4, 8, 12])
        self.assertEqual(before.fetch_queue[0]["text"], "ADDI R1, R0, #1")
        self.assertEqual({entry["fetched"] for entry in before.fetch_queue}, {0})

        after = engine.step()
        self.assertEqual([entry["pc"] for entry in after.fetch_queue], [4, 8, 12, 16])
        self.assertEqual(after.fetch_queue[-1]["fetched"], 1)

    def test_taken_branch_flushes_fallthrough_and_mispredict_refetches(self):
        # BNE is predicted taken (bits 11): the two ADDIs after it are fetched,
        # then flushed. On the 2nd pass R1 == R2, so the exit is mispredicted and
        # fetch restarts at the fall-through, which must still run exactly once.
        engine = self.make_engine(
            "LOOP: ADDI R1, R1, #1\nBNE R1, R2, LOOP\nADDI R3, R3, #1\nADDI R4, R4, #1",
            int_initial_values={"R2": 2},
        )
        snapshot = self.run_until(engine, lambda s: s.flushed > 0)
        self.assertEqual(snapshot.flushed, 2)
        self.assertEqual(snapshot.fetch_queue[0]["pc"], 0)

        final = engine.run()
        self.assertEqual(final.note, "")
        self.assertEqual(final.stats["mispredicts"], 1)
        self.assertEqual(
            {name: final.registers["R"][name] for name in ("R1", "R3", "R4")},
            {"R1": 2, "R3": 1, "R4": 1},
        )
        self.assertEqual(final.fetch_queue, ())

    def test_reset_refills_the_queue(self):
        engine = self.make_engine("ADDI R1, R0, #1\nADDI R2, R0, #2")
        engine.run()
        engine.reset()
        self.assertEqual([entry["pc"] for entry in engine.snapshot().fetch_queue], [0, 4])
        self.assertEqual(engine.snapshot().flushed, 0)

    def test_empty_program_has_empty_queue(self):
        from src.engine import TomasuloEngine

        engine = TomasuloEngine()
        engine.load_program([])
        self.assertTrue(engine.halted)
        self.assertEqual(engine.snapshot().fetch_queue, ())
