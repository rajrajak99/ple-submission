#!/usr/bin/env python3
"""Entrypoint that serves `harness.solve` over the PLE Serve Protocol v1 on `$PORT`."""

import harness
import taskbridge

if __name__ == "__main__":
  taskbridge.run(harness.solve)
