"""Latency countdown and arithmetic for ready reservation stations."""

from __future__ import annotations

from dataclasses import dataclass

from src.issue.issue_stage import Instruction, Operand, ReservationStation


@dataclass(frozen=True, slots=True)
class CompletedResult:
    tag: str
    destination: str
    value: Operand
    instruction: Instruction


class ExecutionUnit:
    """Starts ready stations and returns completed results for the CDB.

    Latencies are positive cycle counts. A newly started operation consumes its
    first execution cycle immediately; a latency of one completes on that call.
    A ready ``DIV.D`` with a zero divisor raises ``ZeroDivisionError`` before
    countdown begins; the station stays busy and unfinished, and the caller
    should treat the simulation as failed.
    """

    def __init__(self, latencies: dict[str, int]) -> None:
        if not isinstance(latencies, dict):
            raise TypeError("Execution latencies must be a dictionary")
        self.latencies: dict[str, int] = {}
        for unit, latency in latencies.items():
            if not isinstance(unit, str) or unit.lower() not in {"add", "mul", "int"}:
                raise ValueError(f"Unsupported execution unit {unit!r}")
            normalized_unit = unit.lower()
            if normalized_unit in self.latencies:
                raise ValueError(f"Duplicate execution latency for unit {normalized_unit!r}")
            if type(latency) is not int or latency <= 0:
                raise ValueError(f"Latency for {unit!r} must be a positive integer")
            self.latencies[normalized_unit] = latency

    def step(self, stations: list[ReservationStation]) -> list[CompletedResult]:
        """Advance operations and return every result still awaiting the CDB.

        Finished stations remain occupied and their results are returned again
        on later calls. Thus, if multiple operations complete in one cycle, a
        result not selected for publication that cycle is still available.
        The caller retires a published result by passing its broadcast to
        ``IssueStage.receive_broadcast``.
        """
        completed: list[CompletedResult] = []
        for station in stations:
            if not station.busy:
                continue
            instruction = station.instruction
            if instruction is None or station.destination is None:
                continue
            if station.finished:
                completed.append(
                    CompletedResult(
                        station.name, station.destination, station.result, instruction
                    )
                )
                continue
            if not station.operands_ready:
                continue
            if instruction.opcode.upper() == "DIV.D" and station.value2 == 0:
                raise ZeroDivisionError("DIV.D cannot divide by zero")
            unit_latency = self.latencies.get(station.unit)
            if unit_latency is None:
                raise ValueError(f"No latency configured for unit {station.unit!r}")
            if not station.executing:
                station.remaining = unit_latency
                station.executing = True
            assert station.remaining is not None
            station.remaining -= 1
            if station.remaining == 0:
                station.result = self._evaluate(
                    instruction.opcode.upper(), station.value1, station.value2
                )
                station.finished = True
                completed.append(
                    CompletedResult(
                        station.name, station.destination, station.result, instruction
                    )
                )
        return completed

    @staticmethod
    def _evaluate(opcode: str, value1: Operand, value2: Operand) -> Operand:
        if value1 is None or value2 is None:
            raise ValueError("Cannot execute with an unavailable operand")
        if opcode in {"ADD.D", "ADDI"}:
            return value1 + value2
        if opcode in {"SUB.D", "SUBI"}:
            return value1 - value2
        if opcode == "MUL.D":
            return value1 * value2
        if opcode == "DIV.D":
            if value2 == 0:
                raise ZeroDivisionError("DIV.D cannot divide by zero")
            return value1 / value2
        raise ValueError(f"Unsupported arithmetic opcode {opcode!r}")
