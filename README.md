# 多模态内容生成数据集 · 爬虫代码与使用说明

四个平台（YouTube、X、微博、小红书）的采集、清洗、打包代码，均已用真实事件跑通。
适用目标：给定一个争议事件，采集帖子、评论、原配图与视频，产出「原始版 + 清洗版」两份数据。

- 整理：万贝　日期：2026-12-04　更新：2026-12-12（X 采集改为免登录低风险方案；旧 cookie 方案已停用）
- 运行环境：Windows + Microsoft Edge + Python 3.10 及以上（实测 3.13）
- 仅供课题组内部研究使用；请控制采集频率，不要外传个人登录信息。

---

## 一、四个平台怎么采

| 平台 | 工具 | 是否需要登录 | 人工介入 | 产出 |
|---|---|---|---|---|
| YouTube | Playwright 驱动本机 Edge | 不需要 | 无 | 视频、评论、缩略图；视频文件可选 |
| X | `scrape_x_safe.py`（Nitter RSS / snscrape） | **不需要登录、不使用账号 cookie** | 无 | 帖子、原配图；评论暂缺 |
| 微博 | MediaCrawler（连已登录的 Edge） | 需要 | 每次开工启动一次调试版 Edge | 帖子、评论、原配图、视频 |
| 小红书 | MediaCrawler（连已登录的 Edge） | 需要 | 同上，首次需扫码一次 | 笔记、评论、原配图、视频 |

国外两个平台均为零登录；国内两个平台登录一次后批量全自动。**2026-12-12 起 X 不再使用账号 cookie 抓取**：旧脚本 `scrape_x_fast.py` / `scrape_x_dom.py` 因触发风控导致账号被封，已标记为 DEPRECATED，禁止再跑；请只用下表的免登录方案并控制频率。

---

## 二、包内文件

```
crawler_kit/
├── README.md                      本说明
├── requirements.txt               国外平台依赖
├── check_env.py                   环境自检
├── package_event.py               事件交付打包（国内、国外通用）
├── start_edge_debug.bat           以调试端口启动 Edge（国内平台前置步骤）
├── overseas/                      国外平台：YouTube + X
│   ├── scrape_youtube_fast.py       YouTube：搜索视频 + 抓评论 + 缩略图
│   ├── scrape_x_safe.py             X：免登录低风险采集（Nitter RSS / snscrape，当前使用）
│   ├── nitter_instances.txt         X：公共 Nitter 实例清单（可手工替换）
│   ├── scrape_x_fast.py             X：【已停用】cookie 版多检索式采集，勿用
│   ├── scrape_x_dom.py              X：【已停用】cookie 版 DOM 采集，勿用
│   ├── playwright_scrape_v2.py      X：【已停用】cookie 解析函数库，保留仅作历史参考
│   ├── fetch_thumbs.py              补下载 YouTube 缩略图（必做，见第四节）
│   ├── fetch_youtube_meta.py        补抓视频页完整简介 + 绝对发布日期（必做，见第四节第2.5步）
│   ├── fetch_video_files.py         可选：下载 YouTube 视频文件（限量）
│   ├── download_videos.py           可选：按链接用 yt-dlp 下载视频（YouTube / X）
│   ├── merge_youtube.py             可选：多次采集结果合并
│   ├── config.py                    代理、清晰度等配置
│   ├── build_en_delivery.py         转统一字段 + 清洗 + 生成原始版/清洗版/剔除名单
│   └── examples/                    检索式样例 + 三个事件的相关性规则
└── domestic/                      国内平台：微博 + 小红书
    ├── setup_mediacrawler.bat       一次性：克隆 MediaCrawler 并装依赖
    ├── run_mediacrawler.bat         一键采集（平台、关键词、数量）
    ├── check_login.py               检查微博/小红书是否已登录
    ├── build_cn_delivery.py         转统一字段 + 清洗 + 生成原始版/清洗版/剔除名单
    ├── rules_warmvideo.json         清洗规则样例
    └── mediacrawler_tested_versions.txt   实测通过的依赖版本
```

---

## 三、环境准备（只做一次）

