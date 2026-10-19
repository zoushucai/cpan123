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

### 根据文件 ID 异步复制

`cpan.file.copy(fileIds, targetDirId=0)` 对应官方[批量复制文件](https://123yunpan.yuque.com/org-wiki-123yunpan-muaork/cr6ced/pik0i4lvxw4lkkc7)
接口 `POST /api/v1/file/async/copy`，单级一次最多提交 3000 个源文件 ID，目标目录为 `0` 时表示根目录。
源文件 ID 必须为正整数，目标目录 ID 必须为非负整数；布尔值、小数和字符串会在请求前被拒绝。

```python
from loguru import logger

accepted = cpan.file.copy(fileIds=[123, 456], targetDirId=789)
if accepted.get("code") == 0:
    task_id = accepted["data"]["taskId"]
    logger.info(f"复制任务已受理，任务 ID：{task_id}")
    progress = cpan.file.copy_process(task_id)
    logger.info(f"复制任务进度：{progress}")
else:
    logger.warning(f"复制任务未受理，接口代码：{accepted.get('code')}")
```

`copy` 返回 `code=0` 和 `data.taskId` 仅表示任务受理。
`cpan.file.copy_process(taskId)` 对应[查询复制任务进度](https://123yunpan.yuque.com/org-wiki-123yunpan-muaork/cr6ced/fqh9vk1esg4uomly)
接口 `GET /api/v1/file/async/copy/process`；遵循官方参数表与示例，将 `taskId` 放在 JSON 请求体中。
进度响应的 `data.status` 为 `0` 待处理、`1` 进行中、`2` 完成、`3` 失败。
两个方法均原样返回接口响应，不自动轮询；调用者应在确认 `status=2` 后再记录复制完成。

官方复制文档参数表使用 `targetDirId`，示例使用 `targetDirID`，存在大小写差异。
本 SDK 的方法参数与请求体采用参数表中的 `targetDirId`。
上述两篇文档未明确说明跨账号复制权限；源 `fileIds` 应先通过 `cpan.file.infos(fileIds)`
确认在当前授权下可见，不能仅凭数据库中存在文件 ID 判断可以复制。



## 文件上传类(V2)

::: cpan123.File2

