# 上游来源与贡献边界

- 上游：https://github.com/MrGrose/mini-harness
- 固定提交：`de60bae1c02b0677c7f4dfebb5901739ced0f0cc`
- 许可：MIT，原始声明完整保留在 `vendor/mini-harness/LICENSE`。
- 分发内容：该提交完整仓库源码、示例、测试、README 及许可文件，使用本地路径依赖。
- 下载记录：`UPSTREAM.json`。

本项目复用了上游 Tool、ToolRegistry、ModelReply、ToolCall、工具消息构造及上下文压缩，参考其 Agent 循环组织方式；没有声称这些底层能力为本项目原创。

本地新增：论文采集故障场景、固定验收、DeepSeek 适配、用户审批状态机、方案与原文件哈希绑定、持久化和恢复、回退、Docker 验收边界、中文 CLI、离线/真实评测区分及回归测试。

研究任务调度、证据卡片、可重建知识库与 React 工作台由 PaperPilot 在上游框架之外实现。上游 MIT 声明仅适用于相应上游代码。