需要：Python 3.10+（安装时勾选 Add to PATH）、Microsoft Edge、Git；采集国外平台需要能访问 YouTube / X 的代理。

```powershell
# 1) 建一个虚拟环境并装国外平台依赖
python -m venv crawler_env
crawler_env\Scripts\activate
pip install -r requirements.txt

# 2) 告诉脚本代理地址（默认 http://127.0.0.1:7890，即 Clash 类工具的常用端口；一致可跳过）
$env:VIDEO_PROXY = "http://127.0.0.1:7890"      # 不需要代理就设为 ""

# 3) 自检
python check_env.py            # 国外平台
python check_env.py --domestic # 同时检查国内平台（调试端口、MediaCrawler）
```

脚本用 Playwright 驱动本机已安装的 Edge，不需要另外下载浏览器。国内平台的 MediaCrawler 有独立依赖，由 `setup_mediacrawler.bat` 单独安装。

---

## 四、国外平台：YouTube + X

每个事件建一个事件目录（例如 `E:\events\waymo`），下面记作 `<事件目录>`。

### 第 1 步　写检索式

一行一条，`#` 开头为注释，只使用一种语言。样例见 `overseas/examples/`。

- X 支持高级检索：`lang:en`、`since:2026-11-01 until:2026-11-30`、`-filter:retweets`、英文双引号精确匹配。
- 检索式建议 5～10 条，从不同角度描述事件（主体、行为、争议点、各方说法）。

### 第 2 步　采集 YouTube（免登录）

```powershell
cd overseas
python scrape_youtube_fast.py --queries-file yt_queries.txt --max 150 --details 25 ^
    --out <事件目录>\raw\youtube\youtube.json
python fetch_thumbs.py --event-dir <事件目录>        # 补下载缩略图（必做）
```

- `--max` 最多取多少个视频；`--details` 对前多少个视频抓评论（每个视频抓首屏评论）。
- 采集脚本会先把视频和评论写盘，再下载媒体；中途出错不丢已抓到的数据。
- **`fetch_thumbs.py` 必须单独跑一次**：实测采集阶段浏览器内下载缩略图不稳定，这一步用另一种方式补齐。
- 需要补充数据时，换个检索式文件再跑一次，输出到另一个 JSON，后面转换时一起传入即可（自动去重）。

### 第 2.5 步　补抓视频页完整简介与发布日期（必做）

搜索结果里的简介是预览片段（结尾常被截断成 `...`），不能直接用作正文。用下面的脚本逐个打开视频页取完整简介和绝对发布日期，输出到 `raw\youtube\watch_meta.json`，转换时通过 `--yt-meta` 传入：

```powershell
python fetch_youtube_meta.py --ids <ID列表文件> --out <事件目录>\raw\youtube\watch_meta.json
```

- `--ids` 是一个文本文件，每行一个 YouTube 视频 ID（可先从 `youtube.json` 里导出）。视频较多时可拆成几个文件分批跑，输出的 JSON 合并即可。
- 脚本自动走环境变量 `VIDEO_PROXY` 的代理；页面渲染出的简介会把长链接截断成 `...`，脚本改从播放器初始数据 `ytInitialPlayerResponse.videoDetails.shortDescription` 取，兼容 Shorts 页。
- 抓不到的视频会在同目录写出 `*_fails.json`，可重试。视频页偶尔返回空，偶发失败属正常。

### 第 3 步　采集 X（免登录，低风险）

**禁止再使用 `X_COOKIE` 和旧脚本。** 2026-12-12 账号因 cookie 采集触发风控被封；现在只走免登录镜像，且限制总量与频率。

```powershell
python scrape_x_safe.py --queries-file x_queries.txt --queries 4 --limit 40 --delay 6 ^
    --out <事件目录>\raw\x_scraped\x_multi.json
```

