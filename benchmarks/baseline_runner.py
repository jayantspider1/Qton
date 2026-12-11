"""Only the baseline: KIRO WITHOUT lessons. Same options as run_benchmark.py (which runs both, in mixed order)."""
from run_benchmark import main
from runner import OFF

if __name__ == "__main__":
    main([OFF])
