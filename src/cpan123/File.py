"""V1 文件管理与创建文件接口。"""

from typing import Annotated, Literal

from pydantic import Field, validate_call

from .Auth import Auth
from .model.Base import UserInfoModel
from .utils import API, log
from .utils.RateLimiter import RateLimiter


class File:
    """123 文件上传 V1 接口封装类"""

    def __init__(self, auth: Auth, userinfo: UserInfoModel | None = None) -> None:
        """初始化 File 客户端

        Args:
            auth (Auth): 已授权的 Auth 实例
        """
        self.auth = auth
        self.userinfo = userinfo
        self._create_limiter = RateLimiter()

    @validate_call
    def create(
        self,
        parentFileID: int = Field(..., ge=0),
        filename: str = Field(..., min_length=1),
        etag: str = Field(..., pattern=r"^[0-9a-fA-F]{32}$"),
        size: int = Field(..., gt=0, le=10 * 1024 * 1024 * 1024),
        *,
        duplicate: Literal[1, 2] = 1,
        containDir: bool = False,
        qps: Literal[5, 10] = 5,
    ) -> dict:
        """创建 V1 上传任务，并尝试通过 MD5 秒传。

        Args:
            parentFileID: 父目录 ID，根目录为 0。
            filename: 文件名；containDir 为 True 时可包含云端目录路径。
            etag: 文件的 32 位十六进制 MD5，需由调用者提供。
            size: 文件字节数，最大 10GB。
            duplicate: 同名策略，1 保留两者，2 覆盖原文件。
            containDir: filename 是否包含目录路径。
            qps: 当前实例创建文件的每秒调用上限，只能为 5 或 10，默认 5。

        Returns:
            原始接口响应。code 为 0 且 data.reuse 为 True 时秒传成功，
            data.fileID 为生成的文件 ID；未命中时返回预上传信息，不继续上传分片。
        """
        data = {
            "parentFileID": parentFileID,
            "filename": filename,
            "etag": etag,
            "size": size,
            "duplicate": duplicate,
            "containDir": containDir,
        }
        self._create_limiter.wait(qps)
        return self.auth.request_json("POST", API.FilePath.CREATE, json=data)

    @validate_call
    def mkdir(self, name: str, parentID: int, verbose: bool = True) -> dict:
        """创建目录
        Args:
            name (str): 目录名称
            parentID (int): 父目录ID
        """
        data = {
            "name": name,
            "parentID": parentID,
        }
        return self.auth.request_json("POST", API.FilePath.MKDIR, json=data, verbose=verbose)

    @validate_call
    def name(
        self,
        fileId: int,
        fileName: str,
    ) -> dict:
        """单个文件重命名

        Args:
            fileId (int): 文件ID
            fileName (str): 新文件名

        """
        data = {
            "fileID": fileId,
            "fileName": fileName,
        }
        return self.auth.request_json("PUT", API.FilePath.NAME, json=data)

    @validate_call
    def rename(
        self,
        renameList: list[str],
    ) -> dict:
        """批量重命名文件,最多支持同时30个文件重命名

        Args:
            renameList (list): 重命名列表,格式为 [14705301|测试文件重命名","14705306|测试文件重命名.mp4"]

        """
        if len(renameList) > 30:
            raise ValueError("renameList 参数长度最大不超过 30,请修改后重试")
        # 检查格式
        for item in renameList:
            if "|" not in item or len(item.split("|")) != 2:
                raise ValueError(f"renameList 参数格式错误: {item}, 正确格式为 fileID|新文件名,请修改后重试")
        return self.auth.request_json("POST", API.FilePath.RENAME, json={"renameList": renameList})

    @validate_call
    def trash(
        self,
        fileIDs: list[int],
    ) -> dict:
        """删除的文件,会放入回收站中

        Args:
            fileIDs (list[int]): 文件id数组,一次性最大不能超过 100 个文件

        """
        if len(fileIDs) > 100:
            raise ValueError("fileIDs 参数长度最大不超过 100,请修改后重试")
        return self.auth.request_json("POST", API.FilePath.TRASH, json={"fileIDs": fileIDs})

    @validate_call
    def delete(
        self,
        fileIDs: list[int],
    ) -> dict:
        """彻底删除文件前,文件必须要在回收站中,否则无法删除

        Args:
            fileIDs (list): 文件id数组,参数长度最大不超过 100

        """
        if len(fileIDs) > 100:
            raise ValueError("fileIDs 参数长度最大不超过 100,请修改后重试")
        return self.auth.request_json("POST", API.FilePath.DELETE, json={"fileIDs": fileIDs})

    @validate_call
    def recover(
        self,
        fileIDs: list[int],
    ) -> dict:
        """将回收站的文件恢复至删除前的位置

        Args:
            fileIDs (list): 文件id数组,一次性最大不能超过 100 个文件

        """
        if len(fileIDs) > 100:
            raise ValueError("fileIDs 参数长度最大不超过 100,请修改后重试")
        data = {
            "fileIDs": fileIDs,
        }
        return self.auth.request_json("POST", API.FilePath.RECOVER, json=data)

    @validate_call
    def recover_by_path(
        self,
        fileIDs: list[int],
        parentFileID: int = 0,
    ) -> dict:
        """将回收站的文件恢复至删除前的位置

        Args:
            fileIDs (list): 文件id数组,一次性最大不能超过 100 个文件

        """
        if len(fileIDs) > 100:
            raise ValueError("fileIDs 参数长度最大不超过 100,请修改后重试")
        data = {
            "fileIDs": fileIDs,
            "parentFileID": parentFileID,
        }
        return self.auth.request_json("POST", API.FilePath.RECOVER_BY_PATH, json=data)

    @validate_call
    def detail(
        self,
        fileID: int,
    ) -> dict:
        """获取单个文件详情

        Args:
            fileID (int): 文件ID

        """
        return self.auth.request_json("GET", API.FilePath.DETAIL, params={"fileID": fileID})

    @validate_call
    def infos(
        self,
        fileIds: list[int],
    ) -> dict:
        """获取多个文件详情

        Args:
            fileIds (list): 文件ID列表

        """
        return self.auth.request_json("POST", API.FilePath.INFOS, json={"fileIds": fileIds})

    @validate_call
    def list_v2(
        self,
        parentFileId: int,
        limit: int = 100,
        searchData: str | None = None,
        searchMode: int | None = 0,
        lastFileId: int | None = None,
        isTrashed: bool = True,
    ) -> dict:
        """获取文件列表(V2版本, v1弃用)

        此接口查询结果包含回收站的文件，需自行根据字段trashed判断处理

        Args:
            parentFileId (int): 文件夹ID,根目录传 0
            limit (int): 每页文件数量,最大不超过100
            searchData (str, optional):搜索关键字将无视文件夹ID参数. 将会进行全局查找
            searchMode (int, optional): 搜索模式,0:模糊搜索,1:精确搜索,默认为0
            lastFileId (int, optional): 翻页查询时需要填写
            isTrashed (bool): 是否包含回收站文件,默认包含 (官方是包含的), 保持与官网一致

        """
        if limit > 100 or limit < 0:
            raise ValueError("limit 参数最大值为 100,请修改后重试")
        params = {
            "parentFileId": parentFileId,
            "limit": limit,
            "searchData": searchData,
            "searchMode": searchMode,
            "lastFileId": lastFileId,
        }
        resp = self.auth.request_json("GET", API.FilePath.LIST_V2, params=params)
        # 不能要回收站的文件
        if isTrashed:
            return resp
        # 前提 fileList 存在
        try:
            if (
                resp
                and isinstance(resp, dict)
                and "data" in resp
                and isinstance(resp["data"], dict)
                and "fileList" in resp["data"]
                and isinstance(resp["data"]["fileList"], list)
            ):
                resp["data"]["fileList"] = [file for file in resp["data"]["fileList"] if file.get("trashed") == 0]
            return resp
        except Exception as e:
            log.error(f"过滤回收站文件时出错: {e}")
            return resp

    @validate_call
    def list_v1(
        self,
        parentFileId: int = 0,
        page: int = 1,
        limit: int = Field(default=100, gt=0, le=100),
        orderBy: str = "file_id",
        orderDirection: str = "asc",
        trashed: bool | None = True,
        searchData: str | None = "",
    ) -> dict:
        """获取文件列表(V1版本, v2弃用)

        具体参考 list_v2的用法,这个只是一个别名, 因为list和python中的list冲突了(为了尽力保证和url的末端一致性)

        Args:
            parentFileId (int): 文件夹ID,根目录传 0
            page (int): 页码,从 1 开始
            limit (int): 每页文件数量,最大不超过100
            orderBy (str): 排序字段,file_id(默认),filename,size,created_at,updated_at
            orderDirection (str): 排序方式,asc(默认),desc
            trashed (bool, optional): 是否包含回收站文件,默认包含
            searchData (str, optional): 搜索关键字将无视文件夹ID参数. 将会进行全局查找

        """
        # list_v1 的参数已通过 Field(gt=0, le=100) 校验，无需重复检查
        params = {
            "parentFileId": parentFileId,
            "page": page,
            "limit": limit,
            "orderBy": orderBy,
            "orderDirection": orderDirection,
            "trashed": trashed,
            "searchData": searchData,
        }
        return self.auth.request_json("GET", API.FilePath.LIST, params=params)

    @validate_call
    def move(
        self,
        fileIDs: list[int],
        toParentFileID: int = 0,
    ) -> dict:
        """批量移动文件,单级最多支持100个

        Args:
            fileIDs: 文件id数组
            toParentFileID: 要移动到的目标文件夹id,移动到根目录时填写 0

        """
        if len(fileIDs) > 100:
            raise ValueError("fileIDs 参数长度最大不超过 100,请修改后重试")
        data = {
            "fileIDs": fileIDs,
            "toParentFileID": toParentFileID,
        }
        return self.auth.request_json("POST", API.FilePath.MOVE, json=data)

    @validate_call
    def copy(
        self,
        fileIds: Annotated[list[Annotated[int, Field(gt=0, strict=True)]], Field(min_length=1, max_length=3000)],
        targetDirId: Annotated[int, Field(ge=0, strict=True)] = 0,
    ) -> dict:
        """提交异步批量复制任务，原样返回任务受理结果。

        Args:
            fileIds: 当前授权可访问的源文件 ID，单级一次最多 3000 个。
            targetDirId: 目标目录 ID，根目录为 0。

        Returns:
            原始接口响应。code 为 0 且返回 data.taskId 仅表示任务受理，
            复制进度需使用 copy_process 查询，不会自动轮询。
        """
        data = {"fileIds": fileIds, "targetDirId": targetDirId}
        return self.auth.request_json("POST", API.FilePath.COPY, json=data)

    @validate_call
    def copy_process(self, taskId: Annotated[int, Field(gt=0, strict=True)]) -> dict:
        """查询异步复制任务进度，原样返回状态。

        Args:
            taskId: copy 返回的复制任务 ID。

        Returns:
            原始接口响应。data.status 为 0 待处理、1 进行中、2 完成、3 失败。
        """
        return self.auth.request_json("GET", API.FilePath.COPY_PROCESS, json={"taskId": taskId})

    @validate_call
    def download_info(
        self,
        fileId: int,
    ) -> dict:
        """获取文件下载地址

        Args:
            fileId (int): 文件ID

        """
        return self.auth.request_json("GET", API.FilePath.DOWNLOAD_INFO, params={"fileId": fileId})
