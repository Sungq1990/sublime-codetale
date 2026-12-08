"""
CodeTale — Sublime Text 4 小说阅读插件（移植自 IntelliJ IDEA 版 CodeTale）

功能：
- 状态栏显示小说正文（跟随活动视图，切换文件不丢失）
- 章节解析 / 按字数分页 / 跨章节连续翻页
- 老板键、章节 Quick Panel（模糊搜索）、页码跳转
- 阅读进度持久化，启动自动恢复
- F1 快捷键速查

配置（命令面板「CodeTale: 打开设置」）：
    novel_path         小说 txt 路径
    chars_per_page     每页字数，默认 60
    show_on_startup    启动是否直接显示，默认 false
    show_progress      状态栏显示进度百分比，默认 true

快捷键（在 Default (平台).sublime-keymap 或 User keymap 中随意改）：
    alt+pagedown 下一页   alt+pageup 上一页   alt+b 老板键
    alt+c 章节列表        alt+g 页码跳转      f1 快捷键速查
"""

import json
import os
import re

import sublime
import sublime_plugin

SETTINGS_NAME = "CodeTale.sublime-settings"
STATUS_KEY = "codetale"
PROGRESS_FILE_NAME = "codetale_progress.json"
VERSION = "1.8.0"
DEFAULT_CHARS_PER_PAGE = 60


# ---------------------------------------------------------------------------
# 章节识别（移植自 IDEA 版 SettingFactory.loadNovelWithPagination 的正则）
# ---------------------------------------------------------------------------
CHAPTER_PATTERN = re.compile(
    r"^(?:"
    r"第[0-9一二三四五六七八九十百千万零两〇]+[章回卷篇节].*"  # 第xx章/回/卷/篇/节
    r"|0*\d{1,4}[、.：:]?\s*[^。]{0,30}"                       # 纯数字开头
    r"|[【\[]?0*\d{1,4}[】\]]?\s*[^。]{0,30}"                  # 中括号数字
    r"|(?:chapter|vol|episode)\s*\d+.*"                        # 英文章节
    r"|(?:(?:序章|楔子|引子|前言|后记|番外|终章).*)"            # 特殊章节
    r")$",
    re.IGNORECASE,
)


class Chapter:
    __slots__ = ("title", "start", "end")

    def __init__(self, title, start, end):
        self.title = title
        self.start = start  # 正文起始行（0 基，含）
        self.end = end      # 正文结束行（0 基，不含）


# ---------------------------------------------------------------------------
# 纯逻辑函数（不依赖 Sublime API，便于单独测试）
# ---------------------------------------------------------------------------
def detect_and_decode(raw):
    """BOM + 解码回退链检测编码（替代 juniversalchardet）。返回 (text, charset)。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        charset = "utf-8-sig"
    elif raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        charset = "utf-16"
    else:
        charset = None
        for enc in ("utf-8", "gb18030", "big5"):
            try:
                raw.decode(enc)
                charset = enc
                break
            except UnicodeDecodeError:
                continue
        if charset is None:
            charset = "gb18030"
    try:
        return raw.decode(charset), charset
    except UnicodeDecodeError:
        return raw.decode("gb18030", "replace"), "gb18030"


def parse_chapters(lines):
    """按章节标题行切分，返回 Chapter 列表；无匹配时整本作为「全文」一章。"""
    chapters = []
    current_title = None
    current_start = 0
    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue
        if CHAPTER_PATTERN.match(line):
            if current_title is not None:
                chapters.append(Chapter(current_title, current_start, i))
            current_title = line
            current_start = i + 1
    if current_title is not None:
        chapters.append(Chapter(current_title, current_start, len(lines)))
    if not chapters:
        chapters.append(Chapter("全文", 0, len(lines)))
    return chapters


def paginate(content, chars_per_page, chapter_title):
    """按字数分页（对齐 IDEA 版 NovelService.paginate）：页首拼「章节名---」。"""
    pages = []
    buf = []
    length = 0
    if chapter_title:
        prefix = chapter_title + "---"
        buf.append(prefix)
        length = len(prefix)
    for raw_line in content.split("\n"):
        line = raw_line.lstrip()
        if not line:
            continue
        for ch in line:
            buf.append(ch)
            length += 1
            if length >= chars_per_page:
                pages.append("".join(buf))
                buf = []
                length = 0
        buf.append(" ")
        length += 1
        if length >= chars_per_page:
            pages.append("".join(buf))
            buf = []
            length = 0
    if buf:
        pages.append("".join(buf))
    return pages


# ---------------------------------------------------------------------------
# 插件状态
# ---------------------------------------------------------------------------
class NovelState:
    def __init__(self):
        self.novel_path = None
        self.lines = []
        self.chapters = []
        self.current_chapter = 0
        self.current_page = 0
        self.cached_chapter = -1
        self.cached_pages = []
        self.boss_hidden = False
        self.visible = False  # 本次会话是否已主动显示（启动默认安静）


_state = NovelState()


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
def _settings():
    return sublime.load_settings(SETTINGS_NAME)


def get_setting(key, default):
    return _settings().get(key, default)


def chars_per_page():
    try:
        n = int(get_setting("chars_per_page", DEFAULT_CHARS_PER_PAGE))
    except (TypeError, ValueError):
        return DEFAULT_CHARS_PER_PAGE
    return n if n > 0 else DEFAULT_CHARS_PER_PAGE


# ---------------------------------------------------------------------------
# 进度持久化（对齐 IDEA 版 NovelGlobalConfig：跨会话恢复）
# ---------------------------------------------------------------------------
def progress_path():
    return os.path.join(sublime.packages_path(), "User", PROGRESS_FILE_NAME)


def save_progress(state):
    try:
        data = {
            "novel_path": state.novel_path,
            "chapter": state.current_chapter,
            "page": state.current_page,
        }
        with open(progress_path(), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


def load_progress():
    try:
        with open(progress_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------------------
# 加载与翻页
# ---------------------------------------------------------------------------
def load_novel_from_path(path):
    """读入小说并解析章节；重置到第一章。成功返回 True。"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return False
    text, _charset = detect_and_decode(raw)
    state = _state
    state.novel_path = path
    state.lines = text.splitlines()
    state.chapters = parse_chapters(state.lines)
    state.cached_chapter = -1
    state.cached_pages = []
    state.current_chapter = 0
    state.current_page = 0
    return True


