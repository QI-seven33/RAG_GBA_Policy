"""测试入口与BACK/main.py一致：Windows的Psycopg异步连接需要Selector循环。"""
import asyncio
import sys


def pytest_asyncio_loop_factories():
    # 使用当前已安装pytest-asyncio提供的循环工厂hook；不修改全局事件循环策略。
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}
