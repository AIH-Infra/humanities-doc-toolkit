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
| PDF Quality | `hdt pdf-quality` | 检查 PDF 是否有文字层及质量，`--move` 会移动问题文件。 | 默认不改动。 |
| PDF Layers | `hdt pdf-layers` | 判定文字层类型（原生/不可见 OCR 层/叠加层/纯图像），`--strip OUTDIR` 输出去除不可见层的副本。 | 只读；副本写入新目录，不覆盖。 |

## 4. 安装

HDT 要求 Python 3.10 或更高版本。建议使用 Python 3.12。ScholarMD 还需要在 PATH 中安装 [pandoc](https://pandoc.org/)（如 `winget install JohnMacFarlane.Pandoc`）。

### 4.1 推荐安装方式

在项目目录中安装：

```bash
py -3.12 -m pip install --user -e .
```

安装开发与测试依赖：

```bash
py -3.12 -m pip install --user -e ".[dev]"
```

如果你已经把 `C:\Users\<用户名>\AppData\Roaming\Python\Python312\Scripts` 加入 PATH，就可以直接运行：

```bash
hdt --help
```

### 4.2 改完代码后是否需要重新安装

如果你使用的是 `-e`（editable）安装，那么：

- **普通源码修改通常不需要重新安装**；
- 重新打开终端后，`hdt` 通常会直接使用最新源码；
- 只有在以下情况才建议重新执行一次安装：
  - 新增或修改了依赖；
  - 修改了 `pyproject.toml`；
  - 修改了 console scripts / 入口点；
  - 你不是用 `-e` 安装，而是普通 `pip install .`。

重新安装命令：

```bash
py -3.12 -m pip install --user -e .
```

可通过以下命令检查实际入口：

```bash
py -3.12 -m pip show humanities-doc-toolkit
hdt --help
```

### 4.3 一键启动脚本

Windows：

```bat
run_windows.bat
```

macOS、Linux 或 WSL：

```bash
bash run.sh
```

macOS Finder 双击入口：

```bash
bash run.command
```

这些脚本会在项目目录下创建并使用 `.venv`，然后通过 `.venv` 中的 Python 启动 `python -m hdt.cli`。

注意：

- `run_windows.bat` 会在脚本目录中运行，并在结束时停留窗口；
- `run.sh` / `run.command` 使用严格模式（`set -euo pipefail`），如果创建虚拟环境、安装依赖或启动 CLI 失败，会立即退出并把错误写入日志；
- 如果一键启动看起来像“闪退”，优先检查项目目录下的 `run_windows.log`、`run_unix.log` 或 `run_macos_launch.log`；
- Windows 脚本会优先使用项目内 `.venv`，不会依赖你当前 shell 中的 `hdt` 命令是否已经在 PATH 中。

## 5. 首次运行与配置文件

HDT 默认使用项目目录下的 `configs/`（可编辑安装），可用环境变量 `HDT_CONFIG_DIR` 覆盖；普通 pip 安装时回退到用户目录（Windows `%APPDATA%\hdt`，其他系统 `~/.config/hdt`）。

默认配置路径为：

```text
configs/global.yaml
configs/renamer.yaml
configs/classifier.yaml
configs/sorter.yaml
configs/evaluator.yaml
configs/translator.yaml
```

其中 `configs/global.yaml` 用于配置 AI 服务、模型和 API key。各模块专用配置文件用于控制具体工具行为。

如果这些文件不存在，CLI 会在启动时自动从包内示例模板创建到 `configs/` 中。

仓库中保留的模板来源为：

```text
src/hdt/resources/configs/*.example.yaml
```

本地运行产生的真实配置文件不应提交到版本库。示例配置中的 key 应保持为占位符，例如：

```yaml
key: "YOUR_API_KEY_HERE"
```

如果你此前把真实 key 写在项目根目录的 `global.yaml` 中，请迁移到 `configs/global.yaml`，因为新的默认链路会优先读取 `configs/`。

### 5.1 全局 AI 服务配置

`configs/global.yaml` 的核心结构为：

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

- 不提交 `configs/global.yaml`、`configs/renamer.yaml`、`configs/classifier.yaml`、`configs/sorter.yaml`、`configs/evaluator.yaml`、`configs/translator.yaml`；
- 不提交翻译状态文件 `.*.translator-state.yaml`、旧版 `.translator-state.yaml` 或对应的锁文件；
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
8) PDF Quality PDF OCR 质量检查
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
| `--service` | 使用的 AI 服务名，对应 `configs/global.yaml`。 |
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

`configs/renamer.yaml` 中的重要配置包括：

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

### 7.5 撤销与失败处理

- AI 调用失败、解析失败的文件**一律不移动、不改名**，保持原样，记在结果里；连续多次 AI 失败（默认 5 次，`processing.performance.max_consecutive_ai_failures`）会熔断，其余文件不再处理。
- 每次真实运行都会写一份 journal（JSONL，默认在输出目录 `renamer_journal_<时间>.jsonl`，可用 `--journal` 指定），逐条记录移动意图与结果。
- 撤销：`hdt renamer --undo <journal>`（可加 `--dry-run` 先看），按倒序把文件挪回原处；只在"新位置存在、原位置空着"时才挪，绝不覆盖。
- `--json` 时标准输出只有一个 JSON 对象，过程信息走标准错误。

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