def get_pages(state):
    """当前章节的分页结果（只缓存当前章节，对齐 IDEA 版缓存策略）。"""
    if not state.chapters:
        return None
    if state.current_chapter >= len(state.chapters):
        state.current_chapter = 0
        state.current_page = 0
    if state.cached_chapter == state.current_chapter and state.cached_pages:
        return state.cached_pages
    ch = state.chapters[state.current_chapter]
    content = "\n".join(state.lines[ch.start:ch.end])
    state.cached_pages = paginate(content, chars_per_page(), ch.title)
    state.cached_chapter = state.current_chapter
    if state.current_page >= len(state.cached_pages):
        state.current_page = max(len(state.cached_pages) - 1, 0)
    return state.cached_pages


def next_page(state):
    """下一页，章末自动进入下一章。返回是否成功。"""
    pages = get_pages(state)
    if pages is None:
        return False
    if state.current_page + 1 < len(pages):
        state.current_page += 1
    elif state.current_chapter + 1 < len(state.chapters):
        state.current_chapter += 1
        state.current_page = 0
        get_pages(state)
    save_progress(state)
    return True


def prev_page(state):
    """上一页，章首自动退回上一章最后一页。返回是否成功。"""
    pages = get_pages(state)
    if pages is None:
        return False
    if state.current_page > 0:
        state.current_page -= 1
    elif state.current_chapter > 0:
        state.current_chapter -= 1
        pages = get_pages(state)
        if pages:
            state.current_page = len(pages) - 1
    save_progress(state)
    return True


def progress_percent(state):
    """阅读进度百分比（对齐 IDEA 版 NovelService.getProgressPercent）。"""
    if not state.chapters:
        return 0
    total = len(state.chapters)
    pages = get_pages(state)
    pages_in_current = len(pages) if pages else 1
    safe_page = max(0, min(state.current_page, pages_in_current - 1))
    fraction = (safe_page + 1) / pages_in_current
    overall = (state.current_chapter + fraction) / total
    overall = min(1.0, max(0.0, overall))
    return int(round(overall * 100))


def current_page_text(state):
    pages = get_pages(state)
    if pages and state.current_page < len(pages):
        return pages[state.current_page]
    return None


# ---------------------------------------------------------------------------
# 显示与懒加载
# ---------------------------------------------------------------------------
def status_text(state):
    """状态栏显示文本：可选「进度% │ 正文」前缀（show_progress，默认开）。"""
    text = current_page_text(state)
    if text is None:
        return None
    if get_setting("show_progress", True):
        text = "{}% │ {}".format(progress_percent(state), text)
    return text


