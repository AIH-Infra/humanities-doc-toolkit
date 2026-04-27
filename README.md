# Humanities Doc Toolkit（HDT）

GitHub：<https://github.com/AIH-Infra/humanities-doc-toolkit>

Humanities Doc Toolkit（HDT）是 AIH-Infra（AI for Humanities Infrastructure）体系中的基础工具层组件。项目面向人文学科研究中的文献整理、材料预处理、结构化文档流转、翻译辅助与质量评估等基础任务，提供一个可以通过简单交互使用、也可以被 Agent 工作流调用的 Python CLI 工具箱。

HDT 的设计目标不是替代研究判断，也不是生成不可追溯的学术结论。它承担的是研究流程中的基础性、重复性、可操作环节：整理材料、规范文件、辅助分类、迁移格式、跟踪翻译状态、评估结构化结果，并为后续 RAG、Graph RAG、Agent RAG 等更高层研究流程提供更干净、更稳定、更可组合的材料基础。

## 1. 项目定位

AIH-Infra 的核心目标是建设面向人文学科的可追溯、可验证、可复现、可传承的人工智能基础设施。HDT 在这一体系中处于基础工具层，主要服务于三个方向：

1. **降低基础任务门槛**：通过 `hdt` 交互菜单和命令行参数，让研究者在不编写代码的情况下完成常见文献处理任务。
2. **沉淀可复用工作流**：将重命名、分类、分拣、转换、翻译辅助、质量评估等任务封装为可重复运行的工具命令。
3. **支持 Agent 调用**：为后续 Agent 代理提供稳定的命令入口、结构化输出和明确的状态文件，使其能够参与更高等级的人文学科研究流程。

HDT 不是完整的研究平台，也不是图形化文献管理软件。它是 AIH-Infra 中面向本地文件和研究材料的基础操作层。

## 2. 当前能力边界

当前版本侧重于文献处理与工作流辅助，适用于以下场景：

- 批量整理 PDF、Markdown、docx 等研究材料；
- 根据文献信息生成规范化文件名；
- 对文献目录进行 dry-run 分类并生成可复核清单；
- 根据研究主题筛选、复制或分拣材料；
- 在 Markdown、docx、PDF 衍生材料之间进行格式迁移；
- 对章节级或长文 Markdown 进行翻译辅助、润色和导出；
- 对 OCR 或结构化 Markdown 结果进行基础质量评估。

当前版本不应被理解为成熟的整本书翻译系统。Translator 模块可以作为章节级、长文级翻译辅助工具使用；书籍级翻译所需的多章节项目管理、全书术语一致性、严格段落对齐、审校闭环和全书质量检查属于后续增强方向。

## 3. 功能模块总览

| 模块 | 命令 | 当前用途 | 是否会改动原文件 |
| --- | --- | --- | --- |
| Renamer | `hdt renamer` | 提取文献信息并批量重命名 PDF。 | 会改名或移动文件，取决于模式。 |
| Classifier | `hdt classifier` | 对 PDF 文献进行分类，默认只生成计划。 | 默认不移动；apply 阶段会移动。 |
| Classifier Apply | `hdt classifier-apply` | 根据分类日志执行实际移动操作。 | 会移动文件。 |
| Sorter | `hdt sorter` | 按研究需求筛选和分拣文档。 | 默认复制，不移动原文件。 |
| ScholarMD | `hdt scholarmd` | 处理 Markdown、docx、PDF 衍生文本的迁移与编译。 | 写入指定输出文件。 |
| Translator | `hdt translator` | 对 Markdown 长文进行分段、翻译、润色、状态跟踪和导出。 | 写入状态文件和导出文件。 |
| Evaluator | `hdt evaluator` | 评估 OCR 或结构化文本结果的质量。 | 写入评估报告。 |

## 4. 安装

HDT 要求 Python 3.10 或更高版本。建议使用 Python 3.12。

在项目目录中安装：

```bash
python -m pip install -e .
```

安装开发与测试依赖：

```bash
python -m pip install -e ".[dev]"
```

