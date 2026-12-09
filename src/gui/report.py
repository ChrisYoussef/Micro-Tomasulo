"""Text report: configuration, run statistics and the timing sequence."""

from __future__ import annotations

from src.engine import Config, Snapshot


def build_report(config: Config, snapshot: Snapshot) -> str:
    stats = snapshot.stats
    lines = [
        "Tomasulo simulator report",
        "",
        "Configuration",
        f"  architecture: {snapshot.mode}",
        f"  latencies: {config.latencies}",
        f"  stations: {config.stations}",
        f"  cache: {config.cache_size} bytes, block {config.block_size}, "
        f"hit {config.cache_hit_latency}, miss penalty {config.cache_miss_penalty}",
        f"  write policy: {config.cache_write_policy}",
        f"  memory: {config.memory_size} bytes, {config.memory_ports} ports",
        "",
        "Results",
        f"  cycles: {snapshot.cycle}",
        f"  instructions issued: {stats['issued']}",
        f"  instructions completed: {stats['completed']}",
        f"  IPC: {stats['ipc']:.3f}",
        f"  stalls: {stats['stalls']}",
        f"  branch mispredicts: {stats['mispredicts']}",
        f"  cache hits/misses: {snapshot.cache['hits']}/{snapshot.cache['misses']}",
    ]
    if snapshot.note:
        lines.append(f"  note: {snapshot.note}")

    if snapshot.mode == "pipeline":
        return "\n".join(lines + ["", *pipeline_table(snapshot)]) + "\n"

    lines += [
        "",
        "Timing sequence",
        f"{'PC':>5} {'issue':>6} {'exec':>10} {'wb':>6}  instruction",
    ]
    for item in snapshot.queue:
        record = next(
            (entry for entry in stats["instructions"] if entry["pc"] == item["pc"]), {}
        )
        start, end = record.get("exec_start"), record.get("exec_end")
        window = f"{start}-{end}" if start is not None else "-"
        lines.append(
            f"{item['pc']:>5} {record.get('issue', '-'):>6} {window:>10} "
            f"{record.get('writeback', '-'):>6}  {item['text']}"
        )
    return "\n".join(lines) + "\n"


def pipeline_table(snapshot: Snapshot) -> list[str]:
    """Regular pipeline timing sequence in the Tutorial 2 layout (s = stall)."""
    cycles = range(1, snapshot.cycle + 1)
    width = max([24, *(len(row["text"]) + 2 for row in snapshot.pipeline)])
    lines = ["Pipeline timing sequence (s = stall)",
             "Instruction".ljust(width) + "".join(f"{c:>6}" for c in cycles)]
    for row in snapshot.pipeline:
        name = row["text"] + (" (flushed)" if row["flushed"] else "")
        lines.append(name.ljust(width) + "".join(f"{row['cells'].get(c, ''):>6}" for c in cycles))
    return lines
