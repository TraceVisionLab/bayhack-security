# BayHack 本地后端模拟服务

该服务供 Nano 门口设备在后端新版接口尚未部署时离线联调。它实现开发包提议版的三个 POST 接口，载荷与后端 v0.4.0 不兼容。

## 启动

使用系统 Python 3.6 或更新版本，无需安装第三方包。

```bash
python3 mock-server/server.py
```

默认地址为 http://127.0.0.1:18080。可用 --host、--port 和 --data-dir 调整监听地址、端口和本地数据目录。

```bash
python3 mock-server/server.py --host 127.0.0.1 --port 18080
curl -i http://127.0.0.1:18080/healthz
```

服务默认只接受本机请求。指定 --host 0.0.0.0 会让无鉴权服务暴露到网络，只应在隔离的可信开发网络使用。

## 最小联调流程

先在终端一使用空的数据目录启动服务，终端二从项目根目录执行请求。

```bash
BAYHACK_MOCK_DATA=$(mktemp -d)
python3 mock-server/server.py --data-dir "$BAYHACK_MOCK_DATA"
```

```bash
BASE_URL=http://127.0.0.1:18080
curl -i "$BASE_URL/api/v1/person-profiles/exists" \
  -H 'Content-Type: application/json' \
  --data-binary @BayHack-Nano-Agent开发包/proposal/01/body.json
curl -i "$BASE_URL/api/v1/person-profiles" \
  -F 'profile=@BayHack-Nano-Agent开发包/proposal/02/profile.json;type=application/json' \
  -F 'cover=@BayHack-Nano-Agent开发包/proposal/02/cover.jpg;type=image/jpeg'
curl -i "$BASE_URL/api/v1/edge/recordings" \
  -F 'manifest=@BayHack-Nano-Agent开发包/proposal/03/manifest.json;type=application/json' \
  -F 'original_files=@BayHack-Nano-Agent开发包/proposal/03/original/videos/20261219T021400000Z_20261219T021410000Z.mp4;type=video/mp4' \
  -F 'annotated_files=@BayHack-Nano-Agent开发包/proposal/03/annotated/videos/20261219T021400000Z_20261219T021410000Z.mp4;type=video/mp4'
```

空数据目录的首次流程会返回 H1。事件媒体会保存在该目录下，服务不会自动删除。后续请求的完整流程和回执由自动化检查覆盖。

## 接口

BASE_URL 不包含 /api/v1。

| 方法 | 路径 | 成功状态 | 作用 |
| --- | --- | --- | --- |
| POST | /api/v1/person-profiles/exists | 200 | 校验多帧特征并返回匹配结论 |
| POST | /api/v1/person-profiles | 201 | 对有效进门未命中申请建档 |
| POST | /api/v1/edge/recordings | 201 | 校验并保存原片、标注片和事件清单 |
| GET | /healthz | 200 | 健康检查 |
| GET | /__mock__/stats | 200 | 查看进程内请求计数 |

接口字段以 BayHack-Nano-Agent开发包/openapi-edge-proposal.yaml 为准。查人要求 3–5 个与采样时间对齐的 512 维 float32 有限非零特征，L2 范数误差不超过 0.02。上传事件要求两组附件分别与清单文件名完全一致，允许两组视频使用同名文件。

建档必须复用本进程中一次 action=in 且返回 no_match 的相同查询内容。设备端没有可用的人物 ID 时，事件使用 JSON null。非空 ID 需由本模拟服务先前返回。

## 模拟行为和边界

- 人物特征模板只保存在服务进程内存中，服务重启后清空。日志不记录特征、封面或完整请求体。
- 新建人物从 H1 开始。内部 profile id 从 7 开始。事件回执从样例编号 11、21 开始。计数器会写入 var/mock-server/counters.json。
- 已上传事件附件保存在 var/mock-server/events/下的事件编号目录，分别保留 original/videos/、annotated/videos/ 和可选的 keyframes/。模拟服务不会自动清理这些文件。
- mock 使用 cosine 计算多模板分数，对每个查询帧取最高 3 个模板分数的均值，再对帧分数取中位数。默认匹配阈值为 0.75、竞争间隔为 0.10、逐帧支持阈值为 0.70。它用于验证协议流程，不能代表后端模型阈值或真实识别效果。
- 媒体验证检查文件名、MIME 类型和 MP4、JPEG、PNG 文件签名。它不会解码视频、评估画质或运行人物模型。
- mock 不实现部署后端的幂等去重能力。遇到写入回执不明时，仍按任务书进入对账处理。
- X-Mock-Fault 仅用于本地异常流程演练，可取 unavailable、conflict、unsupported_media_type、validation_error 或 payload_too_large。

例如通过 X-Mock-Fault: unavailable 让一次 POST 返回 503。该头不要发给真实后端。

## 样例和验证

开发包中的请求样例位于 BayHack-Nano-Agent开发包/proposal/。协议逻辑回归检查运行方式如下。

```bash
python3 -m unittest discover -s mock-server -p 'test_*.py' -v
```

成功响应回传 X-Request-ID。日志只记录请求标识、路由、状态码、错误类型和耗时。
