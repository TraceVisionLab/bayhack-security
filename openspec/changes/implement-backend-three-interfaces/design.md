# Design

## Context

仓库现状：`Backend/` 只有设计文档（`API_DESIGN.md` v0.3、`DATABASE_DESIGN.md`、`openapi.yaml`、`bayhack_table.xlsx`），`Backend/app/` 与 `Backend/tests/` 为空目录，无任何代码与依赖。`openspec/specs/` 为空，本 change 新建两个 capability（见 proposal.md）。

约束（来自用户与接口文档）：

- 数据库用 PostgreSQL，同时承担关系存储与向量存储（pgvector），特征列 `vector(512)`。
- 整个后端（含 PostgreSQL 中间件）用**一个 Docker 容器**启动，而不是多容器编排。
- 仅实现三个接口；其余读取类接口不在本范围。
- 本机已确认：Docker 29.10、Compose v5.8 可用；宿主机无 `ffprobe`/`psql`，故所有系统依赖必须进镜像。

## Goals / Non-Goals

**Goals:**

- 一个镜像、一个容器内并行运行 PostgreSQL（含 pgvector 扩展）与后端应用，`docker run`（或单服务 compose）一条命令整套启动，数据与媒体落持久化卷。
- 三个接口行为与 `API_DESIGN.md` v0.3、`openapi.yaml` 逐项一致，并有用例覆盖。
- 向量相似度判断在数据库侧利用 pgvector 距离运算符完成，不把全表向量拉回应用层逐一计算。

**Non-Goals:**

- 档案单查/列表、媒体读取、事件/录像详情、多模态复核、包裹与丢失收敛、鉴权。
- 幂等重放、ANN 向量索引、按模型空间隔离特征（四表设计明确列为已知简化，B-02/B-03/B-04 待确认项不阻塞本期实现）。
- 高可用、水平扩展与生产级密钥管理（MVP 单机）。

## Decisions

### D1 后端栈：Python + FastAPI + psycopg（同步驱动）

- 选 Python 3.12（容器内）+ FastAPI + Uvicorn：multipart 上传、JSON 校验与错误结构开箱可用，与 `openapi.yaml` 的契约体例一致；团队文档（早期 EDGE_REQUIREMENTS 参考映射）亦以 FastAPI 为参照。
- 数据层用 psycopg3 同步驱动 + 手写参数化 SQL，不引入 ORM：四表规模小，手写 SQL ceiling 更低、与 pgvector 运算符/约束的对应关系直白，且事务边界（事件上报单事务）明确可控。
- 图片解码用 Pillow `verify()` + 重新打开取宽高；视频探测用镜像内 `ffprobe` 子进程。两者失败均映射为文档规定的 422/415。
- 备选 Node/Express、Go：均可实现，但本仓库无现成 JS/Go 工程，Python 生态与后续多模态/特征处理的衔接成本最低；故选 Python。

### D2 单容器拓扑：pgvector 基础镜像 + 应用层同容器共存，supervisord 编排

- 基础镜像 `pgvector/pgvector:pg16`（官方 Debian 镜像，自带 PostgreSQL 16 与 pgvector 扩展编译产物），在其上 `apt` 安装 Python、ffmpeg（ffprobe）、supervisor 与构建工具，`pip` 安装锁定版本依赖。
- 容器内两个进程由 supervisord 托管：`postgresql`（以 postgres 用户运行）与 `app`（uvicorn）。入口脚本顺序保证：初始化 PGDATA（空卷时 `initdb` 并建库建用户）→ 启动 PostgreSQL → 等待就绪 → 执行迁移（建扩展与四表）→ 启动应用。应用的数据库连接指向 `127.0.0.1:5432`。
- 备选 "compose 双容器（app + db）"：用户明确要求一个容器，故不采用；单容器内进程隔离与启停由 supervisord 负责，信号转发与日志走容器标准路径。
- 持久化：单个数据卷挂载到 `/data`，内含 `pgdata/`（PostgreSQL 数据目录）与 `media/`（私有媒体文件）。媒体只存该卷下相对路径键，不上云、不发公网临时链接。
- 对外仅暴露应用端口（默认 8000）；数据库端口不映射到宿主机（同容器内经 localhost 访问），降低误暴露面。

### D3 相似度判断：数据库侧余弦距离（暂定，待业务确认）