- 默认走 `nitter_instances.txt` 里的公共 Nitter 镜像 RSS，无需任何账号；实例失效时手工换一个可用地址。
- 默认每条检索式最多 40 条、最多 4 条检索式、请求间隔 6 秒。不要调小 `--delay`，也不要把 `--limit` 调大。
- 可选 `--engine snscrape`（需本机 `pip install snscrape`），按 snscrape 的 JSONL 输出解析；接口不可用时以 Nitter 为准。
- 输出字段已兼容 `build_en_delivery.py`，但不含 X 评论；需要的评论以 YouTube 为主。
- 若所有镜像都不可用，本轮事件就按 YouTube 单平台交付，不要为了补 X 去登录任何账号。

### 第 4 步（可选）下载视频文件

```powershell
python fetch_video_files.py --event-dir <事件目录> --limit 25       # YouTube 视频文件
python download_videos.py --platform x --url-file x_urls.txt          # 按链接下载 X / YouTube 视频
```

YouTube 对批量下载有机器人检测，部分视频会返回「Sign in to confirm you're not a bot」而失败，属平台限制；失败的不影响数据，视频仍保留编号和来源链接。建议每个事件限量（20～25 条）。`fetch_video_files.py` 只读取 `raw\youtube\youtube.json` 这一个文件。

### 第 5 步　转统一字段并清洗

```powershell
python build_en_delivery.py --event-dir <事件目录> ^
    --x <事件目录>\raw\x_scraped\x_multi.json ^
    --yt <事件目录>\raw\youtube\youtube.json ^
    --yt-meta <事件目录>\raw\youtube\watch_meta.json ^
    --rules examples\rules_waymo.json ^
    --event-id E_WAYMO_026 --topic-id T_TECH_INTERNET --event-name "Waymo 校车安全召回补救调查争议"
```

- `--x`、`--yt` 后面可以跟多个文件（多次采集的结果），按记录编号去重。
- `--yt-meta` 传第 2.5 步的输出：视频正文改用视频页完整简介、发布时间改为 UTC 绝对日期（同 X 格式）；不传则退回搜索预览片段和相对时间，不符合项目口径，**务必传**。
- `--rules` 是相关性规则文件，**换事件必须换规则**，写法见第七节（样例现有 `rules_dutyofcare.json`、`rules_waymo.json`、`rules_aijobs.json`）。

---

## 五、国内平台：微博 + 小红书

国内平台必须登录，且风控严格，采用开源项目 MediaCrawler，通过调试端口复用你已登录的 Edge。

### 第 1 步　安装 MediaCrawler（只做一次）

双击 `domestic\setup_mediacrawler.bat`。会克隆官方仓库（固定为实测通过的版本）、建虚拟环境、装依赖，约 4 分钟。

### 第 2 步　启动调试版 Edge（每次开工一次）

双击 `start_edge_debug.bat`。它会关闭所有 Edge 窗口，把登录数据复制到一个独立目录，再以调试端口 9222 重新打开 Edge。

- 你的 Edge 个人资料目录不是 `Default` 时（在 Edge 打开 `edge://version` 可看到「个人资料路径」），用 `start_edge_debug.bat "Profile 1"` 这样的形式指定。
- 为什么要独立目录：新版 Edge 不允许在默认用户目录上开启调试端口，直接加参数会静默失效。
- 在打开的窗口里确认微博、小红书已登录。**小红书通常需要扫码一次**，之后保持登录。
- 采集期间不要关闭这个 Edge 窗口。

### 第 3 步　检查登录状态

```powershell
cd domestic
python check_login.py
```

两个平台都显示 `[OK]` 再开始采集。只判断页面是否出现登录弹窗、能否看到搜索结果，不输出 cookie 内容。

### 第 4 步　采集

```powershell
run_mediacrawler.bat wb  "关键词1,关键词2" 20
run_mediacrawler.bat xhs "关键词1,关键词2" 20
```

