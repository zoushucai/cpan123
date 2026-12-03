"""按原有目录结构把百度网盘文件转入 123 云盘。"""

import re
from os.path import samestat
from pathlib import Path, PurePosixPath
from tempfile import mkdtemp
from typing import Literal, Protocol

from loguru import logger
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, SecretStr

from .FileList import FileList, resolve_destination_path
from .model.Base import AuthError, Share123FileModel
from .Uploader import Uploader, is_valid_preupload


class _BaiduFileList(Protocol):
    def get_file_list(self, *, path: str, recursion: Literal[0, 1], limit: int) -> dict: ...

    def toshare123_v2(self, data: dict, *, source_path: str, web_cookie: str | SecretStr | None) -> dict: ...


class _BaiduDownloader(Protocol):
    def download_for_transfer(
        self,
        fs_id: int,
        filebd: str,
        size: int,
        md5: str,
        output_path: str | Path,
        *,
        web_cookie: str | SecretStr | None = None,
    ) -> Path: ...


class BaiduSource(Protocol):
    """百度网盘客户端在跨盘转存中提供的接口。"""

    @property
    def filelist(self) -> _BaiduFileList: ...

    @property
    def downfile(self) -> _BaiduDownloader: ...


class _SourceEntry(BaseModel):
    path: str
    isdir: int = Field(ge=0, le=1)
    fs_id: PositiveInt | None = None
    size: NonNegativeInt | None = None


def _read_tree(source: _BaiduFileList, root: PurePosixPath) -> tuple[list[dict], list[PurePosixPath]]:
    """逐目录列出完整树，收集文件及确认没有子项的目录。"""
    directories = [root]
    seen = {root}
    files = []
    empty = []
    for directory in directories:
        data = source.get_file_list(path=directory.as_posix(), recursion=0, limit=1000)
        rows = data.get("list")
        if data.get("errno") != 0 or data.get("has_more", 0) not in (0, "0") or not isinstance(rows, list):
            raise RuntimeError(f"未取得完整的百度目录列表: {directory}")
        has_children = False
        for row in rows:
            entry = _SourceEntry.model_validate(row)
            path = PurePosixPath(entry.path)
            if path == directory and entry.isdir:
                continue
            if path.parent != directory or path in seen or ".." in path.parts or "\\" in entry.path:
                raise ValueError(f"百度目录返回了重复或不在当前目录下的条目: {entry.path}")
            seen.add(path)
            has_children = True
            if entry.isdir:
                directories.append(path)
            elif entry.fs_id is None or entry.size is None:
                raise ValueError(f"百度文件缺少 fs_id 或字节数: {entry.path}")
            else:
                files.append({**row, "path": path.as_posix(), "fs_id": entry.fs_id, "size": entry.size})
        if not has_children:
            empty.append(directory)
    return files, empty


def _has_file_id(data: dict) -> bool:
    file_id = data.get("fileID")
    return type(file_id) is int and file_id > 0


def _upload_after_miss(
    downloader: _BaiduDownloader,
    uploader: Uploader,
    item: Share123FileModel,
    fs_id: int,
    data: dict,
    *,
    relative_path: PurePosixPath,
    download_dir: Path | None,
    delete_after_upload: bool,
    web_cookie: str | SecretStr | None,
    show_progress: bool,
) -> tuple[bool, Path | None]:
    """使用原预上传任务，并只清理本次创建且已上传的文件。"""
    temp_dir = Path(mkdtemp(prefix="baidu-123-")) if download_dir is None else None
    if temp_dir is not None:
        local = temp_dir / "payload"
    else:
        assert download_dir is not None
        local = download_dir.joinpath(*relative_path.parts)
        if not local.resolve().is_relative_to(download_dir) or local.is_symlink():
            raise ValueError("下载路径超出指定目录，或指向符号链接")
        local.parent.mkdir(parents=True, exist_ok=True)

    downloaded_stat = None
    completed = False
    try:
        if not local.exists():
            downloader.download_for_transfer(fs_id, item.path, int(item.size), item.etag, local, web_cookie=web_cookie)
            downloaded_stat = local.lstat()
        uploaded = uploader.upload_prepared_file(
            local,
            data,
            expected_md5=item.etag,
            expected_size=int(item.size),
            show_progress=show_progress,
        )
        completed = uploaded.get("completed") is True and _has_file_id(uploaded)
    except (AuthError, OSError, RuntimeError, ValueError) as error:
        logger.warning(f"下载上传回退失败: {item.path}（{type(error).__name__}）")
    finally:
        if completed and delete_after_upload and downloaded_stat is not None:
            try:
                if samestat(local.lstat(), downloaded_stat):
                    local.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning(f"文件已上传，清理本地副本失败: {local}")
        if temp_dir is not None and not local.exists():
            try:
                temp_dir.rmdir()
            except OSError:
                logger.warning(f"清理临时目录失败: {temp_dir}")
    return completed, local if local.is_file() else None


