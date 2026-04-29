"""
人类行为模拟工具模块
用于模拟真实用户操作，降低被检测风险
"""

import random
import time
import math


def random_sleep(min_sec, max_sec):
    """随机等待一段时间"""
    delay = random.uniform(min_sec, max_sec)
    time.sleep(delay)
    return delay


def human_type(page, selector, text, typing_delay=(80, 200)):
    """
    模拟人类打字：逐字输入，每个字符之间有随机间隔
    """
    element = page.locator(selector)
    element.click()
    random_sleep(0.3, 0.8)

    for char in text:
        element.type(char, delay=random.randint(*typing_delay))
        # 偶尔停顿一下，模拟思考
        if random.random() < 0.1:
            random_sleep(0.3, 1.0)


def human_scroll(page, direction="down", distance=None):
    """
    模拟人类滚动：不均匀的滚动距离和速度
    """
    if distance is None:
        distance = random.randint(200, 600)

    if direction == "up":
        distance = -distance

    # 分多次小滚动完成
    steps = random.randint(3, 8)
    step_distance = distance / steps

    for i in range(steps):
        actual_step = step_distance + random.uniform(-20, 20)
        page.mouse.wheel(0, actual_step)
        time.sleep(random.uniform(0.05, 0.15))


def human_mouse_move(page, target_x, target_y):
    """
    模拟人类鼠标移动：贝塞尔曲线轨迹，非直线移动
    """
    # 获取当前视口中的一个随机起始点
    start_x = random.randint(100, 800)
    start_y = random.randint(100, 500)

    # 生成贝塞尔曲线路径点
    points = _bezier_curve(start_x, start_y, target_x, target_y)

    for px, py in points:
        page.mouse.move(px, py)
        time.sleep(random.uniform(0.005, 0.02))


def _bezier_curve(x1, y1, x2, y2, num_points=20):
    """生成二次贝塞尔曲线的路径点"""
    # 随机控制点，让轨迹有弧度
    cx = (x1 + x2) / 2 + random.randint(-100, 100)
    cy = (y1 + y2) / 2 + random.randint(-100, 100)

    points = []
    for i in range(num_points + 1):
        t = i / num_points
        # 二次贝塞尔曲线公式
        bx = (1 - t) ** 2 * x1 + 2 * (1 - t) * t * cx + t ** 2 * x2
        by = (1 - t) ** 2 * y1 + 2 * (1 - t) * t * cy + t ** 2 * y2
        # 加入微小抖动
        bx += random.uniform(-2, 2)
        by += random.uniform(-2, 2)
        points.append((int(bx), int(by)))

    return points


def random_browse_behavior(page):
    """
    随机执行一些浏览行为，模拟真实用户
    比如随机滚动、移动鼠标、短暂停留等
    """
    actions = [
        lambda: human_scroll(page, "down", random.randint(100, 300)),
        lambda: human_scroll(page, "up", random.randint(50, 150)),
        lambda: human_mouse_move(page, random.randint(200, 1000), random.randint(100, 600)),
        lambda: random_sleep(1, 3),
    ]

    # 随机执行 1-3 个动作
    for _ in range(random.randint(1, 3)):
        random.choice(actions)()
        random_sleep(0.3, 1.0)
