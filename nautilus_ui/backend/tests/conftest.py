# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Pytest configuration for test setup."""

import sys
from pathlib import Path

# Add nautilus_trader to Python path before any imports
nautilus_root = Path(__file__).parent.parent.parent
if str(nautilus_root) not in sys.path:
    sys.path.insert(0, str(nautilus_root))