def refresh_status():
    """把当前页文本写到活动视图状态栏（状态栏是 per-view 的，切换文件后由事件补写）。"""
    window = sublime.active_window()
    if window is None:
        return
    view = window.active_view()
    if view is None:
        return
    text = status_text(_state)
    if text is None or _state.boss_hidden or not _state.visible:
        view.erase_status(STATUS_KEY)
    else:
        view.set_status(STATUS_KEY, text)


def ensure_loaded():
    """未加载时尝试按配置懒加载一次。"""
    state = _state
    if state.chapters:
        return True
    path = get_setting("novel_path", "")
    if path and os.path.isfile(path):
        return load_novel_from_path(path)
    sublime.status_message("CodeTale: 请先在设置中配置 novel_path（命令面板: CodeTale: 打开设置）")
    return False


def startup_load():
    """启动自动加载：读进度文件恢复阅读位置；默认不在状态栏显示，等用户主动阅读。"""
    path = get_setting("novel_path", "")
    if not path or not os.path.isfile(path):
        return
    if not load_novel_from_path(path):
        return
    state = _state
    progress = load_progress()
    if progress.get("novel_path") == path:
        try:
            chapter = int(progress.get("chapter", 0))
            page = int(progress.get("page", 0))
        except (TypeError, ValueError):
            chapter, page = 0, 0
        if 0 <= chapter < len(state.chapters):
            state.current_chapter = chapter
            state.current_page = page
            get_pages(state)  # 触发页码越界收敛
    state.visible = bool(get_setting("show_on_startup", False))
    refresh_status()


def _on_settings_changed():
    state = _state
    state.cached_chapter = -1
    state.cached_pages = []
    if state.novel_path is None:
        # 插件刚（重新）加载、还没加载过任何书：交给 startup_load 恢复进度，
        # 否则会把进度文件覆盖成 0/0（覆盖插件目录后进度丢失的根因）
        return
    path = get_setting("novel_path", "")
    if path and path != state.novel_path and os.path.isfile(path):
        if load_novel_from_path(path):
            save_progress(state)
    refresh_status()


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------
def plugin_loaded():
    try:
        _settings().clear_on_change("codetale")
    except Exception:
        pass
    _settings().add_on_change("codetale", _on_settings_changed)
    sublime.set_timeout(startup_load, 1500)


def plugin_unloaded():
    try:
        _settings().clear_on_change("codetale")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# F1 快捷键速查（Quick Panel）
# ---------------------------------------------------------------------------
COMMON_SHORTCUTS = [
    ("Ctrl+P", "Goto Anything（文件/符号跳转）"),
    ("Ctrl+Shift+P", "命令面板"),
    ("Ctrl+Shift+F", "全局搜索"),
    ("Ctrl+F / Ctrl+H", "查找 / 替换"),
    ("Ctrl+G", "跳转到行"),
    ("Ctrl+R", "跳转到符号"),
    ("Ctrl+D", "选择下一个相同词"),
    ("Ctrl+Shift+L", "选区拆分多光标"),
    ("Ctrl+/", "注释 / 取消注释"),
    ("Alt+Up / Alt+Down", "上移 / 下移当前行"),
    ("Ctrl+Shift+D", "复制当前行"),
    ("Ctrl+Shift+K", "删除当前行"),
    ("Ctrl+Enter", "下方插入新行"),
    ("Ctrl+Shift+Enter", "上方插入新行"),
    ("Ctrl+Z / Ctrl+Y", "撤销 / 重做"),
    ("Ctrl+W", "关闭标签页"),
    ("Ctrl+Shift+T", "重新打开关闭的标签"),
    ("Ctrl+Tab", "切换标签页"),
    ("Ctrl+K Ctrl+B", "显示 / 隐藏侧边栏"),
    ("Alt+Shift+1~4", "分屏布局"),
    ("F11", "全屏"),
]


def _parse_json_lenient(text):
    """解析 Sublime 的 JSON（允许注释/尾逗号）。"""
    try:
        data = sublime.decode_value(text)
        if data is not None:
            return data
    except Exception:
        pass
    try:
        cleaned = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        cleaned = re.sub(r"//[^\n]*", "", cleaned)
        cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
        return json.loads(cleaned)
    except Exception:
        return None


def _platform_keymap_ok(filename):
    m = re.search(r"\((Windows|Linux|OSX)\)", filename)
    if not m:
        return True
    suffix = {"windows": "Windows", "linux": "Linux", "osx": "OSX"}.get(
        sublime.platform(), "Windows"
    )
    return m.group(1) == suffix


