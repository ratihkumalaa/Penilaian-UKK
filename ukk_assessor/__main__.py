"""Entry point: python -m ukk_assessor [command] [options]

Shortcuts:
  python -m ukk_assessor            → start dashboard on port 8787
  python -m ukk_assessor serve      → start dashboard on port 8787
  python -m ukk_assessor serve 9000 → start dashboard on port 9000
"""

import sys
from .cli import main

if __name__ == "__main__":
    # Allow: python -m ukk_assessor
    # Allow: python -m ukk_assessor serve
    # Allow: python -m ukk_assessor serve --port 9000
    args = sys.argv[1:]
    if not args or args[0] not in ("serve", "assess", "export", "build_sample"):
        # Default action = serve
        sys.argv.insert(1, "serve")
    main()
