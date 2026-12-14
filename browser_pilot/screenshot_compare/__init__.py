"""使用持久化 Playwright 会话保存并比较网页截图。"""

from .command import DEFAULT_VIEWPORT, capture_screenshot, compare_screenshots, compare_urls

__all__ = ["DEFAULT_VIEWPORT", "capture_screenshot", "compare_screenshots", "compare_urls"]
