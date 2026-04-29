"""
小红书爬虫配置文件
请根据自己的需求修改以下配置
"""

# ============ 搜索配置 ============
# 城市名称
CITY = "广州"

# 搜索关键词（会与城市拼接，如 "北京 装修报价清单"）
KEYWORDS = [
    "全屋装修报价单",
    # 可以添加更多关键词
    # "装修全包价格",
    # "装修半包费用",
]

# 本次爬取的笔记数量
MAX_NOTES = 2

# ============ 节奏控制（秒）============
# 模拟人类操作的随机延迟范围
SCROLL_DELAY = (2, 5)          # 滚动间隔
PAGE_LOAD_WAIT = (3, 6)        # 页面加载等待
ACTION_DELAY = (1, 3)          # 通用操作延迟（点击、输入等）
TYPING_DELAY = (80, 200)       # 逐字输入延迟（毫秒）
BETWEEN_NOTES_DELAY = (5, 15)  # 两条笔记之间的间隔
COMMENT_SCROLL_DELAY = (2, 4)  # 评论区滚动间隔

# ============ 路径配置 ============
# 浏览器会话缓存路径
SESSION_DIR = "browser_session"

# 爬取结果存储路径
OUTPUT_DIR = "output"

# ============ 浏览器配置 ============
# 是否使用无头模式（False = 显示浏览器窗口，方便首次登录和调试）
HEADLESS = False

# 浏览器视口大小（模拟普通用户的屏幕）
VIEWPORT_WIDTH = 1366
VIEWPORT_HEIGHT = 768

# User-Agent（模拟 Mac Chrome）
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