- 接口入参 `similarity_threshold ∈ [-1, 1]` 与返回 `metric="cosine"` 按 API_DESIGN C-01 暂定余弦。
- SQL 侧用 pgvector 余弦距离运算符 `<=>`，`similarity = 1 - (feature <=> :probe)`，按 similarity 倒序、`id` 升序取第一行。阈值比较在数据库侧完成（`similarity >= :threshold`），避免全量回应用层。
- 无向量 ANN 索引时该查询仍为全表扫描，但由数据库向量运算符完成；档案量级为 MVP 规模，可接受（C-03）。
- 风险对冲：度量方法集中在一处查询常量中；若业务确认改为欧氏距离，改运算符与阈值区间即可，接口字段不变。

### D4 事件上报事务与文件一致性

- 顺序固定：校验全部清单/文件/媒体 → 文件写入暂存目录 → 单事务写入 `recordings`、`events`（`recording_id` 非空唯一）、`interaction` 时 5 行 `action_details` → 提交后把文件移动到正式存储键（按 `captured_at` 生成时间戳键）。移动失败则删除已落文件并失败返回，不留半包事实（库与存储任一侧不出现孤儿）。
- 关键帧 `image_path` 模板：`action-details/{event_id}/{YYYYMMDDTHHmmssfffZ}.{ext}`，ext 由解码格式决定（jpg/png）。
- 视频先探测再落盘；帧时间须在录像窗内且严格递增，违规在写库前拦截。

### D5 配置与凭据

- 全部经环境变量注入并给本地默认值：`DATABASE_URL`（容器内拼 localhost）、`MEDIA_ROOT`、`MAX_*` 限额（与文档第 2 节限额表一一对应）、PostgreSQL 管理员口令（仅本地单机默认值，文档与镜像注释中标注“仅限本地开发，生产须改”）。
- 准入校验点：FastAPI 全局依赖统一拦截 MVP 直通；将来启用共享服务账号只改该依赖。

### D6 迁移方式

- 迁移脚本为有序 SQL 文件（`migrations/001_init.sql` 起），入口脚本在启动时按序执行并记录已执行版本；四表一次建齐 + `CREATE EXTENSION vector` + 索引/约束（含 `events.recording_id` 非空唯一、feature 非空等）。
- 可回滚策略：单机 MVP 以重建数据卷即清空为准；迁移脚本保持只追加原则，不在应用运行时改表。

## Risks / Trade-offs

- [单容器运行数据库进程，偏离官方镜像"一容器一进程"惯例，升级与排障不如双容器直观] → supervisord 分别记录两进程日志，README 写明进容器排障路径；接受单机 MVP 取舍。
- [余弦度量系暂定，若实际特征须用欧氏距离则判定结果整体偏移] → 度量集中于一处，C-01 确认后只改一处；exists 接口测试用构造向量锁定当前口径。
- [无 ANN 索引时相似度查询全表扫描，档案量过大后延迟上升] → MVP 规模可接受；后续可加 `ivfflat/hnsw` 索引而不改接口（C-03）。
- [媒体文件与数据库的跨介质原子性无法由单一事务保证] → 采用"先校验、暂存写库、提交后移动、失败清理"的约定顺序，回归用例断言失败时库与文件均无残留。
- [事件上报无幂等，网络重试会产生重复行（B-03)] → 本期按已确认简化接受，文档与用例均注明；后续评审补业务唯一列。

## Migration Plan

1. **本地构建与启动**：`docker build` 出单镜像，`docker run --name bayhack-backend -p 8000:8000 -v bayhack-data:/data bayhack-backend`；或用仓库提供的单服务 `docker-compose.yml` 一条命令拉起同一容器。
2. 健康检查：应用根路径健康端点返回数据库连通性；容器 `HEALTHCHECK` 探活应用。
3. **数据重置（回滚）**：停止容器并删除数据卷后重新启动，入口脚本重新初始化空库并跑完全部迁移，回到干净状态；代码版本回滚只需换镜像 tag 重启（数据卷结构只增不减时不丢数据）。
4. 后续演进（不在本期）：多阶段拆分 app/db 双容器、媒体上对象存储、加向量索引与幂等业务键，均通过新 OpenSpec change 评审后实施。

## Open Questions

- C-01 相似度度量是否确为余弦（阈值区间 -1~1）。暂定余弦实现；若业务给出欧氏距离口径，在 apply 前改 design D3 与接口的阈值区间。
- 镜像基础版本 pg16 与本机 Docker 拉取可用性在实现阶段验证；若网络受限无法拉 `pgvector/pgvector:pg16`，则退到 `postgres:16` + 镜像内编译 pgvector，并在 tasks 中记录实际采用的基础镜像。
