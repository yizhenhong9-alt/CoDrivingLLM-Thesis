"""M37 retain verified M36 seed0 and run seeds1..19."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validation.run_exact_memory_batch import main

if __name__ == '__main__':
    main(experiment='M37')
