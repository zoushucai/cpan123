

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
