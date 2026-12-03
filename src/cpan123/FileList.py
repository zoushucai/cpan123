import hashlib
import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import validate_call
from ratelimit import limits, sleep_and_retry

from .Auth import Auth
from .Downloader import Downloader
from .File import File
from .File2 import File2
from .model.Base import AuthError, Share123FileModel, UserInfoModel
from .utils.Logger import log
from .utils.RateLimiter import RateLimiter


def _remote_parts(path: PurePosixPath) -> tuple[str, ...]:
    parts = path.parts[1:] if path.is_absolute() else path.parts
    if ".." in parts:
        raise ValueError("网盘路径不能包含 ..")
    return parts


def resolve_destination_path(current_path: str, item_path: str, source_path: str | None = None) -> str:
    """将秒传条目放在指定的 123 云盘目录下。

    Args:
        current_path: 123 云盘目标目录。
        item_path: 条目记录中的源文件路径。
        source_path: 秒传清单记录的源目录，可从绝对条目路径中去掉。

    Returns:
        123 云盘的绝对文件路径。

    Raises:
        ValueError: 路径包含上级目录、缺少文件名或超出声明的源目录。
    """
    normalized_item = item_path.replace("\\", "/")
    filename = normalized_item.rsplit("/", 1)[-1]
    if not filename.strip() or filename == ".":
        raise ValueError("秒传路径缺少文件名")
    item = PurePosixPath(normalized_item)
    item_parts = _remote_parts(item)
    destination_parts = _remote_parts(PurePosixPath(current_path.replace("\\", "/")))
    if source_path is not None:
        source_parts = _remote_parts(PurePosixPath(source_path.replace("\\", "/")))
        if item.is_absolute():
            if item_parts[: len(source_parts)] != source_parts:
                raise ValueError("秒传文件超出清单声明的源目录")
            item_parts = item_parts[len(source_parts) :]
    if not item_parts:
        raise ValueError("秒传路径缺少文件名")
    return PurePosixPath("/", *destination_parts, *item_parts).as_posix()