Windows 可以运行：

```bat
run_windows.bat
```

macOS、Linux 或 WSL 可以运行：

```bash
bash run.sh
```

macOS Finder 双击入口可以使用：

```bash
bash run.command
```

如果当前 shell 中的 `hdt` 命令指向旧虚拟环境，应优先检查 PATH 或重新创建虚拟环境。可通过以下命令检查实际入口：

```bash
python -m pip show humanities-doc-toolkit
hdt --help
```

## 5. 首次运行与配置文件

首次进入具体功能时，HDT 会从包内模板在当前工作目录生成本地配置文件：

```text
global.yaml
renamer.yaml
classifier.yaml
sorter.yaml
evaluator.yaml
translator.yaml
```

其中 `global.yaml` 用于配置 AI 服务、模型和 API key。各模块专用配置文件用于控制具体工具行为。

仓库只保留示例配置：

```text
configs/*.example.yaml
```

本地运行产生的真实配置文件不应提交到版本库。示例配置中的 key 应保持为占位符，例如：

```yaml
key: "YOUR_API_KEY_HERE"
```

### 5.1 全局 AI 服务配置

`global.yaml` 的核心结构为：

```yaml
ai_services:
  active_service: "deepseek"
  services:
    deepseek:
      enabled: true
      base_url: "https://api.deepseek.com/v1/chat/completions"
      model: "deepseek-chat"
      api_keys:
        - name: "deepseek_key_1"
          key: "YOUR_API_KEY_HERE"
          enabled: true
```

当前模板包含 DeepSeek、OpenAI、Claude、Gemini、Kimi、GLM 等服务配置样例。实际可用性取决于用户提供的 API key、网关地址、模型名称和网络环境。

### 5.2 配置安全规则

- 不提交 `global.yaml`、`renamer.yaml`、`classifier.yaml`、`sorter.yaml`、`evaluator.yaml`、`translator.yaml`；
- 不提交 `.translator-state.yaml`；
- 不提交任何真实 API key、token、secret 或 Bearer 凭据；
- 公开仓库中只保留 `*.example.yaml`；
- 修改配置后应先用少量样本验证，再批量运行。

## 6. 主命令与交互菜单

运行主命令：

```bash
hdt
```

未指定子命令时，HDT 会进入交互菜单。菜单包含全部主要分支：

```text
1) Renamer    批量重命名/标准化
2) Classifier 先 dry-run 生成 JSON,并默认打开 JSON 核对
3) Sorter     按研究需求智能分拣(默认 copy)
4) Classifier-Apply  从 JSON 清单执行移动(单独任务)
5) ScholarMD  学术文档编译/迁移
6) Translator 学术论文翻译
7) Evaluator  OCR/结构化提取质量评估
0) 退出
```

交互菜单适合人工使用。自动化脚本或 Agent 调用建议使用显式子命令。

查看主命令帮助：

```bash
hdt --help
```

查看各模块帮助：

```bash
hdt renamer --help
hdt classifier --help
hdt classifier-apply --help
hdt sorter --help
hdt scholarmd --help
hdt translator --help
hdt evaluator --help
```

HDT 同时提供独立入口：

```bash
hdt-renamer --help
hdt-classifier --help
hdt-classifier-apply --help
hdt-sorter --help
hdt-scholarmd --help
hdt-translator --help
hdt-evaluator --help
```

## 7. Renamer：文献重命名

Renamer 用于批量处理 PDF 文献。其基本流程为：扫描输入目录中的 PDF，抽取指定页码范围内的文本，调用 AI 服务提取题名、作者、年份、出版信息和文献类型，按照命名模板生成新文件名，并根据模式移动或重命名文件。

### 7.1 命令格式

```bash
hdt renamer -i ./papers -o ./renamed --service deepseek
```

常用参数：

```bash
hdt renamer \
  -i ./papers \
  -o ./renamed \
  --service deepseek \
  --start-page 1 \
  --end-page 10 \
  --mode category
```

参数说明：

