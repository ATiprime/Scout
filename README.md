# 懒人爬虫助手 1.0 测试版

> A personal crawler assistant — because you deserve it.
>
> 已经打包好的 `懒人爬虫助手 1.0 测试版.exe`，在右侧 **Releases** 里下载，双击即用，不用装 Python。

浅色简洁风格的本地资源助手，首页只有 **视频 / 书籍 / 音频** 三个大模块入口，每个模块有自己的主色。
进入模块后以「应用商城」的形式列出资源卡片；点「采集资源」会用 **Scrapling** 实时抓取设置里配置的资源库，把读到的书名、素材站、PDF/音视频直链做成卡片。
**卡片上的英文标题会自动译成中文**（原文保留一行小字），页面顶部有开关可以随时关掉；搜索框还支持中文关键词一键转英文再检索。
音频模块的资源卡片右下角有 ▶，点一下就能在线试听，不用先下载。
资源库网址、各模块下载目录、采集与翻译参数都在右上角齿轮里配置，模块页不暴露链接。

## 自动中文（英 → 中）

没有单独的翻译页面，翻译跟着浏览走：采集回来的资源，标题在几秒内自动变成中文。

- **开关**：模块页第二行「标题自动译成中文」，默认开启，关掉后立刻回到英文原名，选择会记住（写在配置文件里）。
- **多通道自动切换**：依次尝试 MyMemory（整句）→ 有道词典 → 百度词典 → 自建 LibreTranslate → 内置离线词典。某个通道报错、超时或额度用完，会自动跳到下一个并冷却 10 分钟，不用手动切。
- **并发与缓存**：标题 3 个请求并发 + 失败补一轮，24 条约 5–8 秒；译好的标题缓存到 `…\cache\titles.json`，同样的标题下次不再请求。
- **专有名词不硬翻**：PoetryDB、Quran-api 这类产品名接口会原样返回，程序识别后保留英文，只把真正译出来的算作「已中文化」。
- **离线词典**：`assets/en_zh.txt`，9212 条常用英汉对照，取自开源项目 endict（ECDICT 数据，MIT 许可），559 KB 一并打进 exe。查词时剥掉 `n. / a. / prep.` 与 `[计]` 标签、取首义、去掉括注前缀，并做词形还原（running → run）。
- **提高免费额度（可选）**：MyMemory 匿名限 5000 字符/天，在「设置 → 翻译服务」填一个联系邮箱可提到 50000；留空则一个字节都不外发，程序里也没有任何预置邮箱。

## 在线试听（音频模块）

音频模块的每张采集卡片右下角、箭头左边多了一个 **▶ 圆钮**，点它直接在线播放，不用先下载。

- 走 Windows 自带的 MCI（`winmm.dll`），**不引入任何第三方播放库**，exe 体积不变；mp3 / m4a / wav 由系统解码器直接放，ogg / flac 看本机有没有对应解码器，打不开会提示改用浏览器。
- 播放时底部浮出一条试听条：曲名、`0:12 / 6:12` 实时进度、「暂停 / 继续」、「关闭」。一首播完自动停在尾部，再点播放从头开始。
- 切换模块或关掉窗口会自动停止并释放句柄；换一首直接点另一张卡片的 ▶ 即可，旧的会先停。
- 采集到的如果是**网页链接而不是音频直链**（比如 Free Music Archive 首页），点 ▶ 会提示一句并用浏览器打开这个页面——浏览器里能播的照样能听。
- 技术细节：MCI 设备绑定线程，所以播放器开了一条常驻线程，所有播放命令排队到它里面执行；打开地址可能因网络慢卡几秒，这一步丢在后台线程，界面不会假死。

## 下载目录

视频、书籍、音频**各自一个目录**，在设置页分别浏览选择；留空则沿用系统下载夹。
老版本只存过一个总目录的，升级后会自动在它下面按「视频 / 书籍 / 音频」分子目录，不丢原设置。
带格式标签的卡片点一下直接存到本模块目录；同名文件自动加 `(1)(2)` 不覆盖。

## 中文搜索

搜索框右侧的「中 → 英」按钮：输入「爬山」→ 在线译成 `Climbing` → 自动填回搜索框并立即检索。
直接往搜索框里打中文再点「采集资源」也会先自动翻译关键词，不需要先按那个按钮。
本地筛选同时匹配中文译名和英文原名，所以译完之后输入中文也能筛到卡片。



## 采集层（Scrapling）

- 所有网络请求都走 Scrapling 的 `Fetcher`（基于 curl_cffi 的浏览器指纹），解析统一用它的 CSS 选择器。
- 按资源库类型自动选适配器：
  | 资源库 | 抓法 |
  |---|---|
  | `github.com/owner/repo` | 读仓库 README，按小标题抽链接；书库还会再抓一层书单正文 |
  | `gutenberg.org` | 搜索页 `li.booklink` 卡片 |
  | `wikimedia.org` | Commons API（`generator=search` + `imageinfo`） |
  | 其他站点 | 抓页面里 `.mp4/.webm/.mp3/.epub/.pdf` 等媒体直链 |
