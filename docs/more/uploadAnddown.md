

## 文件(夹)下载


::: cpan123.Downloader


## 文件(夹)上传

::: cpan123.Uploader

## 单文件与批量 MD5 秒传

已有 MD5、字节数和云端路径时，可通过 `cpan.filelist.rapid()` 尝试秒传：

```python
from loguru import logger

result = cpan.filelist.rapid(
    {
        "files": [
            {
                "etag": "4b5c549c4abd0a079caf92d6cad24127",
                "size": "50650928",
                "path": "视频/测试文件.mp4",
            },
        ],
    },
    current_path="/备份",
    duplicate=1,
    version=1,
    qps=10,
)
logger.info(f"秒传统计：{result}")
```

示例假定已有授权的 `cpan` 客户端；文件信息需替换为真实值。

- `version=1` 使用 `/upload/v1/file/create`，`version=2` 使用 `/upload/v2/file/create`；默认仍为 `2`。
- `qps` 只接受 `5` 或 `10`，默认 `5`，是同一实例对所选版本的 SDK 调用上限；本方法的重试也计入额度。
  认证层和 HTTP 客户端内部的自动重发不在此计数内。
- 单文件可以直接传入包含 `etag / size / path` 的字典；批量兼容 `list`、`data`、`files` 列表。
  `size` 沿用已有秒传数据格式，使用字符串字节数。
- 返回 `results` 布尔列表、`success_count` 和 `failure_count`。
  只有 `code=0`、`reuse=True` 且获得有效 `fileID` 时计为成功；未命中时不会继续上传分片。

## 递归转存百度网盘目录

使用已登录的 `cpanbaidu` 和 `cpan123` 客户端，将百度源目录的内容放到 123 目标目录。

```python
result = cpan.transfer_baidu_directory(
    baidu,
    source_path="/源目录",
    target_path="/备份",
    fallback_download=True,
    download_dir=None,
    delete_after_upload=True,
)
```

源目录中的 `子目录/文件.zip` 对应目标目录中的 `/备份/子目录/文件.zip`，空目录也会创建。百度网页 Cookie 可以通过 `web_cookie` 传入，或使用现有的 `BAIDU_WEB_COOKIE` 配置。两个 SDK 需要在同一个 Python 环境中可用。

`fallback_download` 默认关闭。开启时，123 明确返回秒传未命中且提供有效预上传任务，才分段下载，校验字节数和整文件 MD5 后使用原任务上传。秒传命中不下载文件正文。

- `download_dir=None` 使用系统临时目录。指定本地目录时，按百度源目录下的相对路径保存文件。
- `delete_after_upload=True` 在 123 确认上传完成后删除本次下载的文件。设为 `False` 会保留。上传失败时保留完整的本地副本，先前已存在的同路径文件经校验后可用于上传，始终保留。
- 返回结果分别统计秒传命中、普通上传、未命中和失败。保留本地文件的条目带有 `local_path`，空目录创建失败单独列出。
