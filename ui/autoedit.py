"""旧启动命令保留兼容；所有启动方式使用同一个主窗口。"""
from app_main import main

if __name__ == "__main__":
    raise SystemExit(main())
