from pathlib import Path
from typing import Literal

from pydantic import SecretStr

from .Auth import Auth
from .Directlink import Directlink
from .Downloader import Downloader
from .File import File
from .File2 import File2
from .FileList import FileList
from .Offline import Offline
from .Share import Share
from .transfer import BaiduSource, transfer_baidu_directory
from .Uploader import Uploader
from .User import User
from .utils.Constants import API
from .utils.Logger import log


class Pan123OpenAPI:
    """
    123开放接口客户端
    包含用户信息与上传等功能
    """

    def __init__(self, envpath: str | None = None, verbose: bool = False):
        self.API = API
        self.log = log
        self.auth = Auth(envpath=envpath, verbose=verbose)

        self.user = User(self.auth)

        self.userinfo = self.user.userinfo
        if self.userinfo is None:
            raise ValueError("用户未授权,请先完成授权流程")
        self.file = File(self.auth, self.userinfo)
        self.file2 = File2(self.auth, self.userinfo)
        self.uploader = Uploader(self.auth, self.userinfo)
        self.downloader = Downloader(self.auth, self.userinfo)

        log.info(f"已登录用户: {self.userinfo.username} (ID: {self.userinfo.userid}, ISVIP: {self.userinfo.isvip})")
        self.filelist = FileList(self.auth, self.userinfo)
        self.share = Share(self.auth, self.userinfo)
        self.offline = Offline(self.auth, self.userinfo)
        self.directlink = Directlink(self.auth, self.userinfo)

    def transfer_baidu_directory(
        self,
        baidu: BaiduSource,
        source_path: str,
        target_path: str,
        *,
        web_cookie: str | SecretStr | None = None,
        fallback_download: bool = False,
        download_dir: str | Path | None = None,
        delete_after_upload: bool = True,
        duplicate: Literal[1, 2] = 1,
        show_progress: bool = True,
    ) -> dict:
        """把百度源目录的内容递归转存到指定 123 云盘目录。"""
        return transfer_baidu_directory(
            baidu,
            self.filelist,
            self.uploader,
            source_path,
            target_path,
            web_cookie=web_cookie,
            fallback_download=fallback_download,
            download_dir=download_dir,
            delete_after_upload=delete_after_upload,
            duplicate=duplicate,
            show_progress=show_progress,
        )
