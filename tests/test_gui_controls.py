"""Config panel, run controls and Load Program wiring, run without a display."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QTableWidgetItem
except ImportError:  # pragma: no cover - CI without Qt
    QApplication = None

from src.engine import Config
from src.parser import parse

PROGRAMS = Path(__file__).resolve().parent.parent / "programs"


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class GuiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])


class ConfigPanelTests(GuiTestCase):
    def make_panel(self, config=None):
        from src.gui.controls import ConfigPanel

        return ConfigPanel(config or Config())

    def test_round_trip_keeps_every_value(self):
        config = Config(
            latencies={"add": 3, "mul": 7, "int": 2, "load": 2, "store": 2, "branch": 2},
            stations={"add": 4, "mul": 1, "int": 3, "load": 2, "store": 5},
            cache_size=256, block_size=32, cache_hit_latency=2, cache_miss_penalty=20,
            memory_size=2048, memory_ports=1, architecture="pipeline",
            memory_fill="integer",
            fp_initial_values={"F2": 2.5}, int_initial_values={"R5": 40},
        )
        built = self.make_panel(config).build_config()
        for field in ("latencies", "stations", "cache_size", "block_size", "cache_hit_latency",
                      "cache_miss_penalty", "memory_size", "memory_ports", "architecture",
                      "memory_fill",
                      "fp_initial_values", "int_initial_values"):
            self.assertEqual(getattr(built, field), getattr(config, field), field)

    def test_cache_geometry_is_validated(self):
        panel = self.make_panel()
        panel.block_size.setValue(16)
        panel.cache_size.setValue(40)
        self.assertTrue(any("whole number of 16-byte blocks" in e for e in panel.validate()))
        with self.assertRaises(ValueError):
            panel.build_config()
        self.assertTrue(panel.errors.isVisibleTo(panel))

        panel.cache_size.setValue(48)
        panel.block_size.setValue(12)
        self.assertTrue(any("power of two" in e for e in panel.validate()))

        panel.block_size.setValue(64)
        panel.cache_size.setValue(32)
        self.assertTrue(any("cannot be larger than the cache" in e for e in panel.validate()))

        panel.block_size.setValue(16)
        panel.cache_size.setValue(64)
        self.assertEqual(panel.validate(), [])
        self.assertFalse(panel.errors.isVisibleTo(panel))
        self.assertIn("4 blocks", panel.cache_summary.text())

    def test_register_tables_parse_and_report_bad_values(self):
        panel = self.make_panel()
        panel.fp_table.setItem(1, 0, QTableWidgetItem("2.5"))
        panel.int_table.setItem(3, 0, QTableWidgetItem("0x10"))
        config = panel.build_config()
        self.assertEqual(config.fp_initial_values, {"F1": 2.5})
        self.assertEqual(config.int_initial_values, {"R3": 16})

        panel.int_table.setItem(4, 0, QTableWidgetItem("1.5"))
        panel.fp_table.setItem(2, 0, QTableWidgetItem("abc"))
        errors = panel.validate()
        self.assertIn("R4 must be a whole number, got '1.5'", errors)
        self.assertIn("F2 must be a number, got 'abc'", errors)

        panel.clear_registers()
        self.assertEqual(panel.build_config().fp_initial_values, {})

    def test_r0_is_fixed_at_zero(self):
        item = self.make_panel().int_table.item(0, 0)
        self.assertEqual(item.text(), "0")
        self.assertFalse(item.flags() & Qt.ItemFlag.ItemIsEditable)

    def test_unshown_latencies_are_kept(self):
        config = Config(latencies={"add": 2, "mul": 4, "int": 1, "load": 9, "store": 9, "branch": 1})
        built = self.make_panel(config).build_config()
        self.assertEqual((built.latencies["load"], built.latencies["store"]), (9, 9))

    def test_check_program_flags_missing_stations(self):
        panel = self.make_panel()
        panel.station_boxes["mul"].setValue(0)
        panel.station_boxes["int"].setValue(0)
        problems = panel.check_program(parse("MUL.D F1, F2, F3\nL: ADDI R1, R1, #1\nBNE R1, R2, L"))
        self.assertEqual(len(problems), 2)
        self.assertIn("MUL.D", problems[0])
        self.assertIn("ADDI, BNE", problems[1])

    def test_edits_emit_changed(self):
        panel = self.make_panel()
        seen = []
        panel.changed.connect(lambda: seen.append(1))
        panel.latency_boxes["add"].setValue(5)
        panel.pipeline_mode.setChecked(True)
        self.assertGreaterEqual(len(seen), 2)


class RunControlsTests(GuiTestCase):
    def test_buttons_follow_state(self):
        from src.gui.controls import RunControls

        controls = RunControls()
        self.assertFalse(controls.step_button.isEnabled())
        controls.set_state(has_program=True, running=False, halted=False)
        self.assertTrue(controls.step_button.isEnabled())
        self.assertFalse(controls.pause_button.isEnabled())
        controls.set_state(has_program=True, running=True, halted=False)
        self.assertFalse(controls.step_button.isEnabled())
        self.assertTrue(controls.pause_button.isEnabled())
        controls.set_state(has_program=True, running=False, halted=True)
        self.assertFalse(controls.run_button.isEnabled())
        self.assertTrue(controls.reset_button.isEnabled())

    def test_signals(self):
        from src.gui.controls import RunControls

        controls = RunControls()
        controls.set_state(has_program=True, running=False, halted=False)
        fired = []
        controls.step_requested.connect(lambda: fired.append("step"))
        controls.run_to_end_requested.connect(lambda: fired.append("end"))
        controls.speed_changed.connect(lambda ms: fired.append(ms))
        controls.step_button.click()
        controls.finish_button.click()
        controls.speed.setValue(100)
        self.assertEqual(fired, ["step", "end", 100])


class MainWindowTests(GuiTestCase):
    def make_window(self):
        from src.gui.main import MainWindow

        return MainWindow()

    def test_load_program_runs_through_the_parser(self):
        window = self.make_window()
        self.assertTrue(window.open_program(PROGRAMS / "raw_hazard.asm"))
        self.assertEqual(len(window.program), 4)
        self.assertIn("raw_hazard.asm", window.run_controls.program_label.text())
        window.step()
        self.assertEqual(window.engine.cycle, 1)
        window.run_to_end()
        self.assertTrue(window.engine.halted)
        self.assertEqual(window.engine.cycle, 9)  # see raw_hazard in run_tests.py
        self.assertFalse(window.run_controls.step_button.isEnabled())
        window.reset()
        self.assertEqual(window.engine.cycle, 0)
        self.assertTrue(window.run_controls.step_button.isEnabled())

    def test_syntax_error_is_shown_and_program_kept(self):
        window = self.make_window()
        before = window.program
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.asm"
            path.write_text("ADDI R1, R0, #1\nFOO R1\n", encoding="utf-8")
            with mock.patch("src.gui.main.QMessageBox.warning") as warning:
                self.assertFalse(window.open_program(path))
        message = warning.call_args.args[2]
        self.assertIn("bad.asm, line 2: unsupported opcode FOO", message)
        self.assertIs(window.program, before)

    def test_apply_config_validates_first(self):
        window = self.make_window()
        window.config_panel.block_size.setValue(16)
        window.config_panel.cache_size.setValue(40)
        engine = window.engine
        with mock.patch("src.gui.main.QMessageBox.warning") as warning:
            self.assertFalse(window.apply_config())
        warning.assert_called_once()
        self.assertIs(window.engine, engine)

        window.config_panel.cache_size.setValue(64)
        window.config_panel.latency_boxes["add"].setValue(5)
        self.assertTrue(window.apply_config())
        self.assertEqual(window.engine.config.latencies["add"], 5)
        self.assertEqual(window.buttons["Apply configuration"].text(), "Apply configuration")


if __name__ == "__main__":
    unittest.main()
