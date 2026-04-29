"""
小红书爬虫主程序
模拟真实用户浏览行为，按关键词搜索并抓取笔记内容
"""

import json
import os
import re
import sys
import time
import random
import urllib.request
from pathlib import Path
from datetime import datetime

from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

import config
from human_sim import (
    random_sleep,
    human_type,
    human_scroll,
    human_mouse_move,
    random_browse_behavior,
)


# ========== 工具函数 ==========

def ensure_dir(path):
    """确保目录存在"""
    Path(path).mkdir(parents=True, exist_ok=True)


def save_session(context):
    """保存浏览器会话状态（cookies + localStorage）"""
    ensure_dir(config.SESSION_DIR)
    state_path = os.path.join(config.SESSION_DIR, "state.json")
    context.storage_state(path=state_path)
    print(f"[+] 会话已保存到 {state_path}")


def load_session_path():
    """返回会话文件路径（如存在）"""
    state_path = os.path.join(config.SESSION_DIR, "state.json")
    if os.path.exists(state_path):
        return state_path
    return None


def download_image(url, save_path):
    """下载图片到本地"""
    try:
        # 清理 URL 中的查询参数，获取更清晰的图片
        clean_url = url.split("?")[0] if "imageView" not in url else url
        headers = {
            "User-Agent": config.USER_AGENT,
            "Referer": "https://www.xiaohongshu.com/",
        }
        req = urllib.request.Request(clean_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
            with open(save_path, "wb") as f:
                f.write(response.read())
        print(f"  [+] 图片已保存: {save_path}")
        return True
    except Exception as e:
        print(f"  [-] 图片下载失败 {url}: {e}")
        return False


def sanitize_filename(name, max_length=50):
    """清理文件名中的非法字符"""
    name = re.sub(r'[\\/:*?"<>|\n\r\t]', "_", name)
    return name[:max_length].strip("_. ")


def extract_note_id(url):
    """从 URL 中提取笔记 ID"""
    parts = url.rstrip("/").split("?")[0].split("/")
    return parts[-1] if parts else url


# ========== 爬取历史记录（去重）==========

HISTORY_FILE = os.path.join(config.OUTPUT_DIR, "crawled_history.json")


def load_crawled_history():
    """加载已爬取的笔记 ID 集合"""
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            ids = set(data.get("crawled_ids", []))
            print(f"[+] 已加载历史记录，共 {len(ids)} 条已爬笔记")
            return ids
        except Exception as e:
            print(f"[-] 读取历史记录失败: {e}")
    return set()


def save_crawled_id(note_id, title=""):
    """将一条笔记 ID 追加到历史记录"""
    ensure_dir(config.OUTPUT_DIR)
    # 读取现有记录
    data = {"crawled_ids": [], "details": []}
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except:
            pass

    if note_id not in data["crawled_ids"]:
        data["crawled_ids"].append(note_id)
        data["details"].append({
            "id": note_id,
            "title": title,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


# ========== 反检测处理 ==========

def _wait_until_gone(page, selector, timeout=120):
    """等待某个元素消失（用户在浏览器中手动处理后）"""
    start = time.time()
    while time.time() - start < timeout:
        try:
            if page.locator(selector).count() == 0:
                print("  [+] 已处理完成")
                return True
        except:
            return True
        time.sleep(2)
    print(f"  [-] 等待超时 ({timeout}s)")
    return False


def _wait_for_login_complete(page, timeout=300):
    """自动轮询等待用户在浏览器中完成登录"""
    start = time.time()
    while time.time() - start < timeout:
        # 检查登录弹窗是否消失
        login_gone = True
        for sel in ['[class*="login-modal"]', '[class*="login-container"]']:
            try:
                if page.locator(sel).count() > 0:
                    login_gone = False
                    break
            except:
                pass

        # 检查 cookie 是否有登录标志
        cookies = page.context.cookies()
        has_session = any(
            c.get("name") in ("web_session", "customer-sso-sid")
            for c in cookies
        )

        if login_gone and has_session:
            print("  [+] 登录完成！")
            return True

        time.sleep(3)

    print("  [-] 等待登录超时")
    return False


def check_and_handle_popup(page):
    """
    检测并处理小红书弹出的各种异常弹窗：
    - "该笔记已不存在" / "笔记不见了" → 可能是反爬检测
    - 验证码弹窗
    - 登录弹窗
    返回 True 表示遇到了问题，需要跳过当前笔记
    """
    try:
        # 检查"笔记不见了"类型的弹窗
        gone_selectors = [
            'text="该笔记已不存在"',
            'text="笔记已被删除"',
            'text="内容已不存在"',
            'text="该页面无法访问"',
            'text="操作太频繁"',
        ]
        for sel in gone_selectors:
            if page.locator(sel).count() > 0:
                print(f"  [!] 检测到弹窗: {sel}")
                # 尝试关闭弹窗
                close_btns = page.locator(
                    'button:has-text("确定"), button:has-text("知道了"), '
                    '.close-btn, [class*="close"], [aria-label="关闭"]'
                )
                if close_btns.count() > 0:
                    close_btns.first.click()
                    random_sleep(1, 2)
                return True

        # 检查是否出现滑块验证码
        captcha_selectors = [
            '[class*="captcha"]',
            '[class*="verify"]',
            '[id*="captcha"]',
            'text="请完成验证"',
        ]
        for sel in captcha_selectors:
            if page.locator(sel).count() > 0:
                print("  [!] 检测到验证码！请在浏览器中手动完成验证...")
                # 自动等待验证码消失（用户在浏览器窗口中操作）
                _wait_until_gone(page, sel, timeout=120)
                random_sleep(2, 3)
                return False  # 用户手动处理后继续

        # 检查是否弹出登录框
        login_selectors = [
            '[class*="login-modal"]',
            '[class*="login-container"]',
            'text="登录后查看更多"',
        ]
        for sel in login_selectors:
            if page.locator(sel).count() > 0:
                print("  [!] 需要登录！请在浏览器中手动登录...")
                print("      (在浏览器窗口中操作，程序会自动检测登录完成)")
                _wait_for_login_complete(page)
                save_session(page.context)
                return False

    except Exception as e:
        print(f"  [!] 弹窗检测异常: {e}")

    return False


def anti_detection_pause(note_index):
    """
    根据爬取进度动态调整休息时间
    每隔几条笔记加一次长休息，模拟人类浏览疲劳
    """
    if note_index > 0 and note_index % 5 == 0:
        pause_time = random.uniform(30, 60)
        print(f"\n[~] 已爬取 {note_index} 条，休息 {pause_time:.0f} 秒模拟真人行为...")
        time.sleep(pause_time)
    elif note_index > 0 and note_index % 3 == 0:
        pause_time = random.uniform(10, 20)
        print(f"[~] 短暂休息 {pause_time:.0f} 秒...")
        time.sleep(pause_time)


# ========== 核心爬取逻辑 ==========

def wait_for_login(page, context):
    """
    等待用户手动登录小红书
    """
    print("\n" + "=" * 60)
    print("请在浏览器中登录小红书")
    print("支持扫码登录 / 手机号登录 / 密码登录")
    print("登录成功后，程序会自动继续")
    print("=" * 60 + "\n")

    # 打开登录页
    page.goto("https://www.xiaohongshu.com/", wait_until="domcontentloaded")
    random_sleep(3, 5)

    # 等待用户完成登录（检测到用户头像或个人信息元素表示登录成功）
    max_wait = 300  # 最多等5分钟
    start = time.time()
    while time.time() - start < max_wait:
        # 多种登录成功的判断标志
        logged_in_selectors = [
            '[class*="user-avatar"]',
            '[class*="avatar"]',
            '[class*="sidebar-avatar"]',
            'a[href*="/user/profile"]',
        ]
        for sel in logged_in_selectors:
            try:
                if page.locator(sel).count() > 0:
                    print("[+] 检测到登录成功！")
                    random_sleep(2, 3)
                    save_session(context)
                    return True
            except:
                pass

        # 也检查 cookie 中是否有登录标志
        cookies = context.cookies()
        for cookie in cookies:
            if cookie.get("name") in ("web_session", "xsec_token", "customer-sso-sid"):
                print("[+] 通过 cookie 检测到登录成功！")
                random_sleep(2, 3)
                save_session(context)
                return True

        time.sleep(2)

    print("[-] 等待登录超时，请重新运行程序")
    return False


def search_notes(page, keyword):
    """
    在小红书搜索关键词并返回搜索结果页面
    """
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={keyword}&source=web_search_result_notes"
    print(f"\n[*] 搜索: {keyword}")

    # 先随机浏览一下首页
    random_browse_behavior(page)
    random_sleep(*config.ACTION_DELAY)

    page.goto(search_url, wait_until="domcontentloaded")
    random_sleep(*config.PAGE_LOAD_WAIT)

    # 检查是否出现异常
    if check_and_handle_popup(page):
        print("[-] 搜索页面出现异常，等待后重试...")
        random_sleep(10, 20)
        page.goto(search_url, wait_until="domcontentloaded")
        random_sleep(*config.PAGE_LOAD_WAIT)

    # 等待搜索结果加载
    try:
        page.wait_for_selector(
            '[class*="note-item"], [class*="search-result"], section.note-item',
            timeout=15000,
        )
    except PwTimeout:
        print("[-] 搜索结果加载超时，尝试滚动触发加载...")
        human_scroll(page, "down", 300)
        random_sleep(3, 5)

    return page


def collect_note_links(page, max_count=1, crawled_ids=None):
    """
    从搜索结果页收集笔记链接（跳过已爬取的）
    """
    if crawled_ids is None:
        crawled_ids = set()
    links = []
    seen_ids = set()

    # 滚动几次加载更多结果
    for scroll_round in range(5):
        # 查找所有笔记卡片的链接
        selectors = [
            'a[href*="/search_result/"]',
            'a[href*="/explore/"]',
            'section.note-item a',
            '[class*="note-item"] a[href*="/"]',
            'div[class*="feeds-container"] a[href*="/"]',
        ]

        for sel in selectors:
            try:
                elements = page.locator(sel).all()
                for elem in elements:
                    href = elem.get_attribute("href")
                    if not href:
                        continue
                    if href.startswith("/"):
                        href = "https://www.xiaohongshu.com" + href
                    if "/search_result/" not in href and "/explore/" not in href:
                        continue
                    note_id = extract_note_id(href)
                    if note_id in seen_ids:
                        continue
                    seen_ids.add(note_id)
                    if note_id in crawled_ids:
                        print(f"  [~] 跳过已爬取的笔记: {note_id}")
                        continue
                    links.append(href)
                    if len(links) >= max_count:
                        return links
            except:
                continue

        if len(links) >= max_count:
            break

        human_scroll(page, "down", random.randint(300, 600))
        random_sleep(*config.SCROLL_DELAY)

    return links


def extract_note_detail(page, note_url, note_index):
    """
    打开一条笔记，提取详细内容：标题、正文、图片、评论
    """
    print(f"\n[*] 正在打开笔记 #{note_index + 1}: {note_url}")

    # 模拟从搜索结果页点击进入
    random_sleep(*config.ACTION_DELAY)
    page.goto(note_url, wait_until="domcontentloaded")
    random_sleep(*config.PAGE_LOAD_WAIT)

    # 检查弹窗异常
    if check_and_handle_popup(page):
        print(f"  [-] 笔记 #{note_index + 1} 无法访问，可能已被删除或触发反爬")
        # 遇到"笔记不见了"时的策略：长时间休息后继续
        pause = random.uniform(15, 30)
        print(f"  [~] 触发保护机制，休息 {pause:.0f} 秒...")
        time.sleep(pause)
        return None

    note_data = {
        "url": note_url,
        "city": config.CITY,
        "crawl_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "title": "",
        "publish_time": "",
        "content": "",
        "author": "",
        "likes": "",
        "collects": "",
        "comments_count": "",
        "images": [],
        "comments": [],
    }

    # === 提取标题 ===
    title_selectors = [
        '#detail-title',
        '[class*="title"]',
        'div.title',
        'h1',
    ]
    for sel in title_selectors:
        try:
            elem = page.locator(sel).first
            if elem.count() > 0:
                text = elem.inner_text().strip()
                if text and len(text) > 2:
                    note_data["title"] = text
                    break
        except:
            continue

    print(f"  标题: {note_data['title'][:50]}...")

    # === 提取正文内容 ===
    content_selectors = [
        '#detail-desc',
        '[class*="desc"]',
        '[class*="content"]',
        'div.note-text',
        'article',
    ]
    for sel in content_selectors:
        try:
            elem = page.locator(sel).first
            if elem.count() > 0:
                text = elem.inner_text().strip()
                if text and len(text) > 10:
                    note_data["content"] = text
                    break
        except:
            continue

    # === 提取作者 ===
    author_selectors = [
        '[class*="author"] [class*="name"]',
        '[class*="user-name"]',
        '[class*="username"]',
        'a[class*="name"]',
    ]
    for sel in author_selectors:
        try:
            elem = page.locator(sel).first
            if elem.count() > 0:
                note_data["author"] = elem.inner_text().strip()
                break
        except:
            continue

    # === 提取发布时间 ===
    time_selectors = [
        '[class*="date"]',
        '[class*="time"]',
        '[class*="publish"]',
        'span.date',
        'time',
    ]
    for sel in time_selectors:
        try:
            elem = page.locator(sel).first
            if elem.count() > 0:
                time_text = elem.inner_text().strip()
                if time_text and any(k in time_text for k in [
                    "编辑", "发布", "-", "/", "年", "月", "天前",
                    "小时前", "分钟前", "刚刚", "昨天",
                ]):
                    note_data["publish_time"] = time_text
                    break
        except:
            continue

    if not note_data["publish_time"]:
        try:
            html = page.content()
            date_patterns = [
                r'(\d{4}[-/]\d{1,2}[-/]\d{1,2})',
                r'(编辑于\s*\S+)',
                r'(\d+\s*(?:天|小时|分钟)前)',
            ]
            for pat in date_patterns:
                m = re.search(pat, html)
                if m:
                    note_data["publish_time"] = m.group(1)
                    break
        except:
            pass

    print(f"  发布时间: {note_data['publish_time'] or '未获取到'}")

    # === 提取互动数据 ===
    try:
        # 点赞
        like_elem = page.locator('[class*="like"] [class*="count"], [class*="like-count"]').first
        if like_elem.count() > 0:
            note_data["likes"] = like_elem.inner_text().strip()
    except:
        pass

    try:
        # 收藏
        collect_elem = page.locator('[class*="collect"] [class*="count"], [class*="collect-count"]').first
        if collect_elem.count() > 0:
            note_data["collects"] = collect_elem.inner_text().strip()
    except:
        pass

    # === 提取图片 ===
    random_sleep(1, 2)
    image_selectors = [
        '[class*="slide"] img',
        '[class*="carousel"] img',
        '[class*="swiper"] img',
        '[class*="note-image"] img',
        '.note-detail img[src*="xhscdn"]',
        'img[src*="sns-webpic"]',
        'img[src*="ci.xiaohongshu.com"]',
    ]

    image_urls = set()
    for sel in image_selectors:
        try:
            imgs = page.locator(sel).all()
            for img in imgs:
                src = img.get_attribute("src") or ""
                # 也检查 data-src 等懒加载属性
                if not src or "data:image" in src:
                    src = img.get_attribute("data-src") or img.get_attribute("data-original") or ""
                if src and ("xhscdn" in src or "xiaohongshu" in src or "sns-webpic" in src):
                    # 尝试获取高清版本
                    clean_src = src.split("?")[0]
                    image_urls.add(clean_src)
        except:
            continue

    # 如果上面没找到，尝试从当前页面所有 img 中筛选
    if not image_urls:
        try:
            all_imgs = page.locator("img").all()
            for img in all_imgs:
                src = img.get_attribute("src") or ""
                if src and ("xhscdn" in src or "xiaohongshu" in src or "sns-webpic" in src):
                    if "avatar" not in src and "emoji" not in src:
                        image_urls.add(src.split("?")[0])
        except:
            pass

    note_data["images"] = list(image_urls)
    print(f"  找到 {len(image_urls)} 张图片")

    # === 提取评论 ===
    random_sleep(1, 2)
    comments = extract_comments(page)
    note_data["comments"] = comments
    note_data["comments_count"] = str(len(comments))
    print(f"  找到 {len(comments)} 条评论")

    return note_data


def extract_comments(page, max_comments=20):
    """
    提取笔记评论（滚动加载更多）
    """
    comments = []

    # 先滚动到评论区
    human_scroll(page, "down", random.randint(400, 800))
    random_sleep(*config.COMMENT_SCROLL_DELAY)

    comment_selectors = [
        '[class*="comment-item"]',
        '[class*="comment-inner"]',
        '[class*="commentItem"]',
        'div[class*="comment"] div[class*="content"]',
    ]

    # 尝试多次滚动加载评论
    for scroll_round in range(3):
        for sel in comment_selectors:
            try:
                items = page.locator(sel).all()
                for item in items:
                    try:
                        # 评论用户名
                        user_name = ""
                        user_sel = item.locator('[class*="name"], [class*="user"], a[class*="author"]').first
                        if user_sel.count() > 0:
                            user_name = user_sel.inner_text().strip()

                        # 评论内容
                        content = ""
                        content_sel = item.locator('[class*="content"], [class*="text"], p').first
                        if content_sel.count() > 0:
                            content = content_sel.inner_text().strip()

                        # 评论时间
                        comment_time = ""
                        for ts in ['[class*="date"]', '[class*="time"]', 'span[class*="date"]', 'time']:
                            try:
                                t_elem = item.locator(ts).first
                                if t_elem.count() > 0:
                                    t_text = t_elem.inner_text().strip()
                                    if t_text:
                                        comment_time = t_text
                                        break
                            except:
                                continue

                        if content and content not in [c.get("content", "") for c in comments]:
                            comments.append({
                                "user": user_name,
                                "content": content,
                                "time": comment_time,
                            })

                        if len(comments) >= max_comments:
                            return comments
                    except:
                        continue
            except:
                continue

        if len(comments) >= max_comments:
            break

        # 继续滚动加载更多评论
        human_scroll(page, "down", random.randint(300, 500))
        random_sleep(*config.COMMENT_SCROLL_DELAY)

    return comments


def save_note(note_data, note_index):
    """
    保存一条笔记的所有数据到本地
    """
    if not note_data:
        return

    # 创建笔记目录（包含城市名）
    city = note_data.get("city", "")
    title_safe = sanitize_filename(note_data.get("title", "untitled"))
    note_dir = os.path.join(
        config.OUTPUT_DIR,
        f"{city}_{note_index + 1:03d}_{title_safe}"
    )
    ensure_dir(note_dir)

    # 保存 JSON 数据
    json_path = os.path.join(note_dir, "note_data.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(note_data, f, ensure_ascii=False, indent=2)
    print(f"  [+] 数据已保存: {json_path}")

    # 保存纯文本内容（方便阅读）
    txt_path = os.path.join(note_dir, "content.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"城市: {note_data.get('city', '')}\n")
        f.write(f"标题: {note_data.get('title', '')}\n")
        f.write(f"作者: {note_data.get('author', '')}\n")
        f.write(f"发布时间: {note_data.get('publish_time', '')}\n")
        f.write(f"链接: {note_data.get('url', '')}\n")
        f.write(f"点赞: {note_data.get('likes', '')}\n")
        f.write(f"收藏: {note_data.get('collects', '')}\n")
        f.write(f"爬取时间: {note_data.get('crawl_time', '')}\n")
        f.write(f"\n{'='*50}\n\n")
        f.write(note_data.get("content", ""))
        f.write(f"\n\n{'='*50}\n评论 ({len(note_data.get('comments', []))} 条):\n{'='*50}\n\n")
        for i, comment in enumerate(note_data.get("comments", []), 1):
            c_time = comment.get('time', '')
            c_time_str = f" ({c_time})" if c_time else ""
            f.write(f"{i}. [{comment.get('user', '匿名')}]{c_time_str}: {comment.get('content', '')}\n\n")

    print(f"  [+] 文本已保存: {txt_path}")

    # 下载图片
    images_dir = os.path.join(note_dir, "images")
    ensure_dir(images_dir)
    for i, img_url in enumerate(note_data.get("images", [])):
        ext = ".jpg"
        if ".png" in img_url:
            ext = ".png"
        elif ".webp" in img_url:
            ext = ".webp"
        img_path = os.path.join(images_dir, f"image_{i + 1:02d}{ext}")
        download_image(img_url, img_path)
        random_sleep(0.5, 1.5)  # 图片下载间也做延迟

    return note_dir


# ========== 主入口 ==========

def main():
    print("=" * 60)
    print("  小红书笔记爬虫（人类模拟版）")
    print(f"  搜索城市: {config.CITY}")
    print(f"  关键词: {config.KEYWORDS}")
    print(f"  计划爬取: {config.MAX_NOTES} 条笔记")
    print("=" * 60)

    with sync_playwright() as p:
        # 准备浏览器启动参数
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
        ]

        browser = p.chromium.launch(
            headless=config.HEADLESS,
            args=launch_args,
        )

        # 尝试加载已保存的会话
        session_path = load_session_path()
        context_kwargs = {
            "viewport": {"width": config.VIEWPORT_WIDTH, "height": config.VIEWPORT_HEIGHT},
            "user_agent": config.USER_AGENT,
            "locale": "zh-CN",
            "timezone_id": "Asia/Shanghai",
        }

        if session_path:
            print(f"[+] 发现已保存的会话，正在恢复...")
            context_kwargs["storage_state"] = session_path

        context = browser.new_context(**context_kwargs)

        # 注入反检测脚本
        context.add_init_script("""
            // 隐藏 webdriver 标志
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            // 修改 plugins 长度
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5],
            });
            // 修改 languages
            Object.defineProperty(navigator, 'languages', {
                get: () => ['zh-CN', 'zh', 'en'],
            });
            // Chrome 特征
            window.chrome = { runtime: {} };
        """)

        page = context.new_page()

        # 检查是否已登录
        page.goto("https://www.xiaohongshu.com/", wait_until="domcontentloaded")
        random_sleep(3, 5)

        # 验证登录状态
        is_logged_in = False
        cookies = context.cookies()
        for cookie in cookies:
            if cookie.get("name") in ("web_session", "customer-sso-sid"):
                is_logged_in = True
                break

        if not is_logged_in:
            print("[*] 未检测到登录状态，需要登录...")
            if not wait_for_login(page, context):
                browser.close()
                return
        else:
            print("[+] 已恢复登录状态，无需重新登录")

        # 随机浏览首页一会儿，模拟正常用户
        print("[*] 模拟浏览首页...")
        random_browse_behavior(page)
        random_sleep(2, 4)

        # 开始搜索和爬取
        crawled_ids = load_crawled_history()
        all_notes = []
        note_count = 0

        for keyword_base in config.KEYWORDS:
            if note_count >= config.MAX_NOTES:
                break

            # 拼接完整搜索词
            full_keyword = f"{config.CITY} {keyword_base}"

            # 搜索
            search_notes(page, full_keyword)

            # 收集笔记链接（传入已爬 ID，自动跳过）
            remaining = config.MAX_NOTES - note_count
            links = collect_note_links(page, max_count=remaining, crawled_ids=crawled_ids)

            if not links:
                print(f"  [-] 未找到新的搜索结果，尝试其他关键词...")
                continue

            print(f"  [+] 找到 {len(links)} 条新笔记链接")

            # 逐条爬取
            for link in links:
                if note_count >= config.MAX_NOTES:
                    break

                # 反检测休息
                anti_detection_pause(note_count)

                # 笔记间的随机延迟
                if note_count > 0:
                    random_sleep(*config.BETWEEN_NOTES_DELAY)

                # 提取详情
                note_data = extract_note_detail(page, link, note_count)

                if note_data:
                    # 保存
                    save_dir = save_note(note_data, note_count)
                    all_notes.append(note_data)
                    note_count += 1

                    # 记录到历史，防止下次重复爬取
                    nid = extract_note_id(link)
                    crawled_ids.add(nid)
                    save_crawled_id(nid, note_data.get("title", ""))

                    print(f"\n[+] 已完成 {note_count}/{config.MAX_NOTES} 条笔记")

                    # 保存会话（每次爬取后更新，保持登录状态新鲜）
                    save_session(context)

                    # 返回搜索页（模拟用户按返回键）
                    random_sleep(*config.ACTION_DELAY)
                    page.go_back()
                    random_sleep(*config.PAGE_LOAD_WAIT)
                else:
                    print(f"  [-] 笔记提取失败，跳过")

        # 最终保存会话
        save_session(context)

        print(f"\n{'='*60}")
        print(f"  爬取完成！共获取 {len(all_notes)} 条笔记")
        print(f"  数据保存在: {os.path.abspath(config.OUTPUT_DIR)}")
        print(f"  浏览器保持打开，登录状态已保存")
        print(f"{'='*60}")

        # 不关闭浏览器，保持登录状态，等待用户手动关闭
        print("\n[*] 浏览器保持运行中，你可以继续在浏览器中浏览...")
        print("[*] 程序将在后台保持连接，Ctrl+C 退出\n")
        try:
            while True:
                time.sleep(30)
                # 定期保存会话保持新鲜
                try:
                    save_session(context)
                except:
                    break
        except KeyboardInterrupt:
            print("\n[*] 正在退出...")
            save_session(context)
            browser.close()


if __name__ == "__main__":
    main()