- 第一个参数是平台（`wb` 微博、`xhs` 小红书），第二个是关键词（英文逗号分隔，可含空格），第三个是每个关键词最多取多少帖子（默认 20）。
- **数量保持不超过 30，靠增加关键词来扩量。** 微博翻到第 2 页容易触发风控跳转；多关键词、每个关键词只取首屏是最稳的做法。
- 中途报错可以直接停止：数据是一条一条落盘的，已采到的不受影响。
- 输出位置：微博 `MediaCrawler\data\weibo\jsonl\`（媒体在 `data\wb\media\`），小红书 `MediaCrawler\data\xhs\jsonl\`（媒体在 `data\xhs\media\`）。
- 关键词尽量具体。含义宽泛的词会带来大量无关内容（例如「爱心摆拍」会搜出拍照教程），需要在下一步用规则剔除。

### 第 5 步　转统一字段并清洗

```powershell
python build_cn_delivery.py --event-dir <事件目录> --mc-data MediaCrawler\data ^
    --rules rules_warmvideo.json --dates 2026-12-05 ^
    --event-id E_WARMVIDEO_034 --topic-id T_SOCIAL_RIGHTS --event-name "暖心视频流量摆拍治理争议"
```

- **务必传 `--dates`**（采集当天的日期，可多个，逗号分隔）。MediaCrawler 的输出文件按日期累积，不筛选会把别的事件的数据混进来。
- 也可以用 `--keywords` 只取某些关键词命中的帖子（评论随帖子）。
- 只采了一个平台时加 `--platforms weibo` 或 `--platforms xhs`。

---

## 六、打包

```powershell
cd ..
python package_event.py --event-dir <事件目录>                # 生成在事件目录下
python package_event.py --event-dir <事件目录> --list         # 只看会打包哪些文件
```

包内结构（国内、国外一致）：

| 路径 | 内容 |
|---|---|
| `data/raw.json` | 原始版：去重后的全部记录 |
| `data/cleaned.json` | 清洗版：只保留与事件相关、且父帖仍在的记录 |
| `process/dropped.json` | 剔除名单：记录编号、原因、正文前 180 字 |
| `media/images/…` | 帖子/评论自带的原配图、视频缩略图（真实文件） |
| `media/videos/…` | 默认不带视频文件，只带最小的 12 个作样本 |

这是组长 12-05 规定的统一目录（`data/` + `process/` + `media/`），国内、国外一致。图片在 JSON 中是包内相对路径，并带 `source_url`。视频体积大，JSON 中保留编号、来源链接和包内路径；未随包的视频 `file_path` 为空。

字段口径同上：YouTube 等视频为主的帖子 `data_type`/`source.type` 标 `video_post`（X 带视频的帖子仍用 `post`）；评论 `context_text` 是**直接父记录正文**（不是楼层根评论）；发布时间 YouTube 用 UTC 绝对日期、国内平台用北京时间（`2026-11-23 15:57:28+08:00` 格式），评论相对时间按抓取时间回推、月/年为估算并在 `annotation_meta.published_time_note` 说明。

---

## 七、换一个新事件要改什么

1. **检索式文件**（国外）：新建 `x_queries.txt` / `yt_queries.txt`。
2. **关键词**（国内）：写在 `run_mediacrawler.bat` 的参数里。
3. **相关性规则文件**（清洗时必改）：

国外平台（`build_en_delivery.py --rules`）：

```json
{
  "strong": "\\b(事件主体词|另一个主体词)\\b",
  "second": "\\b(行为或争议词|另一个)\\b",
  "any_of": "直接判定相关的完整说法|另一个说法"
}
```

正文同时命中 `strong` 和 `second`，或命中 `any_of` 任一，即判定相关。`strong` 放主体（谁、在哪），`second` 放议题（做了什么、争议点），`any_of` 放事件的固定说法。

国内平台（`build_cn_delivery.py --rules`）：

```json
{
  "ad": "广告或营销词",
  "offtopic": "这个事件容易误命中的无关词",
  "topic_hit": "事件相关词"
}
```

`ad`、`offtopic` 命中即剔除；帖子正文必须命中 `topic_hit` 才保留。评论依附于帖子：非空、非广告、非误命中即保留，帖子被剔除时其评论一并剔除。

4. **事件编号与名称**：`--event-id`、`--topic-id`、`--event-name`。

建议先各采 10～20 条，看一下原始数据的相关性，把规则调好，再扩量。

---

## 八、统一字段（简述）

每条记录的骨架：

| 字段 | 说明 |
|---|---|
| `record_id` | 记录编号，平台前缀 + 平台原生 ID |
| `event_id` / `topic_id` | 事件编号 / 主题编号 |
| `data_type` | `post`、`video_post` 或 `comment` |
| `source` | 平台、来源链接、作者、发布时间、采集时间等 |
| `content.text` | 正文（小红书为标题 + 正文） |
| `content.images[]` / `content.videos[]` | 图片、视频：编号、包内路径、来源链接 |
| `content.parent_record_id` | 评论指向所属帖子；帖子为 `null` |
| `content.context_text` | 评论所回应的上下文 |
| `content_labels` / `annotations` / `media_labels` | 标注字段，当前留空（标注暂缓） |

---

## 九、常见问题

**调试端口 9222 连不上**
先运行 `start_edge_debug.bat`。仍不行时，打开 `http://127.0.0.1:9222/json/version`，能返回浏览器信息才算开启。后台残留的 Edge 进程会让启动参数失效，脚本已先清理所有 Edge 进程，运行前请保存好 Edge 里未提交的内容。

