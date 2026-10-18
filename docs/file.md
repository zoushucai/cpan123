## 文件类

::: cpan123.File

### V1 创建文件与 MD5 秒传

根据[官方创建文件文档](https://123yunpan.yuque.com/org-wiki-123yunpan-muaork/cr6ced/lrfuu3qe7q1ul8ig)，
`cpan.file.create()` 调用 `POST /upload/v1/file/create`，提交文件 MD5 和字节数尝试秒传。

```python
from loguru import logger

response = cpan.file.create(
    parentFileID=0,
    filename="测试文件.mp4",
    etag="4b5c549c4abd0a079caf92d6cad24127",
    size=50650928,
    duplicate=1,
    qps=10,
)
logger.info(f"创建文件结果：{response}")
```

以上示例假定已有授权的 `cpan` 客户端；MD5 和字节数应替换为目标文件的真实信息。
`qps` 只接受 `5` 或 `10`，默认 `5`，控制同一 `File` 实例每秒创建文件的调用次数。
连续调用、调整 QPS 和多线程共用实例时会保留最近一秒的调用历史。
该限流作用于 SDK 调用，不包含认证层和 HTTP 客户端内部的自动重发；请根据账号实际额度设置。

`containDir=True` 时，`filename` 可以使用 `/目录/文件名` 的形式。
返回 `code=0` 且 `data.reuse=True` 表示秒传成功，文件 ID 在 `data.fileID` 中。
未命中时保留 `preuploadID` 等预上传信息并直接返回，此方法不会上传文件内容。



## 文件上传类(V2)

::: cpan123.File2

