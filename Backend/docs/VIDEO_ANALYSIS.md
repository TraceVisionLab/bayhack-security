# 边缘录像分析

## 启停和费用

在 Backend 目录配置本机 `.env`，不要把密钥提交到仓库。仅在受信网络中部署。画面可能含面部与面单，去除音轨和档案标识不等于匿名化。启用前确认样片或业务画面可以交由所选地域的百炼工作空间处理，核对保留策略、遮挡要求、配额和预算。当前服务没有设备鉴权，不要对公网开放。

| 变量 | 默认值及含义 |
| --- | --- |
| VIDEO_ANALYSIS_ENABLED | false。只有 1、true、yes 开启。关闭后停止建新任务和领取，不回填历史 |
| QWEN_BASE_URL | 必填，例如 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，替换业务空间 ID。北京通用域名填 `https://dashscope.aliyuncs.com/compatible-mode/v1`。保留 /compatible-mode/v1，不含 /chat/completions |
| DASHSCOPE_API_KEY、QWEN_MODEL | 同地域百炼密钥，模型限定 qwen4-max |
| VIDEO_ANALYSIS_FPS、VIDEO_DESCRIPTION_FPS | 4、2，整数 1–10 |
| VIDEO_REQUEST_BYTES、VIDEO_WORKERS | 9000000、1，分别限制单次请求字节和同时执行数（1–8） |
| VIDEO_PREP_SECONDS、VIDEO_HTTP_SECONDS、VIDEO_LEASE_SECONDS | 30、60、120。租约须大于准备和调用期限之和 |
| VIDEO_MAX_ATTEMPTS、VIDEO_TOLERANCE_MS | 每轮 3 次，时间容差基准 500 ms |