class FileList:
    """封装文件列表相关操作"""

    def __init__(self, auth: Auth, userinfo: UserInfoModel | None = None) -> None:
        self.auth = auth
        self.userinfo = userinfo
        self.file = File(auth, userinfo)
        self.file2 = File2(auth, userinfo)
        self.downloader = Downloader(auth, userinfo)  # 延迟初始化，避免循环依赖
        self._create_limiter = RateLimiter()

    @sleep_and_retry
    @limits(calls=1, period=1)
    def _safe_list_v1(self, **kwargs) -> dict:
        """安全调用 list_v1 方法，遵守速率限制"""
        try:
            return self.file.list_v1(**kwargs)
        except Exception as e:
            log.error(f"safe_list_v1 调用失败: {e}")
            raise ValueError("safe_list_v1 调用失败") from e

    @sleep_and_retry
    @limits(calls=15, period=1)
    def _safe_list_v2(self, **kwargs) -> dict:
        """安全调用 list_v2 方法，遵守速率限制"""
        try:
            return self.file.list_v2(**kwargs)
        except Exception as e:
            log.error(f"safe_list_v2 调用失败: {e}")
            raise ValueError("safe_list_v2 调用失败") from e

    def _safe_create(self, *args, version: Literal[1, 2] = 2, qps: Literal[5, 10] = 5, **kwargs) -> dict:
        """按版本创建文件，并使用实例内持续生效的限流额度。"""
        try:
            if version == 1:
                return self.file.create(*args, qps=qps, **kwargs)
            self._create_limiter.wait(qps)
            return self.file2.create(*args, **kwargs)
        except Exception as e:
            log.error(f"safe_create 调用失败: {e}")
            raise ValueError("safe_create 调用失败") from e

    def _timestamp_ms(self, isformat: bool = True) -> str:
        """生成时间戳"""
        try:
            t = time.time()

            if not isformat:
                return str(int(t * 1000))

            local_time = time.localtime(t)
            return f"{time.strftime('%Y%m%d_%H%M%S', local_time)}_{int(t * 1000) % 1000:03d}"
        except Exception as e:
            log.error(f"生成时间戳失败: {e}")
            return str(int(time.time() * 1000))

    def _shrink_name(self, path: Path, max_bytes: int = 150) -> tuple[Path, bool]:
        name = path.name
        if len(name.encode("utf-8")) <= max_bytes:
            return path, False

        suffix = path.suffix
        stem = path.stem
        hash_suffix = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        reserve = len(suffix.encode("utf-8")) + len(hash_suffix.encode("utf-8")) + 1
        remain_bytes = max_bytes - reserve
        remain_bytes = max(remain_bytes, 12)  # 保留部分原始信息
        trimmed_stem = stem.encode("utf-8")[:remain_bytes].decode("utf-8", errors="ignore")
        new_name = f"{trimmed_stem}_{hash_suffix}{suffix}"
        return path.with_name(new_name), True

    def _save_json_safely(self, data: dict[str, Any], json_path: Path) -> bool:
        """安全保存 JSON 文件"""
        try:
            safe_path, truncated = self._shrink_name(json_path)

            # 确保目录存在
            safe_path.parent.mkdir(parents=True, exist_ok=True)

            # 使用临时文件避免写入过程中断导致文件损坏
            temp_path = safe_path.with_suffix(".tmp")

            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2, default=str)

            # 重命名临时文件为目标文件（原子操作）
            temp_path.rename(safe_path)
            if truncated:
                log.warning(f"文件名过长，已截断保存为: {safe_path.name}")
            return True

        except OSError as e:
            log.error(f"文件IO错误: {e}")
            return False
        except Exception as e:
            log.error(f"保存JSON文件失败: {e}")
            return False

    @validate_call
    def get_file_list_v1(self, parent_id: int, max_tries: int = 20, search_data: str | None = None) -> dict:
        """
        获取指定目录的全部文件（分页，兼容字段，支持搜索）,
        并同时返回 fileId 和 fileID, 官方 V1 返回的是 fileID, V2 返回的是 fileId

        Args:
            parent_id: 目录 ID
            max_tries: 最大重试次数
            search_data: 搜索关键字（可选）
        """
        page = 1
        tries = 0
        resjsons = {"code": 0, "message": "ok", "data": {"total": 0, "fileList": []}}

        while tries < max_tries:
            try:
                resjson = self._safe_list_v1(
                    parentFileId=parent_id,
                    page=page,
                    limit=100,
                    orderBy="file_id",
                    orderDirection="asc",
                    trashed=False,
                    searchData=search_data,
                )

                if (
                    not resjson
                    or resjson.get("code") != 0
                    or "data" not in resjson
                    or not isinstance(resjson["data"], dict)
                ):
                    tries += 1
                    log.warning(f"v1接口响应异常: {resjson}，重试中... (尝试 {tries}/{max_tries})")
                    time.sleep(2 * (tries + 1))
                    continue

                file_list = resjson.get("data", {}).get("fileList", [])
                total = resjson.get("data", {}).get("total", 0)
                if not isinstance(file_list, list):
                    tries += 1
                    log.warning(f"v1 fileList 不是列表类型: {type(file_list)}，重试中... (尝试 {tries}/{max_tries})")
                    time.sleep(2)
                    continue

                if not file_list and page == 1:
                    log.warning(f"目录 {parent_id} 为空目录")
                    return resjsons

                # 字段兼容处理：fileID -> fileId
                for item in file_list:
                    if "fileID" in item and "fileId" not in item:
                        # V1 返回的是 fileID
                        item["fileId"] = item["fileID"]

                tries = 0
                resjsons["data"]["total"] += len(file_list)
                resjsons["data"]["fileList"].extend(file_list)
                if resjsons["data"]["total"] >= total:
                    log.info(f"目录 {parent_id} 分页获取完成，共 {page} 页，{len(resjsons['data']['fileList'])} 个文件")
                    break

                page += 1

            except Exception as e:
                tries += 1
                log.error(f"v1获取文件列表异常: {e}，重试中... (尝试 {tries}/{max_tries})")
                time.sleep(2 * (tries + 1))
                continue

        if tries >= max_tries:
            log.error(f"目录 {parent_id} 获取失败，已达到最大重试次数")
            return {
                "code": -1,
                "message": "获取失败",
                "data": {"total": 0, "fileList": []},
            }

        return resjsons

    @validate_call
    def get_file_list_v2(
        self,
        parent_id: int,
        max_tries: int = 20,
        search_data: str | None = None,
        search_mode: int | None = None,
    ) -> dict:
        """
        获取指定目录的全部文件（分页，兼容字段，支持搜索/模式）,
        并同时返回 fileId 和 fileID, 官方 V1 返回的是 fileID, V2 返回的是 fileId

        Args:
            parent_id: 目录 ID
            max_tries: 最大重试次数
            search_data: 搜索关键字（可选）
            search_mode: 搜索模式（可选）


        """
        last_file_id = None
        tries = 0
        resjsons = {"code": 0, "message": "ok", "data": {"total": 0, "fileList": []}}

        while tries < max_tries:
            try:
                resjson = self._safe_list_v2(
                    parentFileId=parent_id,
                    limit=100,
                    searchData=search_data,
                    searchMode=search_mode,
                    lastFileId=last_file_id,
                )
                # 如果是 429 代表被限流，等待后重试
                if resjson and resjson.get("code") == 429:
                    time.sleep(0.9 + tries * 2)
                    tries += 1
                    continue

                if (
                    not resjson
                    or resjson.get("code") != 0
                    or "data" not in resjson
                    or not isinstance(resjson["data"], dict)
                ):
                    tries += 1
                    # log.warning(f"v2接口响应异常: {resjson}，重试中... (尝试 {tries}/{max_tries})")
                    time.sleep(2 * (tries + 1))
                    continue

                data = resjson["data"]
                file_list = data.get("fileList", [])
                if not isinstance(file_list, list):
                    tries += 1
                    # log.warning(f"v2 fileList 不是列表类型: {type(file_list)}，重试中... (尝试 {tries}/{max_tries})")
                    time.sleep(2)
                    continue

                if not file_list and last_file_id is None:
                    # log.warning(f"目录 {parent_id} (v2) 为空目录")
                    return resjsons

                # 字段兼容处理：fileId -> fileID
                for item in file_list:
                    if "fileId" in item and "fileID" not in item:
                        # V2 返回的是 fileId
                        item["fileID"] = item["fileId"]

                tries = 0
                resjsons["data"]["fileList"].extend(file_list)
                resjsons["data"]["total"] += len(file_list)

                last_file_id = data.get("lastFileId", -1)
                if last_file_id == -1:
                    # log.info(f"目录 {parent_id} (v2) 分页获取完成，共 {len(resjsons['data']['fileList'])} 个文件")
                    break

            except Exception:
                tries += 1
                # log.error(f"v2获取文件列表异常: {e}，重试中... (尝试 {tries}/{max_tries})")
                time.sleep(2 * (tries + 1))
                continue

        if tries >= max_tries:
            # log.error(f"目录 {parent_id} (v2) 获取失败，已达到最大重试次数")
            return {
                "code": -1,
                "message": "获取失败",
                "data": {"total": 0, "fileList": []},
            }

        return resjsons

    @validate_call
    def recursive_list_v1(
        self,
        parent_id: int,
        save_dir: str = "./output",
        current_path: str = "",
        verbose: bool = False,
        depth: int = 0,
    ) -> None:
        """
        递归遍历目录并保存每一级目录的文件列表为 JSON，
        并给每一个文件/目录添加 fullpath 字段。

        Args:
            parent_id: 目录 ID
            save_dir: 保存 JSON 文件的目录
            current_path: 当前目录的路径（用于递归）
            verbose: 是否打印详细信息
            depth: 递归深度（内部使用）

        Returns:
            None
        """
        # 防止递归过深
        if depth > 1000:
            log.error(f"递归深度超过限制: {depth}，停止处理目录 {parent_id}")
            return

        try:
            # 确保保存目录存在
            Path(save_dir).mkdir(parents=True, exist_ok=True)

            # 1) 获取当前目录内容
            file_data = self.get_file_list_v1(parent_id)

            # 检查获取结果
            if file_data.get("code") != 0:
                log.error(f"获取目录 {parent_id} 内容失败: {file_data.get('message')}")
                return

            items = file_data["data"]["fileList"]

            # 2) 给每一个 item 添加 fullpath
            for item in items:
                try:
                    filename = item.get("filename", "")
                    if not filename:
                        log.warning(f"目录 {parent_id} 中存在无文件名的项: {item}")
                        continue

                    if current_path:
                        item["fullpath"] = f"{current_path}/{filename}"
                    else:
                        item["fullpath"] = f"/{filename}"
                except Exception as e:
                    log.error(f"处理文件项失败: {item}, 错误: {e}")
                    continue

            # 3) 保存 JSON 文件
            timestamp = self._timestamp_ms()
            # 使用更安全的文件名
            safe_path = current_path.replace("/", "_").replace("\\", "_") or "root"
            if len(safe_path) > 80:
                safe_path = safe_path[:80]  # 限制文件名长度
            json_filename = f"{timestamp}_{parent_id}_{safe_path}.json"
            json_path = Path(save_dir) / json_filename

            if self._save_json_safely(file_data, json_path):
                if verbose:
                    log.info(f"路径: {current_path or '/'} => {json_path.name}, 共 {len(items)} 项")
            else:
                log.error(f"保存目录 {parent_id} 的JSON文件失败")
                # 不立即返回，继续尝试递归子目录

            # 4) 递归进入子目录
            dir_items = [item for item in items if item.get("type") == 1]

            for item in dir_items:
                try:
                    sub_id = item.get("fileID")
                    sub_path = item.get("fullpath")

                    if not sub_id:
                        log.warning(f"子目录项缺少 fileID: {item}")
                        continue

                    self.recursive_list_v1(
                        sub_id,
                        save_dir,
                        current_path=sub_path,
                        verbose=verbose,
                        depth=depth + 1,
                    )

                except Exception as e:
                    log.error(f"递归处理子目录失败: {item}, 错误: {e}")
                    continue

        except KeyboardInterrupt:
            log.info("用户中断操作")
            raise
        except Exception as e:
            log.error(f"处理目录 {parent_id} 时发生未预期异常: {e}")
            # 可以选择记录错误但继续处理其他目录

    @validate_call
    def recursive_list_v2(
        self,
        parent_id: int,
        save_dir: str = "./output",
        current_path: str = "",
        verbose: bool = False,
        depth: int = 0,
        max_workers: int = 5,
    ) -> None:
        """
        递归遍历目录并保存每一级目录的文件列表为 JSON，
        并给每一个文件/目录添加 fullpath 字段。

        Args:
            parent_id: 目录 ID
            save_dir: 保存 JSON 文件的目录
            current_path: 当前目录的路径（用于递归）
            verbose: 是否打印详细信息
            depth: 递归深度（内部使用）
            max_workers: 并发 worker 数量，<=1 时退化为串行
        Returns:
            None
        """
        # 防止递归过深
        if depth > 1000:
            log.error(f"递归深度超过限制: {depth}，停止处理目录 {parent_id}")
            return

        worker_count = max(1, max_workers)

        try:
            Path(save_dir).mkdir(parents=True, exist_ok=True)

            def process_directory(dir_id: int, path: str, current_depth: int) -> list[tuple[int, str, int]]:
                if current_depth > 1000:
                    log.error(f"递归深度超过限制: {current_depth}，停止处理目录 {dir_id}")
                    return []

                try:
                    file_data = self.get_file_list_v2(dir_id)

                    if file_data.get("code") != 0:
                        log.error(f"获取目录 {dir_id} 内容失败: {file_data.get('message')}")
                        return []

                    items = file_data["data"]["fileList"]

                    for item in items:
                        try:
                            filename = item.get("filename", "")
                            if not filename:
                                log.warning(f"目录 {dir_id} 中存在无文件名的项: {item}")
                                continue

                            if path:
                                item["fullpath"] = f"{path}/{filename}"
                            else:
                                item["fullpath"] = f"/{filename}"
                        except Exception as exc:
                            log.error(f"处理文件项失败: {item}, 错误: {exc}")
                            continue

                    timestamp = self._timestamp_ms()
                    safe_path = path.replace("/", "_").replace("\\", "_") or "root"
                    if len(safe_path) > 80:
                        safe_path = safe_path[:80]
                    json_filename = f"{timestamp}_{dir_id}_{safe_path}.json"
                    json_path = Path(save_dir) / json_filename

                    if self._save_json_safely(file_data, json_path):
                        if verbose:
                            log.info(f"路径: {path or '/'} => {json_path.name}, 共 {len(items)} 项")
                    else:
                        log.error(f"保存目录 {dir_id} 的JSON文件失败")

                    dir_items = [item for item in items if item.get("type") == 1]
                    children: list[tuple[int, str, int]] = []
                    for item in dir_items:
                        try:
                            sub_id = item.get("fileId")
                            sub_path = item.get("fullpath")

                            if not sub_id:
                                log.warning(f"子目录项缺少 fileId: {item}")
                                continue

                            children.append((sub_id, sub_path, current_depth + 1))
                        except Exception as exc:
                            log.error(f"递归处理子目录失败: {item}, 错误: {exc}")
                            continue

                    return children

                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    log.error(f"处理目录 {dir_id} 时发生未预期异常: {exc}")
                    return []

            if worker_count == 1:
                stack = [(parent_id, current_path, depth)]
                while stack:
                    dir_id, path, current_depth = stack.pop()
                    stack.extend(process_directory(dir_id, path, current_depth))
                return

            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                future_map: dict[Any, tuple[int, str, int]] = {}
                first_future = executor.submit(process_directory, parent_id, current_path, depth)
                future_map[first_future] = (parent_id, current_path, depth)

                while future_map:
                    done, _ = wait(set(future_map.keys()), return_when=FIRST_COMPLETED)
                    for fut in done:
                        task_meta = future_map.pop(fut)
                        try:
                            child_tasks = fut.result()
                        except KeyboardInterrupt:
                            raise
                        except Exception as exc:
                            log.error(f"目录 {task_meta[0]} 并发任务执行失败: {exc}")
                            continue

                        for child in child_tasks:
                            new_future = executor.submit(process_directory, *child)
                            future_map[new_future] = child

        except KeyboardInterrupt:
            log.info("用户中断操作")
            raise
        except Exception as e:
            log.error(f"处理目录 {parent_id} 时发生未预期异常: {e}")
            # 可以选择记录错误但继续处理其他目录

    @validate_call
    def rapid(
        self,
        data: dict,
        current_path: str = "/",
        duplicate: Literal[1, 2] = 1,
        *,
        version: Literal[1, 2] = 2,
        qps: Literal[5, 10] = 5,
    ) -> dict:
        """通过 MD5 尝试单文件或批量秒传，未命中时不上传文件内容。

        Args:
            data: 单文件字典，或包含 list/data/files 列表及可选 commonPath 的字典。
            current_path: 当前路径（可选）
            duplicate: 文件处理策略(1保留两者,新文件名自动添加后缀,2覆盖原文件)
            version: 创建文件接口版本，1 使用 V1，2 使用 V2，默认 2。
            qps: 所选接口的每秒调用上限，只能为 5 或 10，默认 5；本方法的重试也计入额度。

        Returns:
            dict: 秒传结果统计 {"results": [...], "success_count": int, "failure_count": int}
        """
        source_path = None
        if all(key in data for key in ("etag", "size", "path")):
            items = [data]
        else:
            for key in ("list", "data", "files"):
                items = data.get(key)
                if isinstance(items, list):
                    break
            else:
                raise ValueError("data 格式不正确，需包含 etag/size/path 或 list/data/files 字段")
            source_path = data.get("commonPath")
            if source_path is not None and not isinstance(source_path, str):
                raise ValueError("commonPath 必须为网盘路径字符串")

        results = [
            self._upload_one(item, current_path, duplicate, version=version, qps=qps, source_path=source_path)
            for item in items
        ]
        success_count = sum(1 for r in results if r)
        failure_count = len(results) - success_count
        return {
            "results": results,
            "success_count": success_count,
            "failure_count": failure_count,
        }

    def _create_rapid_task(
        self,
        item: Share123FileModel,
        full_path: str,
        duplicate: Literal[1, 2],
        *,
        version: Literal[1, 2] = 2,
        qps: Literal[5, 10] = 5,
    ) -> dict:
        """提交秒传创建请求，返回最后一次明确的接口响应。"""
        retries = 0
        while True:
            response = self._safe_create(
                parentFileID=0,
                filename=full_path,
                size=int(item.size),
                etag=str(item.etag),
                duplicate=duplicate,
                containDir=True,
                version=version,
                qps=qps,
            )
            if not isinstance(response, dict):
                raise TypeError("秒传创建没有返回有效响应")
            if response.get("code") not in (401, 429, 5000, 1) or retries == 2:
                return response
            retries += 1
            time.sleep(1)

    def _upload_one(
        self,
        item_data: dict,
        current_path: str,
        duplicate: Literal[1, 2],
        *,
        version: Literal[1, 2] = 2,
        qps: Literal[5, 10] = 5,
        source_path: str | None = None,
    ) -> bool:
        """尝试秒传单个文件，只有明确复用且具有有效文件 ID 才算成功。"""
        try:
            item = Share123FileModel.model_validate(item_data)
            full_path = resolve_destination_path(current_path, item.path, source_path)
            response = self._create_rapid_task(item, full_path, duplicate, version=version, qps=qps)
            result = response.get("data")
            if response.get("code") != 0 or not isinstance(result, dict):
                return False
            file_id = result.get("fileID")
            return (
                result.get("reuse") is True
                and isinstance(file_id, int)
                and not isinstance(file_id, bool)
                and file_id > 0
            )
        except (AuthError, TypeError, ValueError) as error:
            log.error(f"秒传文件失败: {item_data}, 错误: {error}")
            return False

    @validate_call
    def ensure_remote_dir(self, path: str | Path | PurePosixPath, verbose: bool = True) -> int:
        """根据云端路径递归获取或创建目录，返回最终目录 `fileId`。

        Args:
            path: 云端目录路径，形如 "a/b/c"，可带或不带首尾 `/`
            verbose: 是否打印详细信息

        Returns:
            int: 最终目录的 fileId, 根目录为 0, 若创建失败则抛出异常
        """
        if isinstance(path, PurePosixPath):
            normalized = path
        elif isinstance(path, Path | str):
            normalized = PurePosixPath(path)
        else:
            raise ValueError("path 参数必须是 str, Path 或 PurePosixPath 类型")

        parts = [p for p in normalized.as_posix().strip("/").split("/") if p]
        if not parts:
            return 0

        current_parent = 0
        for part in parts:
            found_id: int | None = None
            found_id = self._get_file_list_v2_by_part(parent_id=current_parent, part=part, is_dir=True)
            if found_id is None:
                # 创建目录
                mk = self.file.mkdir(name=part, parentID=current_parent, verbose=verbose)
                mk_data = mk.get("data", {}) if isinstance(mk, dict) else {}
                dir_id = mk_data.get("dirID")
                if dir_id is None:
                    raise RuntimeError(f"mkdir failed or returned no dirID: {mk}")
                current_parent = int(dir_id)
                if verbose:
                    log.info(f"目录不存在，已创建: {part} -> ID: {current_parent})")
            else:
                if verbose:
                    log.info(f"目录已存在: {part} -> ID: {found_id})")
                current_parent = found_id

        return current_parent

    def _find_in_list_by_name(self, file_list: list[dict], name: str, is_dir: bool = False) -> int | None:
        """在文件列表中按名称查找文件或目录，返回匹配的字典或 None

        type 是否为目录, 1 表示目录，0 表示文件,  trashed 该文件是否在回收站, 1表示在回收站, 0 表示不在回收站
        """
        ctype = 1 if is_dir else 0  #
        for item in file_list:
            if item.get("filename") == name and int(item.get("trashed", 0)) == 0 and item.get("type") == ctype:
                fid = item.get("fileId") or item.get("fileID")
                return int(fid) if fid is not None else None

        return None

    @validate_call
    def _get_file_list_v2_by_part(
        self,
        parent_id: int,
        part: str,
        is_dir: bool,
        max_tries: int = 20,
    ) -> int | None:
        """
        获取指定目录的全部文件（分页，兼容字段，支持搜索/模式）,
        并同时返回 fileId 和 fileID, 官方 V1 返回的是 fileID, V2 返回的是 fileId

        Args:
            parent_id: 目录 ID
            max_tries: 最大重试次数
            part: 找到指定的文件名
            is_dir: 是否是目录



        """
        last_file_id = None
        tries = 0

        while tries < max_tries:
            try:
                resjson = self._safe_list_v2(
                    parentFileId=parent_id,
                    limit=100,
                    searchData=None,
                    searchMode=None,
                    lastFileId=last_file_id,
                )
                # 如果是 429 代表被限流，等待后重试
                if resjson and resjson.get("code") == 429:
                    time.sleep(0.9 + tries * 2)
                    tries += 1
                    continue

                if (
                    not resjson
                    or resjson.get("code") != 0
                    or "data" not in resjson
                    or not isinstance(resjson["data"], dict)
                ):
                    tries += 1
                    time.sleep(2 * (tries + 1))
                    continue

                data = resjson.get("data", {})
                file_list = data.get("fileList", [])
                if not isinstance(file_list, list):
                    tries += 1
                    time.sleep(2)
                    continue

                found_id = self._find_in_list_by_name(file_list, part, is_dir)
                if found_id is not None:
                    return found_id

                tries = 0
                last_file_id = data.get("lastFileId", -1)
                if last_file_id == -1:
                    # 目录遍历完毕，未找到
                    return None

            except Exception:
                tries += 1
                # log.error(f"v2获取文件列表异常: {e}，重试中... (尝试 {tries}/{max_tries})")
                time.sleep(2 * (tries + 1))
                continue

        if tries >= max_tries:
            # log.error(f"目录 {parent_id} (v2) 获取失败，已达到最大重试次数")
            return None

        return None
