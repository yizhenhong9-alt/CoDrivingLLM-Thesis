"""M35 fresh label-JSON / exact memory-on sequence, seeds 0 through 19."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validation.run_exact_memory_batch import main

if __name__ == '__main__':
    main(experiment='M35')
