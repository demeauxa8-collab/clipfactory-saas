"""Make playbooks/validate.py and render_docs.py importable from the tests."""
from __future__ import annotations

import sys
from pathlib import Path

PLAYBOOKS = Path(__file__).resolve().parents[1]
if str(PLAYBOOKS) not in sys.path:
    sys.path.insert(0, str(PLAYBOOKS))