def transfer_baidu_directory(
    baidu: BaiduSource,
    filelist: FileList,
    uploader: Uploader,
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
    """递归转存文件和空目录，秒传未命中时可复用原任务上传。"""
    root = PurePosixPath(source_path)
    target = PurePosixPath("/" + target_path.replace("\\", "/").lstrip("/"))
    if root.anchor != "/" or ".." in root.parts or "\\" in source_path:
        raise ValueError("百度源目录须为绝对网盘路径，且不得包含 ..")
    if not target_path.strip() or ".." in target.parts or duplicate not in (1, 2):
        raise ValueError("指定的 123 目标目录或同名策略不合法")
    local_root = Path(download_dir).expanduser().resolve() if download_dir is not None else None

    entries, empty = _read_tree(baidu.filelist, root)
    by_path = {row["path"]: row for row in entries}
    exported = baidu.filelist.toshare123_v2(
        {"errno": 0, "list": entries}, source_path=root.as_posix(), web_cookie=web_cookie
    )
    records = [Share123FileModel.model_validate(row) for row in exported["files"]]
    if len(records) != len(by_path) or {item.path for item in records} != by_path.keys():
        raise ValueError("秒传清单与百度目录清单不一致")

    jobs = []
    for item in records:
        entry = by_path[item.path]
        if not re.fullmatch(r"[0-9a-f]{32}", item.etag) or int(item.size) != entry["size"]:
            raise ValueError(f"秒传清单中的字节数或整文件 MD5 无效: {item.path}")
        destination = resolve_destination_path(target.as_posix(), item.path, root.as_posix())
        jobs.append((item, entry["fs_id"], destination))

    directory_failures = []
    for directory in empty:
        destination = (
            target.as_posix()
            if directory == root
            else resolve_destination_path(target.as_posix(), directory.as_posix(), root.as_posix())
        )
        try:
            filelist.ensure_remote_dir(destination, verbose=False)
        except (AuthError, OSError, RuntimeError, ValueError) as error:
            directory_failures.append(destination)
            logger.warning(f"创建 123 空目录失败: {destination}（{type(error).__name__}）")

    results = []
    for item, fs_id, destination in jobs:
        status = "failed"
        retained = None
        try:
            response = filelist._create_rapid_task(item, destination, duplicate)
            data = response.get("data")
            if response.get("code") == 0 and isinstance(data, dict):
                if data.get("reuse") is True and _has_file_id(data):
                    status = "reused"
                elif data.get("reuse") is False:
                    if not fallback_download:
                        status = "missed"
                    elif is_valid_preupload(data):
                        completed, retained = _upload_after_miss(
                            baidu.downfile,
                            uploader,
                            item,
                            fs_id,
                            data,
                            relative_path=PurePosixPath(item.path).relative_to(root),
                            download_dir=local_root,
                            delete_after_upload=delete_after_upload,
                            web_cookie=web_cookie,
                            show_progress=show_progress,
                        )
                        if completed:
                            status = "uploaded"
                    else:
                        logger.warning(f"123 未返回可用的预上传任务: {destination}")
            else:
                logger.warning(f"123 创建文件失败: {destination}（code={response.get('code')}）")
        except (AuthError, OSError, RuntimeError, ValueError) as error:
            logger.warning(f"转存失败: {destination}（{type(error).__name__}）")
        result = {"source_path": item.path, "target_path": destination, "status": status}
        if retained is not None:
            result["local_path"] = str(retained)
        results.append(result)

    reused = sum(row["status"] == "reused" for row in results)
    uploaded = sum(row["status"] == "uploaded" for row in results)
    missed = sum(row["status"] == "missed" for row in results)
    return {
        "results": results,
        "success_count": reused + uploaded,
        "reused_count": reused,
        "uploaded_count": uploaded,
        "missed_count": missed,
        "failure_count": len(results) - reused - uploaded - missed,
        "empty_directory_count": len(empty) - len(directory_failures),
        "directory_failures": directory_failures,
    }