| 参数 | 说明 |
| --- | --- |
| `-i, --input` | 输入目录。 |
| `-o, --output` | 输出目录，默认为 `./output`。 |
| `--service` | 使用的 AI 服务名，对应 `global.yaml`。 |
| `--start-page` | 抽取起始页。 |
| `--end-page` | 抽取结束页。 |
| `--mode` | `category` 或 `rename_only`。 |

### 7.2 处理模式

`category` 模式会在输出目录中创建分类子目录：

```text
处理成功/
处理失败/
问题文件/
```

`rename_only` 模式会在原位置直接重命名文件。

### 7.3 关键配置

`renamer.yaml` 中的重要配置包括：

- `processing.extraction.start_page`、`end_page`：默认抽取页码范围；
- `processing.performance.max_workers`：并发处理线程数；
- `directories.file_filtering.allowed_extensions`：允许处理的扩展名，默认主要面向 PDF；
- `file_naming.naming_patterns`：不同文献类型的命名模板；
- `file_naming.special_handling.ocr_prefix`：无法抽取文本时使用的前缀；
- `output_management.subfolder_names`：输出子目录名称。

### 7.4 输出与注意事项

- 文本无法抽取的 PDF 会被标记为需要 OCR；
- 问题文档会进入 `问题文件` 或加上 `[待处理]` 前缀；
- 处理失败文档会进入 `处理失败` 或加上失败标记；
- 同名文件会自动追加后缀以避免覆盖；
- 该模块会真实改名或移动文件，批量运行前应先使用少量样本测试。

## 8. Classifier：文献分类

Classifier 用于对 PDF 文献进行分类。其基本流程为：扫描输入目录，抽取 PDF 文本，调用 AI 服务判断分类，生成分类计划和日志。默认模式为 dry-run，即只生成计划，不移动文件。

### 8.1 推荐工作流

第一步，生成分类计划：

```bash
hdt classifier -i ./papers -o ./classified --mode hybrid
```

第二步，人工核对日志：

```text
logs/classification_details_*.json
logs/move_list_*.txt
```

第三步，确认无误后执行移动：

```bash
hdt classifier-apply --log logs/classification_details_20260101_120000.json
```

### 8.2 分类模式

| 模式 | 说明 |
| --- | --- |
| `predefined` | 优先使用配置中的预设分类。 |
| `dynamic` | 根据文献内容动态生成分类。 |
| `hybrid` | 预设分类优先，必要时回退到动态分类；默认推荐。 |

### 8.3 关键配置

`classifier.yaml` 中的重要配置包括：

- `processing.confidence.min_threshold`：最低置信度阈值；
- `processing.confidence.skip_low_confidence`：低置信度结果是否跳过；
- `classification.predefined_categories`：预设分类及关键词；
- `classification.modes.default_mode`：默认分类模式；
- `pdf_processing.max_pages_per_file`：每个 PDF 最多抽取页数；
- `file_management.operations.conflict_resolution`：目标冲突处理方式；
- `paths.log_folder`：分类日志输出目录。

### 8.4 输出与注意事项

- dry-run 阶段会生成 `classification_details_*.json` 和 `move_list_*.txt`；
- `classifier-apply` 会严格按照 JSON 日志中的 `planned_to` 执行移动；
- 低置信度文献可能被跳过或保留原位；
- 默认工作流强调“先复核，后移动”；
- 不建议绕过 JSON 清单直接批量移动。

## 9. Sorter：研究主题分拣

Sorter 用于按研究需求筛选和复制文档。其基本流程为：递归扫描输入目录，建立候选文件列表，第一轮按文件名进行批量筛选，第二轮对候选文档内容进行深度分析，最后将通过筛选的文件复制到输出目录并生成详细报告。

### 9.1 命令格式

```bash
hdt sorter -i ./papers -o ./selected -q "德国古典哲学与康德接受史" --service deepseek
```

常用参数：

