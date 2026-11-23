# CodeTale for Sublime Text

**CodeTale** — Sublime Text 4（build 4134 及以上）小说阅读插件，移植自同名 IntelliJ IDEA 插件。在编码间隙直接在编辑器底部状态栏读小说，无需切换窗口。

## 功能

- 状态栏显示小说正文（跟随活动视图，切换文件不丢失）
- **启动默认安静**：打开 Sublime 不显示小说，按一次老板键或翻页键才开始显示
- 章节自动识别：`第xx章/回/卷/篇/节`、纯数字、`[数字]`、`chapter/vol/episode N`、`序章/楔子/引子/前言/后记/番外/终章`
- 按字数分页（默认 60 字/页），章末自动进入下一章
- 老板键一键隐藏/恢复
- 章节 Quick Panel（自带模糊搜索，首项显示阅读进度）
- 页码跳转 / 章节跳转
- 阅读进度持久化，重启 Sublime 自动恢复
- 编码自动识别：UTF-8 / GBK / GB18030 / Big5 / UTF-16，零第三方依赖

## 安装

1. Sublime 菜单 **Preferences > Browse Packages**，打开插件目录
2. 新建文件夹 `CodeTale`，把本目录下所有文件拷进去
3. 重启 Sublime（或按下 Ctrl+` 打开控制台确认无报错）

## 配置

命令面板（Ctrl+Shift+P）执行 **CodeTale: 打开设置**，配置项：

```json
{
	"novel_path": "C:/Users/you/Documents/江山如此多娇.txt",
	"chars_per_page": 60,
	"show_on_startup": false,
	"show_progress": true
}
```

| 配置项 | 说明 |
|---|---|
| `novel_path` | 小说 txt 路径 |
| `chars_per_page` | 每页字数 |
| `show_on_startup` | 启动时是否直接显示小说，默认 `false`（启动后按一次老板键 `Alt+B` 或翻页键才显示） |
| `show_progress` | 状态栏文字前显示阅读进度，如 `51% │ 第一章 …`，默认 `true` |

保存后自动重新加载小说。阅读进度保存在 `Packages/User/codetale_progress.json`。

## 快捷键

| 快捷键 | 功能 |
|---|---|
| `Alt+PageDown` | 下一页 |
| `Alt+PageUp` | 上一页 |
| `Alt+B` | 老板键（隐藏/显示小说） |
| `Alt+C` | 章节列表（模糊搜索，回车跳转） |
| `Alt+G` | 页码跳转：输入页码 = 当前章节第 N 页；输入 `12章` = 第 12 章 |
| `F1` | 快捷键速查（含 CodeTale、Sublime 常用、已安装插件的快捷键） |

## 自定义翻页快捷键（含鼠标侧键）

上下页对应两个命令：`codetale_next_page`、`codetale_prev_page`，可以在 keymap 里随便改：

- 改插件自带的 `Default (你的平台).sublime-keymap` 里的 `keys`，或
- 推荐在 `Preferences > Key Bindings`（即 `Packages/User/Default (Windows).sublime-keymap`）里覆盖，优先级更高，升级插件不会丢：

```json
[
	{ "keys": ["ctrl+alt+right"], "command": "codetale_next_page" },
	{ "keys": ["ctrl+alt+left"], "command": "codetale_prev_page" }
]
```

**鼠标侧键**：Sublime 支持鼠标绑定（`button1`～`button16`，写在 `.sublime-mousemap` 文件里），插件已默认绑定 `button4`～`button9` 全覆盖（不同驱动编号可能不同）：

| 编号 | 命令 |
|---|---|
| `button4` / `button6` / `button8` | 下一页 `codetale_next_page` |
| `button5` / `button7` / `button9` | 上一页 `codetale_prev_page` |

装好后直接按侧键即可翻页。如果方向相反，把 `Default.sublime-mousemap` 里对应两条的 command 对调；如果没反应，按下节排查。

### 侧键没反应？三步排查

1. **确认装的是新版**：按 `` Ctrl+` `` 打开控制台，输入：
   ```python
   sublime.find_resources("Default.sublime-mousemap")
   ```
   输出里应出现 `Packages/CodeTale/Default.sublime-mousemap`。没有就说明新版没装进去（重拷 8 个文件或替换 `.sublime-package`）。
2. **测侧键编号**：把 `sublime-codetale-test/User-Default.sublime-mousemap` 拷到 `Packages/User/Default.sublime-mousemap`，鼠标焦点放在编辑器正文里（不要停在状态栏或面板），按两个侧键，看状态栏是否出现 `CodeTale: 收到鼠标按键 buttonN`。
3. **按结果处理**：
   - 出现 `button4/5/8/9` → 说明绑定已生效，若方向反了对调；若仍不翻页，把显示的那个编号加进插件的 `Default.sublime-mousemap`
   - 什么都不出现 → 侧键事件没有进入 Sublime：鼠标驱动软件把侧键映射成了别的键或手势，在驱动里改回默认的「后退/前进」，或映射为 `Alt+PageDown` / `Alt+PageUp` 走键盘路径

排查完把 `Packages/User/Default.sublime-mousemap` 删掉即可。

## 字体大小与状态栏说明

Sublime 的状态栏文字由 UI 主题统一渲染，**插件无法单独设置状态栏字号**；状态栏右侧的 `UTF-8`、`Line X, Column Y` 也是 Sublime 内置信息，插件无法移除。想放大只能全局调整：

- `Preferences.sublime-settings` 加 `"ui_scale": 1.2`（ST4 全局 UI 缩放，会同时放大侧边栏、标签等整个界面）
- 编码/行尾提示：`Preferences.sublime-settings` 加 `"show_encoding": false`、`"show_line_endings": false`（部分版本支持，无效则忽略；行列号无官方开关）
- 只改状态栏字号需要自建 UI 主题，给 `status_container` 下的 `label_control` 加 `font.size`（较重，按需）

## 与 IDEA 版的差异

- 状态栏文本不支持鼠标点击，IDEA 版状态栏「»」菜单改为快捷键操作
- 不包含自动翻页功能（IDEA 版有，按需砍掉）
- 章节侧边栏列表改为 Quick Panel（支持模糊搜索定位章节）
- 编码检测由 juniversalchardet 改为内置 BOM + 解码回退链

## 排错

- **状态栏没有文字**：确认 `novel_path` 已配置且文件存在；按 `Alt+B` 确认不是老板键隐藏状态
- **改了配置没生效**：设置文件保存时会自动重载；若手动改了 `chars_per_page`，翻一页即可看到新分页
- **章节识别不准**：与 IDEA 版使用同一套正则；纯数字开头的普通行可能被误判为章节（原版同样如此）