`configs/classifier.yaml` 中的重要配置包括：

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

`configs/sorter.yaml` 默认提供以下模式：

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

## 11. Translator：长文与整书翻译

Translator 处理 Markdown 长文、章节乃至整本书（Contexture / OCR 导出的 Markdown）。流程：初始化分段状态 → 调用 AI 服务翻译 → 自动质检 → 按需润色 → 导出。中途中断可以接着跑，原文改动后可以只补译改过的段落。

### 11.1 工作流

```bash
hdt translator init -i book.md --source-lang en --target-lang zh   # 分段，生成状态文件
hdt translator translate -i book.md --mode parallel --workers 8     # 翻译（可反复运行，只译待译/失败段）
hdt translator status -i book.md                                    # 进度、质检汇总、原文是否改动
hdt translator qa -i book.md                                        # 按当前规则与术语表重新质检（不调用模型）
hdt translator translate -i book.md --segments 262,270              # 指定段落重译
hdt translator polish -i book.md                                    # 润色（可选）
hdt translator export -i book.md --format source-only               # 导出译文
```

`init` 的语言对与分段阈值默认取 `configs/translator.yaml`。已有译文时 `init` 拒绝覆盖，确需重来加 `--force`。

### 11.2 状态文件与文档锁

每篇文档一个状态文件，放在原文旁边：

```text
<目录>/.<文件名>.translator-state.yaml
```

记录分段、每段状态（pending / translated / review / polished / approved / failed）、译文、润色前旧稿（`drafts`）、质检问题（`qa`）、错误与每批用量。每翻完一批原子保存一次，中断最多损失一批。旧版同目录共用的 `.translator-state.yaml`，只要记录的源文件就是本文件，仍会继续使用。

翻译与润色期间持有文档锁 `.<文件名>.translator-state.lock`，同一文档不能被两个进程同时写；进程崩溃留下的锁超过 30 分钟（`lock_stale_seconds`）没有心跳会自动接管。

### 11.3 分段

- 分段单位是 Markdown 段落：硬换行的多行正文合为一段，行尾连字符断词会接回。
- 被分页截断的段落（中间只隔着页码 `{N}`、分隔线、页注释，上一段没有句末标点，下一页小写开头）合为一段翻译，导出时页码放在这段译文之后。
- 页码 `{N}`、分隔线、单独成行的图片、纯锚点 HTML 原样保留，不送翻译；代码块不翻译。
- 原文改动后，每个动作都会按内容哈希重新对齐：没改的段落保留译文，改过的回到待译，对不上的旧译文存进 `orphans`。

### 11.4 稳健性

- 模型输出用编号标记 `[[S1]]` 对齐，缺段、多段、重号都能发现；回复前的开场白会被忽略。
- 回复被截断、编号对不上、或某段译文长短明显不成比例（疑似内容在段间挪动）时，先原样重试一次，再把批次对半拆开递归处理；拆到单段仍失败只把该段记为 failed，下次运行自动重试。
- 鉴权失败、配置错误等再试无用的错误会让整次运行停下。
- `translator.max_job_tokens` 可设用量上限，到达后停止，剩余段落保持待译。

### 11.5 自动质检

每段译文都会检查：空译文、漏译（译文与原文几乎相同）、长度比例异常、脚注引用 `[^n]` 不一致、三位以上数字（年份、页码）缺失、术语表未遵守、标题标记丢失。有问题的段落标为 `review`，译文保留不丢弃。书目条目、纯引注、只有人名的短段、源语言之外的文字（如中文论文里的德文书目）照录原文不算漏译；"1760s" 译成"18世纪60年代"不算缺数字。

### 11.6 润色

`polish` 只处理 translated / review 段落，覆盖前把旧译文存入 `drafts`；润色稿的质检问题比原译文多时不采用。润色后状态为 `polished`，`approved` 留给人工确认。

### 11.7 Profile 文件

```text
src/hdt/translator/profiles/glossary.example.yaml
src/hdt/translator/profiles/style.example.yaml
src/hdt/translator/profiles/journal.example.yaml
```

术语表只把本批原文中出现过的词条放进提示。可在 `configs/translator.yaml` 设默认路径，或用 `--glossary` / `--style` 覆盖。

### 11.8 导出格式

| 格式 | 说明 |
| --- | --- |
| `source-only` | 只保留译文（未译段落保留原文）。 |
| `interleaved` | 原文与译文交错。 |
| `parallel` | 原文全文 + 分隔线 + 译文全文（按状态文件中的语言对区分）。 |

导出时会生成双语中间文件 `<源文件名>_bilingual.md`；`init` 默认的输出文件名是 `<源文件名>_translated.md`。有待译或失败段落时导出状态为 `partial`。

### 11.9 实测与能力边界

