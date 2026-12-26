"""Rebuild every Karvan diagram SVG (run from docs/diagrams/src).

    python generate.py            # all four
    python generate.py architecture observability

Then export the 2x PNGs with Chrome via Playwright:
    python render.py --check
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIAGRAMS = HERE.parent
sys.path.insert(0, str(HERE))

import architecture  # noqa: E402
import checkout_sequence  # noqa: E402
import data_model  # noqa: E402
import observability  # noqa: E402

BUILDERS = {
    "architecture": (architecture, "architecture.svg"),
    "observability": (observability, "observability.svg"),
    "data-model": (data_model, "data-model.svg"),
    "checkout-sequence": (checkout_sequence, "checkout-sequence.svg"),
}


def main(argv: list[str]) -> int:
    names = argv or list(BUILDERS)
    for name in names:
        if name not in BUILDERS:
            print(f"unknown diagram: {name} (choose from {', '.join(BUILDERS)})", file=sys.stderr)
            return 2
        module, filename = BUILDERS[name]
        out = DIAGRAMS / filename
        out.write_text(module.build(), encoding="utf-8")
        print(f"wrote {out.name} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
