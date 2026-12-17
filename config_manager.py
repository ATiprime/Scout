# -*- coding: utf-8 -*-
"""配置管理：三个模块的资源库地址与默认下载目录，持久化为本地 JSON。"""
import json
import os
from pathlib import Path

APP_NAME = "懒人爬虫助手 1.0 测试版"
CONFIG_VERSION = "1.5"

# 音频模块的「音乐源（插件）」开关（MusicFree 风格）：哪个不开就在音源条里隐藏
DEFAULT_MUSIC_SOURCES = {
    "netease": True,   # 网易云音乐：搜索 + 播放 + 歌词 + 四大榜单
    "kuwo": True,      # 酷我音乐：搜索 + 播放 + 歌词
    "audius": True,    # Audius：免费独立音乐
    "itunes": True,    # iTunes：30 秒官方试听
    "library": True,   # 素材库：下面的「音频」网址列表
}

# 采集（Scrapling）默认参数：超时、单次条数、缓存时长、代理、GitHub Token
DEFAULT_CRAWL = {
    "timeout": 15,
    "limit": 24,
    "cache_ttl": 3600,
    "proxy": "",
    "token": "",
}

# 翻译通道的可选项（留空即只用默认通道）
DEFAULT_TRANSLATE = {
    "email": "",   # MyMemory 联系邮箱，填了日额度从 5000 字符提到 50000
    "libre": "",   # 自建 LibreTranslate 实例地址，作为额外备份通道
}

# 预置的免费资源库（均为公开免费 / CC 授权资源索引，已核实链接可用）
DEFAULT_LIBRARIES = {
    "video": [
        "https://github.com/neutraltone/awesome-stock-resources",
        "https://github.com/madjin/awesome-cc0",
        "https://github.com/public-apis/public-apis",
        "https://github.com/ScottSloan/Bili23-Downloader",
    ],
    "book": [
        "https://github.com/EbookFoundation/free-programming-books",
        "https://github.com/justjavac/free-programming-books-zh_CN",
        "https://github.com/getbookshelves/free-ebooks",
        # 备用：公开免费、体量大的电子书站
        "https://www.gutenberg.org",
        "https://standardebooks.org",
        "https://openlibrary.org",
        "https://archive.org/details/texts",
        "https://www.feedbooks.com",
        "https://manybooks.net",
    ],
    "audio": [
        "https://github.com/madjin/awesome-cc0",
        "https://freemusicarchive.org",
        "https://github.com/public-apis/public-apis",
        "https://github.com/neutraltone/awesome-stock-resources",
        # 备用：页面里直接挂着 mp3 直链，点 ▶ 能当场试听，用来验证播放链路
        "https://samplelib.com/sample-mp3.html",
    ],
}

# 视频模块说明（设置页直接显示）
VIDEO_SPARE_NOTE = (
    "「素材库」频道用这里的网址（免费影像 / 素材库）；「电影片库」频道是内置的——"
    "按片名查豆瓣电影资料，并自动去 B 站找免费片源、取播放与下载地址，不需要在这里配置。"
    "列表顺序就是采集顺序，可随意增删。"
)

# 音频备用站点说明（设置页直接显示）
AUDIO_SPARE_NOTE = (
    "音频模块已升级为 MusicFree 风格的多音源播放器：顶部切换音源，可搜索歌曲、听榜单、看歌词、"
    "下载，音源放不了会自动换源。这里的网址只给「素材库」这个音源使用（采集页面里的音频直链）；"
    "各音源的开关在下方「音乐源」里。"
)

# 书籍网址说明（设置页直接显示）
BOOK_SPARE_NOTE = (
    "列表顺序就是采集顺序，可随意增删。点右侧「检索可用书库」会实测一批公开免费书库"
    "（古登堡、Standard Ebooks、Open Library、开放教材库等二十多个），把连得上的自动加进来。"
)

# 书籍模块前 3 条是主用，其余都算新增的备用站点
PRIMARY_BOOK_COUNT = 3

# 音频模块前 4 条是主用，之后新增的是备用（能直接试听的示例音源）
PRIMARY_AUDIO_COUNT = 4

# 「检索可用书库」的候选池：全是公开免费的电子书站 / 公版书库 / 开放教材库。
# 点按钮时会逐个实测（HTTP 200 且页面够大才算可用），通过的才写进书籍网址列表。
BOOK_CANDIDATES = [
    "https://www.gutenberg.org",
    "https://standardebooks.org",
    "https://www.planetebook.com",
    "https://www.gutenberg.net.au",
    "https://www.planetebook.com",
    "https://oll.libertyfund.org",
    "https://etc.usf.edu/lit2go/",
    "https://www.fulltextarchive.com",
    "https://www.authorama.com",
    "https://www.pagebypagebooks.com",
    "https://www.free-ebooks.net",
    "https://www.freebookcentre.net",
    "https://openstax.org",
    "https://open.umn.edu/opentextbooks",
    "https://www.doabooks.org",
    "https://www.oapen.org",
    "https://www.shuge.org",
    "https://www.guoxuedashi.net",
    "https://www.openculture.com/free_ebooks",
    "https://www.ebookdirectory.com",
    "https://www.feedbooks.com",
    "https://manybooks.net",
    "https://openlibrary.org",
    "https://archive.org/details/texts",
]