| 参数 | 说明 |
| --- | --- |
| `-i, --input` | 源文件夹。 |
| `-o, --output` | 输出目录，默认为 `./output`。 |
| `-q, --query` | 研究需求或筛选主题。 |
| `--service` | 使用的 AI 服务名。 |
| `--mode-key` | 筛选模式，例如 `balanced`、`precise`、`broad`、`fast_first_round`。 |
| `--max-threads` | 最大线程数。 |

### 9.2 筛选模式

`sorter.yaml` 默认提供以下模式：

| 模式 | 说明 |
| --- | --- |
| `balanced` | 平衡效率和准确性，默认推荐。 |
| `precise` | 更高精度和更严格阈值，适合专业研究。 |
| `broad` | 更高召回率，适合探索性研究。 |
| `fast_first_round` | 仅运行第一轮文件名筛选，适合快速探索。 |

### 9.3 输出与注意事项

Sorter 默认执行复制操作，不移动原文件。输出目录中会生成自动命名的结果文件夹，并写入报告：

```text
智能分拣详细报告.txt
```

报告包含调用统计、API key 使用分布、第一轮评分、第二轮评分和筛选理由等信息。

默认支持的格式包括：

```text
.pdf, .docx, .doc, .txt, .md, .epub, .mobi, .rtf
```

该模块依赖 AI 服务判断相关性。筛选结果应被视为候选材料集合，而不是最终学术判断。

## 10. ScholarMD：学术 Markdown 迁移与编译

ScholarMD 提供三类操作：

| action | 说明 |
| --- | --- |
| `migrate` | 迁移或规范化 Markdown / PDF 衍生文本。 |
| `compile` | 将 Markdown 编译为 docx。 |
| `decompile` | 将 docx 反编译为 Markdown。 |

### 10.1 命令示例

```bash
hdt scholarmd --action migrate -i input.md -o output.md
hdt scholarmd --action compile -i paper.md -o paper.docx
hdt scholarmd --action decompile -i paper.docx -o paper.md
```

可选参数：

| 参数 | 说明 |
| --- | --- |
| `--keep-pages` | 在 migrate 时保留页码注释。 |
| `--source pdf` | 强制按 PDF 衍生文本处理。 |
| `--source doc` | 强制按 doc/docx 衍生文本处理。 |

### 10.2 外部依赖

`compile` 和 `decompile` 依赖系统中的 pandoc 环境。若系统未安装 pandoc，相关命令会失败。

### 10.3 输出与注意事项

- `migrate` 会写入指定输出 Markdown；
- `compile` 会写入指定 docx；
- `decompile` 会写入指定 Markdown，并可能抽取媒体资源；
- ScholarMD 不负责判断文献内容的学术正确性，只处理格式迁移和编译流程。

## 11. Translator：章节级翻译辅助

Translator 用于处理 Markdown 长文或章节级材料。其基本流程为：初始化分段状态，调用 AI 服务翻译，按需润色，检查术语一致性，最后导出结果。

### 11.1 工作流

初始化翻译状态：

```bash
hdt translator init -i chapter.md -o chapter_bilingual.md --source-lang zh --target-lang en
```

查看状态：

```bash
hdt translator status -i chapter.md
```

执行翻译：

```bash
hdt translator translate -i chapter.md --mode serial
```

润色译文：

```bash
hdt translator polish -i chapter.md
```

检查一致性：

```bash
hdt translator check -i chapter.md --glossary glossary.yaml
```

导出结果：

```bash
hdt translator export -i chapter.md -o chapter_final.md --format source-only
```

清理段落标记：

```bash
hdt translator clean -i chapter_final.md -o chapter_clean.md
```

### 11.2 状态文件

Translator 会在输入文件所在目录生成状态文件：

```text
<输入文件所在目录>/.translator-state.yaml
```

该文件记录源文件、输出文件、语言方向、分段、批次、翻译进度和 profile 路径。状态文件属于运行产物，不应提交到版本库。

### 11.3 分段与模式

Translator 会按 Markdown 行结构识别标题、正文、引用、脚注、表格、代码块等片段，并按阈值组织为 batch。

`translate` 支持两种模式：

