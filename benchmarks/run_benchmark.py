"""Compares KIRO with and without its lessons, on a stand-in PC. It uses your Claude plan like normal tasks do.

    python benchmarks\\run_benchmark.py pilot            24 short tasks (6 tasks, memory on and off, 2 times)
    python benchmarks\\run_benchmark.py pilot --only T01 --repeats 1

Other sets: files, full (full opens Notepad and KIRO's browser on your screen).
"""
import argparse

from runner import OFF, ON, dataset, run_set


def main(conditions=(ON, OFF)):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("set", nargs="?", default="pilot", choices=sorted(dataset()["sets"]))
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--seed", type=int, default=1, help="changes the random order")
    p.add_argument("--repeats", type=int, help="how often each task runs in each condition")
    p.add_argument("--only", nargs="*", help="task ids, for example T01 L02")
    a = p.parse_args()
    run_set(a.set, list(conditions), {"model": a.model, "effort": a.effort, "seed": a.seed}, a.repeats, a.only)


if __name__ == "__main__":
    main()