- README 里的小标题会按模块过滤（Videos → 视频、Sounds & Music → 音频、Books → 书籍），避免「音频模块里冒出 3D 模型」。
- 结果按「模块 + 库地址 + 关键词」缓存（默认 60 分钟），同一批采集不会重复打接口。
- 本机证书链不完整时（公司代理、缺中间 CA，curl 报 60），会自动降级成不校验证书重试一次——GitHub 这类站就能正常读到了。
- 带格式标签（PDF / MP4 / EPUB…）的卡片点击即下载到默认目录，完成时状态行与计数闪模块主色并播两声提示音；没有格式标签的卡片在浏览器打开。
- 失败会显示原因：连接超时 / 无法连接 / 站点维护 / **GitHub 接口限流**。

### 关于 GitHub 限流
匿名访问 GitHub API 只有 **60 次/小时**，一个模块采集 3–4 个库就差不多用完。
在「设置 → 采集设置 → GitHub Token」填一个个人访问令牌（无需勾任何权限）即可提到 **5000 次/小时**。

## 配色
| 模块 | 主色 | 色值 |
|---|---|---|
| 视频 | 蓝 | `#3B6FF6` |
| 书籍 | 琥珀 | `#D9901A` |
| 音频 | 紫 | `#8355F0` |
| 翻译 | 青绿 | `#0E9F6E` |

- 页面底色 `#F5F6F8`，卡片 `#FFFFFF`，描边 `#E5E7EB`，正文 `#15171C`，次要 `#6B7280`。
- 首页卡片：白底 + 左侧主色竖条 + 浅彩图标块 + 底部投影，按下整体下沉。
- 资源卡：白底圆角 + 底部投影，图标块按资源类型换字形（摄像 / 书本 / 音符 / 地球），悬停描边变模块主色。
- Windows 标题栏保持浅色并加窗口圆角（Win11 生效）。

## 界面结构
- **首页**：标题 + 齿轮 + 三张模块卡（名称、说明、右侧「N 个资源库」、箭头），整块可点。
- **模块页**：返回 + 模块名 + 齿轮；搜索框 + 「中 → 英」+「采集资源」；第二行是「标题自动译成中文」开关和译文进度；主体是卡片网格（每行 2–4 张自适应，卡片为「中文标题 / 英文原名 / 来源·分类」三行）；底部左侧提示、右侧采集耗时/请求次数/失败原因。
- **设置页**：三个模块各 3 个主用网址 + 备用网址（书籍多给了 6 个免费书库）；三个模块各自的下载目录；翻译服务（可选填 MyMemory 邮箱与自建 LibreTranslate，附通道状态）；采集设置（超时秒数、单次条数、缓存分钟数、代理、GitHub Token、清空采集缓存）。

## 调试参数
```bat
懒人爬虫助手 1.0 测试版.exe --module=video    # 直接进视频模块（book / audio 同理）
懒人爬虫助手 1.0 测试版.exe --module=book --crawl   # 进模块后自动采集一次
懒人爬虫助手 1.0 测试版.exe --settings        # 直接进设置页
```

## 已预置的免费资源库
**视频**
1. https://github.com/neutraltone/awesome-stock-resources
2. https://github.com/madjin/awesome-cc0
3. https://github.com/public-apis/public-apis
备用 https://github.com/ScottSloan/Bili23-Downloader

**书籍**
1. https://github.com/EbookFoundation/free-programming-books
2. https://github.com/justjavac/free-programming-books-zh_CN
3. https://github.com/getbookshelves/free-ebooks
备用（都是公开免费、体量大的书库）：
- https://github.com/public-apis/public-apis
- https://www.gutenberg.org —— 古登堡计划，7 万多本公版书
- https://standardebooks.org —— 精校版公版书
- https://openlibrary.org —— Internet Archive 的书目索引
- https://archive.org/details/texts —— 千万级扫描件
- https://www.feedbooks.com
- https://manybooks.net

**音频**
1. https://github.com/madjin/awesome-cc0
2. https://freemusicarchive.org
3. https://github.com/public-apis/public-apis
备用 https://github.com/neutraltone/awesome-stock-resources
备用 https://samplelib.com/sample-mp3.html —— 公开示例音频页，页面上直接是 mp3 直链，采集完点 ▶ 就能当场试听

