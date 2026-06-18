"""
模块入口
使用: python -m contract_reviewer <template> <review> [options]
"""

import sys
from .cli import main

if __name__ == "__main__":
    sys.exit(main())
