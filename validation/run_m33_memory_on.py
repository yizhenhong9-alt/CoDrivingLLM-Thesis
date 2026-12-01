"""M33 user-selected new seed0..19 series after M32 prompt/distance fixes."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from validation.run_exact_memory_batch import main

if __name__ == '__main__':
    main(experiment='M33')
