"""Resource counters exposed to the local dashboard on Linux."""

from pathlib import Path
from shutil import disk_usage


def cpu_counters():
    try:
        with Path("/proc/stat").open() as stats:
            counters = [int(value) for value in stats.readline().split()[1:9]]
        total = sum(counters)
        return {"total": total, "busy": total - counters[3] - counters[4]}
    except (OSError, ValueError, IndexError):
        return None


def memory_usage():
    try:
        memory = {}
        with Path("/proc/meminfo").open() as stats:
            for line in stats:
                name, _, value = line.partition(":")
                if name in {"MemTotal", "MemAvailable"}:
                    memory[name] = int(value.split()[0]) * 1024
        return {"total": memory["MemTotal"], "available": memory["MemAvailable"]}
    except (OSError, ValueError, KeyError, IndexError):
        return None


def filesystem_usage():
    try:
        total, used, free = disk_usage("/")
        return {"total": total, "used": used, "available": free}
    except OSError:
        return None