**小红书提示「您当前登录的账号没有权限访问」**
登录状态与设备信息绑定，复制过来的登录数据对小红书不一定生效。在调试版 Edge 窗口里扫码登录一次即可，之后不再需要。

**微博采集中途报 302 或 JSON 解析错误**
翻页触发了风控。停掉即可，已采到的数据都已落盘。下次减少每个关键词的数量、增加关键词。

**采集 X 时报「请先设置 X_COOKIE」**
按第四节第 3 步设置环境变量。环境变量只在当前终端窗口有效，新开窗口要重设。

**YouTube 下载提示 SSL 错误或机器人检测**
先跑 `check_env.py` 确认代理可用。机器人检测是平台限制，重试或跳过，不影响其他数据。

**不要给 yt-dlp 加 `--cookies-from-browser edge`**
Edge 运行时 cookie 数据库被锁，会直接报错；公开视频本来就不需要 cookie。

**数据量不够**
一个事件最终约 500 条，采集时要远高于这个数（清洗会损失）。优先增加检索式/关键词的覆盖角度，其次才是加大单个关键词的数量。

**按项目口径需要注意的**
一个事件只用一种语言；暂不采集评论的评论（二级回复）；纯表情评论原始数据保留，后续不标注。

---

## 十、实测记录（2026-12-04）

| 事件 | 平台 | 原始 | 清洗 | 说明 |
|---|---|---|---|---|
| 澳大利亚平台数字注意义务法案 | YouTube | 447 | 405 | X 检索无结果，全部来自 YouTube；补抓完整简介后有 5 条重新命中保留（原版 400） |
| Waymo 校车安全召回补救调查 | X + YouTube | 353 | 342 | |
| "暖心视频"流量摆拍治理争议 | 微博 442 + 小红书 322 | 1362 | 764 | 微博 8 组关键词、小红书 4 组关键词 |

2026-12-06 按组长审核反馈，三个事件各追加一个返工版交付包（命名含 `返工版_20261205`），套用上面的 `data/` + `process/` + `media/` 目录与简介/时间口径。本包内的转换脚本用三个事件的原始采集数据重跑，结果与返工版交付数据逐条一致。

**本轮改动后重新实测过的**：YouTube 采集（小规模）、缩略图补下载、两个转换脚本、打包脚本（清单与已交付的三个数据包核对：JSON 与图片完全一致，中文事件完全一致；两个英文事件的原交付包未带视频样本，本脚本会按第六节口径带上 12 个）、环境自检、登录检查（调试端口未开启时的提示）、MediaCrawler 安装脚本（全新安装约 4 分钟）、采集脚本参数解析（cmd 与 PowerShell）。

**本轮未重新实测的**：X 采集（需要登录 cookie）；登录检查在已登录状态下的判断；`start_edge_debug.bat` 的通用化版本（它会关闭全部 Edge 窗口，第一次使用时请留意）；按链接下载视频的脚本（逻辑未变，只改了代理与 yt-dlp 入口的写法）。