在确认配置和运行环境后使用 `docker compose up -d --build backend`。应用启动时顺序迁移，supervisord 单独运行 worker。通过 `GET /health` 查看数据库和应用，另用 `docker compose exec backend tail -n 30 /var/log/supervisor/video-analysis.log` 查看 disabled 或队列计数、最老等待秒数及每次执行结果。按 attempt、elapsed_ms、verdict 和错误码统计重试、延迟和证据不足比例。按每次调用的 input_tokens、output_tokens 和[地域单价](https://help.aliyun.com/zh/model-studio/qwen4-max)估算费用，缺失计量不计为零，以实际账单为准。超时或失去租约后重复调用仍可能收费。

失败时先修复配置、媒体或服务问题，再用 `docker compose exec backend python -m app.video_analysis.worker --retry 21` 重置对应失败事件。命令只把失败任务放回队列，保留累计次数。重新配置要重建容器使环境变量生效。队列由 PostgreSQL 保存，进程重启后过期租约自动回收，旧令牌不能更新结果。首次重试约 5 秒，后续约 30 秒，并考虑服务商 Retry-After。

回退时将开关设为 false，执行 `docker compose up -d --force-recreate backend`，确认日志 disabled。等待中的任务保留，重启前已送达百炼的请求可能仍计费。保留数据卷及 005 表即可回退应用版本，重新开启前先检查积压量和授权范围。

## 输入和判断

`GET /api/v1/events/{event_id}` 返回可空 `video_analysis`。无任务为 null，pending 和 running 时其余字段均为 null。failed 带 error_code 和 finished_at。completed 带 description 和 finished_at，只有成功的交互任务才带 interaction_review。录像时间以毫秒表示，回放时使用 start_ms / 1000。完整响应示例与空值表见[前端契约 3.2.1](../../Frontend_web/FRONTEND_API.md)。

`POST /api/v1/edge/recordings` 仍接收每段一个事件。分析开启后，in 和 out 只生成中文描述。interaction 同时核对四项。事件详情按 [前端契约](../../Frontend_web/FRONTEND_API.md) 读取，分析不会修改事件、档案、候选排序或 Agent 读取值。

常规 2–40 秒片段先移除音轨、字幕、附加流和元数据，转为 H.264 MP4。交互默认 4 fps，出入默认 2 fps。序列化请求默认最多 9,000,000 字节。超限或其他时长改采整段录像中的真实帧，按时间排序，最多 96 帧，标明相对毫秒，在交互窗口和关键帧附近加密。若仍超限则失败。40 秒是本项目策略。稀疏取样可能遗漏瞬时动作，无法据此断言没有交互。5 张设备图片只用时间作定位，不单独上传，也不能代替视频。

模型只接收视觉内容、相对时间和观察要求。提示协议版本 2 使用严格 JSON Schema，服务端校验观察，再对照设备声明。位置仅针对唯一可定位的接触，证据时间相对录像起点。任一可靠反证即 `inconsistent`，四项全通过才为 `consistent`，其余为 `inconclusive`，均可正常完成分析。

同一段录像出现多人多次接触时，中文描述和证据说明可能提及不同人物或层位。无法关联唯一目标时，后端保留证据供回放，结构化观察中的层号和货架编号留空。描述中的数字不能用作已核实的层号。

| 项 | 一致 | 不一致 | 证据不足示例 |
| --- | --- | --- | --- |
| 动作 | 手接触货架或物品 | 声明窗口清晰完整且双手始终远离 | 多人、遮挡、只有靠近 |
| 时间 | 可对应的交互与声明窗口重合 | 可信区间明确分离超过容差 | 时长错位、间隔在容差内 |
| 货架 | 标签完全相同 | 可辨标签不同 | 未看清编号 |
| 层号 | 明确层标或从底数清且相同 | 明确为另一层 | 无法确定底层，或仅部分可见且依赖数层 |

判定规则版本 2 仅在画面清晰且接触可定位时采信从底部数出的层号。若画面部分可见，仍可用清晰的数字层标独立核对层号。

默认时间容差取 500 ms 与事件窗口附近采样间隔的较大值，最大 1 秒。核实时间矛盾还要检查接触与上报窗口之间的采样连续性。录像时长偏差超过容差或窗口越界时，保留画面描述和可见观察，四项均标为证据不足，不关联关键帧。错误码仅表示技术失败。

| 错误 | 处理 |
| --- | --- |
| configuration_error、model_auth_failed | 检查配置、密钥及工作空间授权 |
| media_missing、invalid_video、media_timeout、insufficient_media、media_budget_exceeded | 检查私有文件、编码、真实时长、处理时限与采样预算 |
| model_refused、model_request_rejected、invalid_model_output | 检查输入与协议，拒答及不合规 JSON 均不写成功结果 |
| model_timeout、model_rate_limited、model_unavailable、lease_expired | 有限退避，耗尽后才进入失败 |
| processing_error | 检查 worker 环境和依赖，排除故障后重试 |

## 发布与孤立文件核查

启用后，同一媒体卷内先暂存，在上传事务末尾移动文件，提交后 worker 才能领取。移动失败回滚并清理文件。提交断连时按事务 ID 和事件是否可见核实，结果不明返回 503 并保留文件。重传可能产生另一条事件和调用费用。

若出现进程崩溃或提交结果不明，在受信的后端容器内从 /app 执行下列只读核查。仅报告修改已超过 24 小时且无对应记录的文件所属编号。输出留在本机，待核实数据库、媒体卷、事务及备份后人工处理。此命令不会删除任何文件。

```sh
python - <<'PY'
import time
from pathlib import Path
import psycopg
from app.core.config import Settings

cfg = Settings.from_env()
root = Path(cfg.media_root).resolve()
cutoff = time.time() - 86400
with psycopg.connect(cfg.conninfo()) as db:
    db.execute("SET TRANSACTION READ ONLY")
    for directory, query in [
        ("recordings", "SELECT 1 FROM recordings WHERE id=%s AND file_path=%s"),
        ("action-details", "SELECT 1 FROM action_details WHERE event_id=%s AND image_path=%s"),
    ]:
        for item in (root / directory).glob("*/*"):
            if not item.resolve().is_relative_to(root) or not item.is_file():
                continue
            ident = item.parent.name
            if not ident.isdecimal() or item.stat().st_mtime >= cutoff:
                continue
            if not db.execute(query, (int(ident), str(item.relative_to(root)))).fetchone():
                print(directory, ident)
PY
```