| 模式 | 说明 |
| --- | --- |
| `serial` | 串行翻译，带有限滑动上下文，适合论文或章节。 |
| `parallel` | 并行翻译，不依赖上下文，适合相互独立的批量段落。 |

### 11.4 Profile 文件

Translator 可使用以下 profile：

```text
src/hdt/translator/profiles/glossary.example.yaml
src/hdt/translator/profiles/style.example.yaml
src/hdt/translator/profiles/journal.example.yaml
```

可在 `translator.yaml` 中设置默认路径，也可以通过命令行参数覆盖：

```bash
hdt translator init -i chapter.md --glossary glossary.yaml --style style.yaml --journal journal.yaml
hdt translator translate -i chapter.md --glossary glossary.yaml --style style.yaml
```

### 11.5 导出格式

`export` 支持以下格式：

| 格式 | 说明 |
| --- | --- |
| `source-only` | 输出目标译文为主的文件。 |
| `interleaved` | 源文和译文交错输出。 |
| `parallel` | 源文和译文并列结构输出。 |

导出时会生成或更新双语中间文件：

```text
<源文件名>_bilingual.md
```

### 11.6 能力边界

当前 Translator 适合章节级、长文级翻译辅助。它不等同于成熟的书籍翻译系统。整本书翻译还需要补充多章节 manifest、全书术语一致性、严格 segment 对齐、失败重试、审校状态和全书 QA 检查。

## 12. Evaluator：OCR 与结构化质量评估

Evaluator 用于评估 OCR 或结构化 Markdown 的质量。它支持三种模式：

| 模式 | 说明 |
| --- | --- |
| `ground-truth` | 使用底本文件与样本文件进行对照评估。 |
| `spot-check` | 没有底本时，对样本进行结构和语义抽检。 |
| `compare` | 多个样本与同一底本进行对比。 |

### 12.1 命令示例

使用底本和样本进行 OCR/结构化评估：

```bash
hdt evaluator --mode ground-truth --ground-truth gt.md --sample sample.md --report both
```

进行样本抽检：

```bash
hdt evaluator --mode spot-check --sample sample.md --report json
```

比较多个样本：

```bash
hdt evaluator --mode compare --ground-truth gt.md --sample sample_a.md sample_b.md --report both
```

指定模块：

```bash
hdt evaluator --mode ground-truth --ground-truth gt.md --sample sample.md --module ocr,structure
```

### 12.2 评估模块

| 模块 | 说明 |
| --- | --- |
| `ocr` | 计算 OCR 文本误差，包含字符/词级指标。 |
| `structure` | 检查页码锚点、标题、注释、格式规范等结构要素。 |
| `semantic` | 在高误差区域或抽检段落中调用 AI 服务进行语义检查。 |

### 12.3 配置与报告

`evaluator.yaml` 中的重要配置包括：

- `scoring.ocr_weights`：OCR 评分权重；
- `scoring.structure_weights`：结构评分权重；
- `scoring.overall_weights`：总分权重；
- `semantic.sample_rate`：语义抽检比例；
- `equiv_tables.enabled`：等价字表；
- `report.output_dir`：报告输出目录。

可用等价字表包括：

```text
cjk_variants.json
punctuation.json
gothic_latin.json
```

默认报告目录为：

```text
eval_reports/
```

报告格式支持：

```text
json, html, both
```

### 12.4 注意事项

- `ground-truth` 模式需要可靠底本；
- `spot-check` 和语义抽检会调用 AI 服务；
- 分数是质量评估辅助指标，不应替代人工校勘；
- 多样本 compare 模式适合比较不同 OCR 或结构化流程的输出质量。

## 13. JSON 输出与 Agent 调用

HDT 的主命令支持 `--json` 参数，用于输出更适合程序读取的结果：

```bash
hdt --json classifier -i ./papers -o ./classified
```

部分独立模块也提供自身的 `--json` 参数，例如：

```bash
hdt translator status -i chapter.md --json
hdt evaluator --mode ground-truth --ground-truth gt.md --sample sample.md --report json
```

该能力面向两类使用方式：

