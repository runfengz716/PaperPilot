# PaperPilot · 多 Agent 科研情报工作台

**从一句研究问题，到一份能回查原文的论文日报。** PaperPilot 支持跟踪 arXiv 论文、比较两个时间窗口的研究方向、按作者或机构整理候选成果，以及在本地知识库中带着证据追问。

[快速启动](#快速启动) · [架构与代码入口](#架构与代码入口) · [验证记录](docs/evaluation.md) · [产品审查与工程实测](docs/产品审查与工程实测.md) · [使用指南](docs/guide.md) · [上游声明](THIRD_PARTY.md)

**组会选文**　进入研究报告，在「解读」中选取最多 5 篇，打开「对照」核查原文、方法和实验局限，再导出所选 RIS 书目。选择保存在当前浏览器，比较与导出不额外调用模型。[研究者工作流与验证边界](docs/research-workflow.md)

![PaperPilot 知识库实拍。左侧按编号展示多智能体论文，右侧展示摘要片段和原文链接。](docs/assets/knowledge.png)

> 图中为开发时的本地样本。首次启动时论文库为空。仓库附带可离线运行的合成示例，用户的历史记录和信号源名单保留在本机。

## 可以用它做什么

| 你想解决的问题 | 操作 | 如何核对结果 |
| --- | --- | --- |
| 上周的机器学习研究有什么变化？ | 在研究助手选择趋势分析，分别设置检索上限与 AI 选读预算 | 查看两期样本量和通过评审的论文。没有足够的对照证据时只看计数 |
| 今天只读哪几篇？ | 从本地论文库或上轮结果生成日报 | 按五项标准排序，检查入选原因和原文，导出 Markdown、CSV 或 JSON |
| 这些论文中，第二篇用了什么方法？ | 知识库检索「多智能体」，点「追问」并指定编号 | 编号绑定上轮论文 ID，可展开连续引句，已缓存正文支持定位 PDF 页码 |
| 采集失败是限流还是程序错误？ | 打开采集记录查看诊断。代码问题可提出补丁 | 先看差异，再决定是否批准。通过隔离测试和主源复验后才启用修复版 |

## 快速启动

推荐环境为 Windows PowerShell、Python 3.12、[uv](https://github.com/astral-sh/uv)、Node.js 22 和 npm。首次安装需要联网。普通采集、本地检索和离线示例无需模型密钥或 Docker。

```powershell
git clone https://github.com/runfengz716/PaperPilot.git
Set-Location PaperPilot
uv sync --locked --extra dev --python 3.12
uv run --no-sync python scripts/demo.py
```

离线示例在临时目录写入 3 篇合成论文，检索命中 2 篇，再按编号锁定 1 篇。脚本用固定回复模拟一条含虚构数字的结论，验证程序能将其拦截。它不调用外部模型，也不会写入个人论文库。

**启动网页版**

```powershell
npm --prefix web ci --no-audit --no-fund
npm --prefix web run build
uv run --no-sync python -m paper_triage.webapp --open
```

打开 [本机工作台](http://127.0.0.1:8765/)，前台运行时按 Ctrl+C 停止。Windows 也可在完成 Python 依赖安装后双击「打开论文采集网页.cmd」，配合「关闭论文采集网页服务.cmd」管理后台进程。前端源码变动后请重新构建。

**第一次使用**　选择「论文采集」并开始采集，默认查询最近 7 个 UTC 自然日的 cs.AI、cs.LG、cs.CL，最多 50 篇。成功后在「知识库」搜索一个论文标题里的关键词，或在「研究助手」选择本地论文库并生成日报。外部接口限流时可先运行离线示例。

**启用 DeepSeek，可选**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

填写 `DEEPSEEK_API_KEY`，按可用模型调整 `DEEPSEEK_MODEL`，重启服务。知识库默认本地检索，勾选「DeepSeek 证据问答」后才会请求模型。研究助手的 AI 设置和采集诊断的 AI 设置相互独立。其他配置见 [环境变量示例](.env.example)。

## 架构与代码入口

```mermaid
flowchart TD
  Q[研究问题] --> P[调度与参数校验]
  P --> R[检索 / 分页 / 去重 / 身份核验]
  R --> L[(本地论文库)]
  R --> B[按预算选读]
  B --> A[阅读 Agent]
  A --> V[独立评审与程序校验]
  V -->|通过| E[编辑 Agent 与日报排序]
  V -->|证据不足| S[保留原文和范围说明]
  L --> K[摘要与缓存 PDF 分段]
  K --> F[FTS5 检索与 BM25 排序]
  F -->|用户启用问答| H[DeepSeek 生成候选结论]
  H --> C[校验编号 / 引句 / 数字]
  C -->|可核对| O[答案与原文定位]
  C -->|无有效结论| S
  F -->|仅本地| O
```

研究流程中的阅读、评审和编辑由不同的模型请求承担，程序控制预算、数据范围和状态转移。采集故障诊断另有 Function Calling 工具循环，两者可分别运行。

| 模块 | 设计取舍 | 入口 |
| --- | --- | --- |
| 研究调度 | 模型给出结构化计划，程序检查参数、复用分页和研究快照 | [dispatcher](src/paper_triage/dispatcher.py) · [workbench](src/paper_triage/workbench.py) |
| 公开数据 | 组合 arXiv、OpenAlex 与公开成果选集，姓名匹配单独核验 | [retrieval](src/paper_triage/retrieval.py) · [network](src/paper_triage/network.py) |
| 选读与报告 | 分开记录计划选读、通过评审、读过正文和引用正文的篇数 | [analysis_agents](src/paper_triage/analysis_agents.py) |
| 本地 RAG | SQLite FTS5、中英主题词映射和 BM25。界面最多取 8 篇，每篇选一段，按原文检查候选回答 | [knowledge](src/paper_triage/knowledge.py) · [qa](src/paper_triage/qa.py) |
| 采集诊断 | 工具白名单、补丁与原文件哈希绑定、人工审批、隔离测试、复验和回滚 | [engine](src/paper_triage/engine.py) · [runtime_tools](src/paper_triage/runtime_tools.py) · [collection](src/paper_triage/collection.py) |
| 本机应用 | Python HTTP 服务、SQLite 和 React，单机使用 | [webapp](src/paper_triage/webapp.py) · [React](web/src.jsx) |

### 修复流程如何限制模型权限

代码异常时，诊断 Agent 在任务副本中查看代码、日志和契约，调用受限工具并提出差异。用户可拒绝、暂存或批准。批准后先在 Docker 禁网容器内执行固定测试，再在联网容器内按原条件重跑采集。主源检查成功后，把修复版保存到 `.local/active_collector.py`，保留原始采集器和回滚入口。

使用这条路径需要 Docker Desktop 的 Linux 容器和 `docker pull python:3.12-slim`。请先审查提案，尤其是联网重跑涉及的代码。合成案例和真实采集分别统计。

## 验证与边界

```powershell
uv run --no-sync pytest -q
uv run --no-sync python scripts/demo.py
```

- 一次真实日报任务从 50 篇去重论文中选读 12 篇摘要，11 篇通过评审，入选 10 篇。该记录描述一次筛选过程，不能估算整体准确率。见[脱敏记录与复现步骤](docs/evaluation.md)。
- 原文检查可以发现无效编号、找不到的引句和部分数字错误。因果、否定、单位和基线仍需人工复核。当前使用词项检索，未接入向量数据库。
- 应用只监听本机。论文、任务、收藏和索引存放在 `.local/`。在线检索会向相应公开服务发送查询，开启 AI 后会按功能发送问题、必要论文片段或采集诊断上下文，并可能产生费用。请勿输入未经授权的内部材料。
- 诊断工具复用 [mini-harness](THIRD_PARTY.md) 的部分能力。仓库保留上游版本和许可，未为其他代码另行授予开源许可。