def _collect_keybinding_sections():
    """扫描所有已安装包的 keymap：{包名: [(按键, 命令)]}。"""
    sections = {}
    try:
        resources = sublime.find_resources("*.sublime-keymap")
    except Exception:
        return sections
    for res in resources:
        fname = res.rsplit("/", 1)[-1]
        if not _platform_keymap_ok(fname):
            continue
        parts = res.split("/")
        package = parts[1] if len(parts) > 1 else "?"
        if package == "Default":
            continue
        try:
            data = _parse_json_lenient(sublime.load_resource(res) or "")
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for item in data:
            if not isinstance(item, dict):
                continue
            keys = item.get("keys")
            command = item.get("command")
            if keys and command:
                sections.setdefault(package, []).append(("+".join(keys), command))
    return sections


def _collect_command_captions():
    """扫描 .sublime-commands，建立 命令->说明 映射。"""
    captions = {}
    try:
        resources = sublime.find_resources("*.sublime-commands")
    except Exception:
        return captions
    for res in resources:
        try:
            data = _parse_json_lenient(sublime.load_resource(res) or "")
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for item in data:
            if isinstance(item, dict):
                command = item.get("command")
                caption = item.get("caption")
                if command and caption and command not in captions:
                    captions[command] = caption
    return captions


def build_help_items():
    captions = _collect_command_captions()
    sections = _collect_keybinding_sections()
    items = ["── CodeTale ──", "鼠标侧键  │  上一页 / 下一页"]

    def add_entries(entries):
        seen = set()
        for keys, command in sorted(entries):
            line = "{}  │  {}".format(keys, captions.get(command, command))
            if line not in seen:
                seen.add(line)
                items.append(line)

    add_entries(sections.pop("CodeTale", []))
    items.append("── Sublime 常用 ──")
    for keys, desc in COMMON_SHORTCUTS:
        items.append("{}  │  {}".format(keys, desc))
    for package in sorted(sections):
        items.append("── {} ──".format(package))
        add_entries(sections[package])
    return items


class CodetaleHelpCommand(sublime_plugin.ApplicationCommand):
    """F1：快捷键速查（Quick Panel，含 CodeTale / Sublime / 已安装插件）。"""

    def run(self):
        window = sublime.active_window()
        if window is None:
            return
        window.show_quick_panel(build_help_items(), lambda idx: None, sublime.MONOSPACE_FONT)


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
class CodetaleNextPageCommand(sublime_plugin.ApplicationCommand):
    def run(self):
        if ensure_loaded():
            _state.visible = True
            next_page(_state)
            refresh_status()


class CodetalePrevPageCommand(sublime_plugin.ApplicationCommand):
    def run(self):
        if ensure_loaded():
            _state.visible = True
            prev_page(_state)
            refresh_status()


class CodetaleBossKeyCommand(sublime_plugin.ApplicationCommand):
    """老板键：切换 显示/隐藏。启动后第一次按 = 显示小说。"""

    def run(self):
        state = _state
        if state.boss_hidden or not state.visible:
            state.boss_hidden = False
            state.visible = True
        else:
            state.boss_hidden = True
        refresh_status()


class CodetaleDebugMouseCommand(sublime_plugin.ApplicationCommand):
    """诊断用：显示收到的鼠标按键编号（配合 User mousemap 排查侧键）。"""

    def run(self, button=""):
        msg = "CodeTale: 收到鼠标按键 {}".format(button or "(未知)")
        print(msg)
        sublime.status_message(msg)


class CodetaleInfoCommand(sublime_plugin.ApplicationCommand):
    """诊断用：打印插件版本与当前状态。"""

    def run(self):
        state = _state
        info = "CodeTale v{} | path={} | chapter={} page={} | visible={} boss_hidden={} | show_progress={} show_on_startup={}".format(
            VERSION,
            state.novel_path or "-",
            state.current_chapter,
            state.current_page,
            state.visible,
            state.boss_hidden,
            get_setting("show_progress", True),
            get_setting("show_on_startup", False),
        )
        print(info)
        sublime.status_message(info)