1. **脚本自动化**：在本地批处理流程中解析状态、摘要和错误信息。
2. **Agent 工作流**：由 Agent 调用 HDT 子命令，读取 JSON 输出，根据结果决定下一步操作。

在 Agent 场景中，HDT 应被视为受控工具层。Agent 可以协助执行任务、检查结果、组织流程，但学术判断、材料取舍和最终结论仍应由研究者负责。

## 14. 与 AIH-Infra 的关系

AIH-Infra 的整体架构可概括为材料层、检索层和理解层。HDT 主要服务于材料层及其周边工作流：

- 在材料入库前整理文件、规范命名、辅助分类；
- 在结构化转换后评估文本质量；
- 在翻译、整理、筛选等任务中保留可复核的中间状态；
- 为后续 RAG、Graph RAG、Agent RAG 提供更清洁、更稳定的输入材料。

HDT 的价值不在于替代人文学术训练，而在于减少重复性劳动，使研究者把精力集中到史料判断、语境重建、概念辨析和论证评估等更高阶任务上。

## 15. 典型工作流

### 15.1 文献入库前整理

```text
原始 PDF 目录
  → Renamer 规范命名
  → Classifier dry-run 分类
  → 人工复核 JSON/TXT 清单
  → Classifier Apply 执行移动
  → 进入后续 OCR / 结构化 / RAG 流程
```

### 15.2 研究主题材料筛选

```text
大型文献目录
  → Sorter 输入研究问题
  → 第一轮文件名筛选
  → 第二轮内容筛选
  → 复制候选材料到结果目录
  → 人工阅读和判断
```

### 15.3 结构化文本质量检查

```text
底本 Markdown + 样本 Markdown
  → Evaluator ground-truth
  → JSON / HTML 报告
  → 定位 OCR、页码锚点、标题结构问题
  → 回到 OCR 或结构化流程修正
```

### 15.4 章节级翻译辅助

```text
章节 Markdown
  → Translator init
  → translate
  → polish
  → check
  → export
  → 人工审校
```

## 16. 测试与验证

安装开发依赖后运行：

```bash
python -m compileall src tests
pytest -q
python -m build
```

CLI smoke test 可以覆盖主要入口：

```bash
hdt --help
hdt renamer --help
hdt classifier --help
hdt sorter --help
hdt scholarmd --help
hdt translator --help
hdt evaluator --help
```

当前测试主要覆盖：

- CLI help 入口；
- 包内配置资源；
- Translator 状态文件路径；
- Evaluator 本地最小评估流程。

测试不覆盖真实外部 API 调用。使用 AI 服务的功能需要用户自行配置 key，并用小样本验证。

## 17. 仓库卫生与安全

发布版仓库不应包含以下内容：

- `.venv/`、`venv/`、`env/`；
- `__pycache__/`、`*.pyc`；
- `*.egg-info/`、`build/`、`dist/`；
- `logs/`、`output/`、`classified/`、`eval_reports/`；
- `*sync-conflict*`；
- `.translator-state.yaml`；
- 真实 `global.yaml`、`translator.yaml` 等本地配置；
- 任何真实 API key、token、secret 或 Bearer 凭据。

## 18. Roadmap

后续增强方向包括：

- 书籍级翻译项目管理；
- 多章节 manifest 与批量处理；
- 全书术语表、人物表、地名表和风格记忆；
- 严格的 segment 对齐校验与失败重试；
- 脚注、引用、数字、日期和 Markdown 结构一致性检查；
- 局部重译、译文锁定和人工审校状态；
- 更稳定的 JSON schema，便于 Agent 调用；
- 与 AIH-Infra 后续 Agent RAG 工作流的集成。

## 19. 许可证

本项目采用 Mozilla Public License 2.0（MPL-2.0）发布。许可证全文见 [LICENSE](LICENSE)。

MPL-2.0 允许使用、复制、修改、分发和商业使用本项目代码；如果分发了对本项目源文件的修改，则这些修改后的文件需要继续以 MPL-2.0 开源。该协议在鼓励使用和改造的同时，保留 HDT 作为开源基础设施组件的开放属性。
