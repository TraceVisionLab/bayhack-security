# 货架 B 现场调试清单

适用于 RK3568 shelf-B Agent。每项后面给出验证方式。命令均在 `edge-agent/` 目录下执行。

## 1. 摄像头安装与取景

- [ ] 货架占满画面，无大面积无关区域。验证：目视一帧，`data/mipi_frame.jpg` 可作格式参考。
- [ ] 每一层的边界清晰可见，无遮挡。验证：抓一帧，逐层确认上下沿。
- [ ] 保持 4:3 源画面，不拉伸、不裁切。验证：配置 `source.mipi` 为 1632x1224，输出画面比例为 4:3。
- [ ] 镜头固定，安装后不再移动。验证：轻推支架，画面不位移。

## 2. 逐货架、逐层多边形标定

- [ ] `shelf_id` 已按现场货架填写。验证：`config/shelf_calibration.yaml` 中 `shelves[].id` 不再是 `replay-baseline`。
- [ ] 层号自下而上为 1..N。验证：检查文件中 `level` 顺序与实物一致。
- [ ] 用真实画面叠加检查。验证：
  ```bash
  .venv/bin/python tools/check_calibration.py --frame <video> --at-sec <t> --config config/shelf_calibration.yaml
  ```
  默认输出 `/tmp/calib_check.jpg`，目视多边形与各层贴合。
- [ ] 保存参考帧并记录标定版本。验证：参考帧与 yaml 一并存档（含日期、版本号）。

## 3. 录制参数

- [ ] 帧率与分辨率符合配置。验证：`config/default.yaml` 的 `source.mipi`（默认 1632x1224、30 fps）与 `inference.fps`、`evidence.video_fps`。
- [ ] 曝光稳定后再开始。验证：开机后等待画面亮度稳定，再抓帧标定。
- [ ] 时钟同步。时间戳为墙钟 UTC。验证：`timedatectl` 显示 `System clock synchronized: yes`，并与后端时间对比。

## 4. 网络

- [ ] 后端最终地址已写入 `upload.base_url`。验证：`grep base_url config/default.yaml`。
- [ ] 使用 WireGuard 时隧道已建立。验证：`wg show` 有最近握手。
- [ ] 后端可达。验证：`curl -s -o /dev/null -w '%{http_code}\n' <base_url>/api/v1/home/summary` 返回 200。
- [ ] 记录 `exists` 延迟。验证：运行时观察日志中 exists 耗时（空闲时曾观察到约 6 s）。
- [ ] spool 容量足够。验证：`df -h data/spool`，`upload.max_pending_alarm`（默认 100）与磁盘余量匹配。

## 5. 模型部署

- [ ] `models/shelf.rknn` 存在。验证：`ls -l models/shelf.rknn`；启动日志不再出现 ONNX 回退提示。
- [ ] sha256 与 `devkit/SHA256SUMS` 一致。验证：`sha256sum models/shelf.rknn`，与 `devkit/SHA256SUMS` 中对应条目比对。
- [ ] 冒烟测试通过。验证：
  ```bash
  PYTHONPATH=src .venv/bin/python tests/test_offline.py
  ```
  并用 `--no-upload` 回放 `data/videos/interaction.mp4` 一次，检查推理耗时明显低于 ONNX 的约 0.9 s/帧。

## 6. 行为验证

- [ ] 人路过不取放：0 个事件。验证：现场走过，`GET /api/v1/events` 或 spool 中无新事件。
- [ ] 手静止停在货架前：0 个事件。验证：同上。
- [ ] 真实取放一次：恰好 1 个事件，层号正确。验证：事件中的层号与实际取放层一致。层号为 `-1` 视为证据不足，需调整取景或标定。
- [ ] 两人并行：各自事件独立，不串。验证：两人同时在不同层取放，核对事件数量与层号。

## 7. ReID 验证

- [ ] 同一人在本板与门口设备的余弦相似度合理。验证：用已授权的人像裁剪，分别经两台设备编码，计算余弦相似度。
- [ ] 阈值以后端为准。本板只上传 3-5 个向量，不做匹配判定。验证：不要在板端设置匹配阈值。
- [ ] 确认板端不建档。验证：日志与后端均无来自本板的 `POST /person-profiles`。

## 8. 上线

- [ ] 启用 systemd。验证：
  ```bash
  sudo cp scripts/shelf-agent.service /etc/systemd/system/
  sudo systemctl daemon-reload && sudo systemctl enable --now shelf-agent
  systemctl status shelf-agent
  ```
  确认 unit 内的路径与实际部署位置一致。
- [ ] 停止/启动演练。验证：`bash scripts/stop.sh` 后进程退出；`systemctl restart shelf-agent` 后恢复采集。
- [ ] spool 恢复演练。验证：在 pending 作业存在时重启 Agent，作业状态保持并继续上传；记录 `unknown_result` 作业并人工核对。
- [ ] 日志复查。验证：`journalctl -u shelf-agent -n 200`，无反复报错、无持续上传超时。