def _config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    folder = Path(base) / "LazyCrawlerAssistant"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def config_path() -> Path:
    return _config_dir() / "config.json"


def default_download_dir() -> str:
    home = Path.home()
    folder = home / "Downloads"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return str(folder)
    except Exception:
        return str(home)


MODULE_FOLDERS = (("video", "视频"), ("book", "书籍"), ("audio", "音频"))


def dirs_under(base: str):
    """在给定根目录下按模块建三个子目录。"""
    return {key: os.path.join(base, name) for key, name in MODULE_FOLDERS}


class Config:
    def __init__(self):
        self.path = config_path()
        self.libraries = {k: list(v) for k, v in DEFAULT_LIBRARIES.items()}
        # 三个模块各自一个下载目录，默认放在系统下载夹下的「视频 / 书籍 / 音频」
        self.download_dir = default_download_dir()
        self.download_dirs = dirs_under(self.download_dir)
        self.crawl = dict(DEFAULT_CRAWL)
        self.translate = dict(DEFAULT_TRANSLATE)
        self.translate_enabled = True   # 浏览资源时自动把英文标题译成中文
        self.music_sources = dict(DEFAULT_MUSIC_SOURCES)   # 音频模块的音乐源开关
        self.load()

    def download_dir_for(self, key):
        """某个模块该存到哪儿，目录不存在时自动建。"""
        folder = self.download_dirs.get(key) or self.download_dir
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:  # noqa: BLE001
            return self.download_dir
        return folder

    def load(self):
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                libs = data.get("libraries", {})
                for key in self.libraries:
                    value = libs.get(key)
                    if isinstance(value, list):
                        cleaned = [str(x).strip() for x in value if str(x).strip()]
                        # 空列表视为“未配置”，保留内置的免费资源库，避免用户一开就是空白
                        if cleaned:
                            self.libraries[key] = cleaned
                dd = data.get("download_dir")
                if dd and os.path.isdir(str(dd)):
                    self.download_dir = os.path.normpath(str(dd))
                    # 老配置只存了一个总目录，就在它下面按模块分三个子目录
                    self.download_dirs = dirs_under(self.download_dir)
                dirs = data.get("download_dirs")
                if isinstance(dirs, dict):
                    for key in self.download_dirs:
                        value = str(dirs.get(key) or "").strip()
                        # 目录还没建也接受，取用时再创建
                        if value:
                            self.download_dirs[key] = os.path.normpath(value)
                crawl = data.get("crawl")
                if isinstance(crawl, dict):
                    for name, value in crawl.items():
                        if name not in self.crawl:
                            continue
                        if name == "proxy":
                            self.crawl[name] = str(value or "").strip()
                        elif name == "token":
                            self.crawl[name] = str(value or "").strip()
                        else:
                            self.crawl[name] = int(value)
                if "translate_enabled" in data:
                    self.translate_enabled = bool(data.get("translate_enabled"))
                ms = data.get("music_sources")
                if isinstance(ms, dict):
                    for name in self.music_sources:
                        if name in ms:
                            self.music_sources[name] = bool(ms.get(name))
                trans = data.get("translate")
                if isinstance(trans, dict):
                    for name in self.translate:
                        self.translate[name] = str(trans.get(name) or "").strip()
                # 1.3 起书籍模块补了一批免费电子书站，老配置只追加、不覆盖用户自己改的
                if str(data.get("version") or "") < "1.3":
                    for url in DEFAULT_LIBRARIES["book"][PRIMARY_BOOK_COUNT:]:
                        if url not in self.libraries["book"]:
                            self.libraries["book"].append(url)
                # 1.4 起音频模块补了一条能直接试听的示例音源
                if str(data.get("version") or "") < "1.4":
                    for url in DEFAULT_LIBRARIES["audio"][PRIMARY_AUDIO_COUNT:]:
                        if url not in self.libraries["audio"]:
                            self.libraries["audio"].append(url)
        except Exception as exc:  # noqa: BLE001
            print(f"[{APP_NAME}] 读取配置失败，使用默认配置：{exc}")

    def save(self) -> bool:
        data = {
            "version": CONFIG_VERSION,
            "libraries": self.libraries,
            "download_dir": self.download_dir,
            "download_dirs": self.download_dirs,
            "crawl": self.crawl,
            "translate": self.translate,
            "translate_enabled": self.translate_enabled,
            "music_sources": self.music_sources,
        }
        try:
            self.path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[{APP_NAME}] 保存配置失败：{exc}")
            return False