2026-12-05 实测：一本 281 页的英文学术论文集（OUP 2017）英译中，`gpt-6-luna`，parallel 8 并发，首轮约 5 分钟、约 54 万 token、无失败；修正后 1228 段中 14 段待人工审，281 个页码标记全部保留。

尚未覆盖：脚注跨页续接；全书术语自动抽取；按章节带上下文的并行模式。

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

`configs/evaluator.yaml` 中的重要配置包括：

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

### 14.1 个人版与服务版

同一套引擎，两个入口，差别只在运行约束：

| | 个人版 `hdt` | 服务版 `hdt-worker` |
| --- | --- | --- |
| 使用场景 | 本机一人使用 | AIH-Infra 文献处理服务网关派发任务 |
| 交互菜单 | 有 | 无 |
| 路径 | 不限 | 必须在任务工作区内，越界拒绝（撤销前也核对 journal 中的路径） |
| AI 服务 | 本机配置中的任一服务 | 部署方白名单；任务参数不能指定端点或密钥 |
| 用量 | 不限 | 每任务 token 上限、并发上限 |
| 记录 | 可选 | 必写 `events.jsonl`（进度事件）、`run_manifest.json`（版本、模型、提示词指纹、输入哈希、用量；已脱敏）、`result.json` |

服务版调用：

```bash
hdt-worker --job job.json --job-dir "./job" --workspace "./workspace" \
           --global-config "./global.yaml" --allowed-services deepseek \
           --max-job-tokens 2000000 --max-workers 4
```

`job.json` 形如 `{"tool": "translator", "action": "translate", "params": {"input": "book.md", "mode": "parallel"}}`。退出码：0 成功、3 部分完成、1 出错、2 被拒绝。目前接入 translator（init / translate / polish / status / qa / check / export）与 renamer（run / undo）。代码入口是 `hdt.core.run_job`。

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

### 15.4 长文与整书翻译

```text
书籍 / 章节 Markdown（Contexture 导出）
  → translator init（--source-lang / --target-lang，可带 --glossary）
  → translate（整书用 --mode parallel --workers 8；论文用 serial）
  → status / qa：看 review 段落的问题类别，必要时 --segments 指定重译
  → polish（可选）
  → export（source-only 译文；interleaved 双语对照）
  → 人工审校 review 段落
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

- CLI help 入口、包内配置资源、Evaluator 本地最小评估流程；
- 统一 AI 客户端：截断检测、429/5xx 重试、密钥鉴权失败下线、`temperature: null`；
- Renamer：失败不移动、熔断、journal 与撤销、`--json` 输出纯净、文件名清洗；
- Translator：编号对齐、截断/错位拆批、单段失败、鉴权中止、原文改动后重对齐、逐批落盘、质检、润色、分页拼接、文档锁；
- 服务版：工作区越界拒绝、参数与服务白名单、用量上限、事件与运行清单、`hdt-worker` 端到端。

模型调用由本地假服务（`tests/fake_llm.py`，OpenAI 兼容）模拟，不需要真实密钥。真实模型的效果仍需用小样本实测（见 11.9）。

```bash
PYTHONPATH="src;." python -m pytest -q tests      # Windows；Linux/macOS 用 src:.
```

## 17. 仓库卫生与安全

发布版仓库不应包含以下内容：

- `.venv/`、`venv/`、`env/`；
- `__pycache__/`、`*.pyc`；
- `*.egg-info/`、`build/`、`dist/`；
- `logs/`、`output/`、`classified/`、`eval_reports/`；
- `*sync-conflict*`；
- 翻译状态和锁文件；
- 真实 `configs/global.yaml`、`configs/translator.yaml` 等本地配置；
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

本版 Humanities Doc Toolkit（HDT）采用 [GNU AGPL 第 3 版](LICENSE)（AGPL-3.0-only）。适用的第 7 条附加条款见 [NOTICE](NOTICE)。

### 来源署名

对源码中指向 NOTICE 且 AIH-Infra 有权设定附加条款的贡献，须在相关材料或包含它的作品所显示的适当法律声明中保留以下署名。

> Humanities Doc Toolkit (HDT) — Baireinhold / AIH-Infra

下游须如实说明来源，合理区分修改版与原版。未经许可，不得借作者或许可方的名义暗示其为衍生产品背书。

### 分发和在线服务

- 分发受许可覆盖的程序须保留相应版权及许可声明。分发修改版须显著标明修改和日期，按 AGPL 授权受其覆盖的整个作品。分发目标代码须按第 6 条提供对应源码或合规的获取方式。
- 如果修改后的程序支持远程网络交互，须向所有通过网络与该版本交互的用户显著提供免费获取该版本完整对应源码的机会。源码须与实际运行的修改版对应，并包含适用的构建和安装脚本。
- 建议在服务的“关于”页面或 API 文档中同时列出上述署名、[项目地址](https://github.com/AIH-Infra/humanities-doc-toolkit)、部署版本、修改说明和对应源码下载入口。

早期 Baireinhold 版本中沿用的 MIT 材料保留[原许可及版权声明](LICENSE-MIT)。第三方材料遵循各自许可。已按旧许可取得的版本继续适用原授权。