## 目录结构
```
爬虫助手/
├─ main.py            # 入口 + 主题（DPI 适配、浅色 ttk）
├─ app.py             # 首页 / 模块页（采集 + 下载）/ 视图切换
├─ scraper.py         # Scrapling 采集层：抓取、站点适配器、缓存、错误翻译
├─ translate.py       # 翻译内核：标题批量中文化、中文关键词转英文、离线词典
├─ settings_view.py   # 设置页（资源库网址 / 各模块下载目录 / 翻译与采集参数）
├─ ui_kit.py          # 控件：模块卡、资源卡、圆角按钮、搜索框、滚动区
├─ config_manager.py  # 配置读写（含预置资源库与采集默认值）
├─ engines.py         # 下载器（后台线程 + 同名去重）
├─ player.py          # 在线试听：MCI 播放通道（常驻线程，无第三方依赖）
├─ feedback.py        # 下载完成的闪光与提示音
├─ assets/
│  └─ en_zh.txt       # 离线英汉词典（9212 条，endict / ECDICT，MIT）
├─ tools/
│  └─ build_offline_dict.py   # 词典抽取脚本（可复现）
├─ build.bat          # 一键打包
├─ requirements.txt
└─ README.md
```

## 配置保存位置
`%APPDATA%\LazyCrawlerAssistant\config.json`；缓存 `…\cache\crawl_*.json`；异常堆栈 `…\crawl.log`。

## 本地运行 / 打包
```bat
python main.py
build.bat
```
打包结果：`懒人爬虫助手 1.0 测试版.exe`（约 31 MB，PyInstaller 单文件，双击即用）。

> 打包要点：
> 1. 必须用**本机完整 Python**（自带 tcl/tk），否则启动报 `No module named 'tkinter'`。
> 2. 必须带 `--collect-all browserforge --collect-all apify_fingerprint_datapoints`，否则 Scrapling 首次请求报 `FileNotFoundError: …input-network-definition.zip`。
> 3. `--exclude-module playwright` 可省掉 100 MB 浏览器依赖；本程序只用 HTTP 版 Fetcher，不需要浏览器。
> 4. 必须带 `--add-data "assets\en_zh.txt;assets"`，否则离线翻译提示「离线词典缺失」。
> 5. 必须带 `--version-file version_info.txt`，exe 属性里的「公司 / 产品名称 / 版权」才会显示**极客客栈**，而不是空白。
>
> 关于「未知发布者」：那是 SmartScreen 根据**数字签名**给出的提示，只改版本信息不会消失。要么买一张 OV/EV 代码签名证书，要么自签名并把证书导入本机「受信任的根证书颁发机构」（只在自己机器上有效，别人下载照样提示）。

## 更新记录
- v1.1.3：exe 加版本资源（`version_info.txt`），文件属性里公司显示「极客客栈」、产品「懒人爬虫助手」、版本 1.0.0.0。
- v1.1.2：音频模块加在线试听——卡片右下角 ▶ 直链流式播放（系统 MCI，零第三方依赖），底部试听条含曲名/实时进度/暂停继续/关闭；网页链接点 ▶ 会转给浏览器；切页或关窗自动停止。同时给证书链异常的站点加了降级重试（GitHub 采集恢复正常），音频备用站点补了一个可直接试听的示例音源页。
- v1.1.1（1.0 测试版）：软件改名「懒人爬虫助手 1.0 测试版」；翻译改为多通道自动切换（MyMemory → 有道 → 百度 → 自建 LibreTranslate → 离线），额度用完自动换下一个并冷却；清掉所有预置邮箱等个人信息，改为设置里可选填；视频 / 书籍 / 音频改为各自独立的下载目录；书籍模块新增 6 个免费书库备用站点并在设置页写明来历。
- v1.1.0：翻译改成「跟着浏览走」——去掉独立翻译页，模块页新增「标题自动译成中文」开关（可关、选择会记住），采集完自动批量中文化并保留英文原名小字；新增「中 → 英」按钮，中文搜索词一键转英文再检索；在线失败自动切离线词典；译名落盘缓存省额度。
- v1.0.9：新增翻译内核（MyMemory 在线 + 9212 条离线英汉词典），剥词性前缀、取首义、词形还原。
- v1.0.8：接入 Scrapling 采集框架——模块页新增「采集资源」，按资源库类型自动抓 README / 搜索页 / 站点直链，结果以商城卡片展示；卡片点击可直接下载（完成闪主色 + 提示音）；设置页新增采集参数（超时、条数、缓存、代理、GitHub Token、清缓存）；错误原因中文化。
- v1.0.7：整体改为浅色主题；模块页重做为「应用商城」网格 + 搜索，链接与配置收进设置；新增 --module / --settings 启动参数。
- v1.0.6：视觉向「快捷清单」靠拢——深色玻璃卡片 + 渐变 + 光晕；按钮统一圆角。
- v1.0.5：首页模块卡立体化（渐变 + 顶部高光 + 底部厚度 + 按下下沉），配色加深，大圆角。
- v1.0.4：模块整块染主色 + 图标；下载完成闪光 + 提示音。
- v1.0.3：纯黑夜间模式，三模块配套主色。
- v1.0.2：极简首页 + 独立设置页（1./2./3./备用）；预置免费资源库。
- v1.0.1：修复打包缺 tkinter；适配高 DPI；窗口自适应居中。
