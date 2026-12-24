"""Score the blind ratings of a golden run per selection method (no provider call).

Usage: golden_ratings.py RUN_DIR ratings.csv
"""

import argparse
import json
from pathlib import Path

from app.golden.ratings import score_run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run folder holding review_mapping.json")
    parser.add_argument("ratings", type=Path, help="ratings.csv exported by the review page")
    args = parser.parse_args()
    result = score_run(args.run, args.ratings)
    print(json.dumps(result, indent=1, ensure_ascii=False))
    for name, v in result["variants"].items():
        print(f"{name}: {v['publishable']}/{v['rated']} publishable"
              f" · first sentence {v['first_sentence_share']} · hook {v['hook_mean']}")
    if result["rated"] < result["clips"]:
        print(f"{result['clips'] - result['rated']} clips not rated yet")