class CodetaleChapterListCommand(sublime_plugin.ApplicationCommand):
    """章节 Quick Panel：支持模糊搜索，首项显示阅读进度。"""

    def run(self):
        if not ensure_loaded():
            return
        state = _state
        window = sublime.active_window()
        if window is None:
            return
        items = ["当前阅读进度: {}%（共 {} 章）".format(progress_percent(state), len(state.chapters))]
        items.extend(ch.title for ch in state.chapters)
        selected = min(state.current_chapter + 1, len(items) - 1)

        def render_preview(idx):
            """把第 idx 项（idx-1 为章节下标）渲染到状态栏，仅预览，不改任何阅读状态。"""
            if idx <= 0:
                refresh_status()  # 取消/进度项：恢复成当前阅读位置
                return
            chapter_idx = idx - 1
            ch = state.chapters[chapter_idx]
            content = "\n".join(state.lines[ch.start:ch.end])
            pages = paginate(content, chars_per_page(), ch.title)
            if not pages:
                return
            if chapter_idx == state.current_chapter:
                # 浏览的正是当前章节：显示真实页码与进度，别退化成该章第 1 页。
                page = min(state.current_page, len(pages) - 1)
                percent = progress_percent(state)
            else:
                # 浏览其他章节：预览该章首页。
                page = 0
                overall = chapter_idx / max(len(state.chapters), 1)
                percent = int(round(overall * 100))
            text = pages[page]
            if get_setting("show_progress", True):
                text = "{}% │ {}".format(percent, text)
            view = window.active_view()
            if view is not None and not state.boss_hidden and state.visible:
                view.set_status(STATUS_KEY, text)

        def on_done(idx):
            # 只有真正选中（回车/点击）才提交跳转并落盘进度。
            # 注意：取消/Esc/点空白时 Sublime 传 idx=-1，Python 里 `not -1` 为 False，
            # 所以这里必须用 `idx <= 0` 才能同时挡住 取消(-1) 和 进度项(0)。
            if idx <= 0:
                refresh_status()  # 阅读位置保持不变
                return
            state.current_chapter = idx - 1
            state.current_page = 0
            state.visible = True
            save_progress(state)
            refresh_status()

        def on_highlighted(idx):
            # 上下浏览只预览，不改动 current_chapter/current_page，避免「逛一圈就从头开始」。
            render_preview(idx)

        try:
            window.show_quick_panel(items, on_done, 0, selected, on_highlighted)
        except TypeError:  # 兼容无 selected_index / on_highlighted 参数的旧 API
            window.show_quick_panel(items, on_done)


class CodetaleJumpPageCommand(sublime_plugin.ApplicationCommand):
    """页码跳转：纯数字 = 当前章节第 N 页；「N章」= 第 N 章。"""

    def run(self):
        if not ensure_loaded():
            return
        window = sublime.active_window()
        if window is None:
            return
        window.show_input_panel("CodeTale 跳转：输入页码；或输入如「12章」跳转章节", "", self.on_done, None, None)

    def on_done(self, text):
        state = _state
        text = (text or "").strip()
        m = re.match(r"^(\d+)\s*章$", text)
        if m:
            idx = int(m.group(1)) - 1
            if 0 <= idx < len(state.chapters):
                state.current_chapter = idx
                state.current_page = 0
            else:
                sublime.status_message("CodeTale: 章节超出范围（1-{}）".format(len(state.chapters)))
                return
        else:
            m = re.match(r"^(\d+)$", text)
            if not m:
                sublime.status_message("CodeTale: 无法识别，请输入页码或「N章」")
                return
            pages = get_pages(state)
            if pages:
                state.current_page = min(max(int(m.group(1)) - 1, 0), len(pages) - 1)
        state.visible = True
        save_progress(state)
        refresh_status()


class CodetaleOpenSettingsCommand(sublime_plugin.ApplicationCommand):
    """打开 User 设置文件（不存在则生成模板），便于配置 novel_path。"""

    def run(self):
        user_file = os.path.join(sublime.packages_path(), "User", SETTINGS_NAME)
        if not os.path.exists(user_file):
            template = (
                "{\n"
                "\t// 小说 txt 文件路径\n"
                '\t"novel_path": "",\n'
                "\n"
                "\t// 每页字数\n"
                '\t"chars_per_page": 60,\n'
                "\n"
                "\t// 启动时是否直接显示小说（false = 启动后按老板键/翻页键才显示）\n"
                '\t"show_on_startup": false,\n'
                "\n"
                "\t// 状态栏文字前显示阅读进度\n"
                '\t"show_progress": true\n'
                "}\n"
            )
            try:
                os.makedirs(os.path.dirname(user_file), exist_ok=True)
                with open(user_file, "w", encoding="utf-8") as f:
                    f.write(template)
            except OSError:
                pass
        window = sublime.active_window()
        if window is not None:
            window.run_command("open_file", {"file": user_file})


# ---------------------------------------------------------------------------
# 事件：状态栏文本跟随活动视图
# ---------------------------------------------------------------------------
class CodetaleListener(sublime_plugin.EventListener):
    def on_activated_async(self, view):
        refresh_status()
