# -*- coding: utf-8 -*-
"""兼容启动器：`python server.py` 等价于 `devstats-mcp`。"""
from devstats_mcp.server import *  # noqa: F401,F403
from devstats_mcp.server import main, mcp  # noqa: F401

if __name__ == "__main__":
    main()
