# FBA 标签生成工具 · Codex 重构启动文档

## 目标

把现有 Python FBA 标签工具改成运行在阿里云 Linux ECS 上的 Web 应用。操作者用 Workbench 上传源 PDF，在 Web 页面选择 PDF、填写 `FNSKU → SKU` 映射、设置整批标签文案，然后从浏览器下载成品。

```text
Workbench 上传源 PDF → Web 选择 PDF → 编辑映射或粘贴 TSV → 设置批量文案 → 生成并下载
```

## 1. 源 PDF 与 Workbench

- 在 ECS 配置专用源文件目录，例如 `/var/lib/fba-label-tool/inbox`。运维人员通过 Workbench 终端连接的文件管理上传 PDF。Workbench CLI 也可以上传同一目录。Web 页面提供源 PDF 列表和刷新按钮，显示文件名，操作者从列表选择本批源文件。
- Web 服务只从配置的源文件目录读取选中的 PDF。列表和提交都校验路径和文件类型，拒绝目录外路径及指向目录外的符号链接。打开 PDF 时检查文件可读、可解析、未加密并且有页面。文件仍在传输或无法读取时，提示待 Workbench 上传完成后重试。
- 选择文件后显示总页数、可识别的 FNSKU 和对应页码。切换源 PDF 时重新检查映射覆盖情况。

## 2. Web 映射输入

页面提供可增删行的两列表格 `FNSKU`、`SKU`，以及可粘贴 Excel 两列内容的 TSV 输入区。表格与 TSV 共用同一份映射，粘贴导入后填入表格，可继续逐行修改。Web 映射只提交这两列，用户无需提供 ASIN 或 mapping 文件。

以下示例两列之间使用真实 Tab。首行 `FNSKU`、`SKU` 表头可省略。

```tsv
FNSKU	SKU
X00590Q623	TO-BK_DOD_Dkt_CLB/QAD_B52_Y0011_PK-M+
X00590O4ZT	TO-BK_RAM_1500_CRE_B64_Y0918_PK-XL
```

- 支持 LF 和 CRLF，忽略全空行，去掉字段首尾空白。FNSKU 和 SKU 都按字符串处理，保留大小写、前导零和 SKU 内部字符。FNSKU 大小写敏感，格式沿用服务端 `extract.fnsku_regex`。
- 表格和 TSV 统一校验空字段、重复 FNSKU。TSV 另外校验每行必须恰好两列。错误显示行号和原因。整段粘贴校验通过后才用它更新表格，校验失败时保留原内容。导入操作若会替换已有内容，在按钮上明确标示。
- PDF 需要的映射缺失时，页面列出缺失 FNSKU 和对应页码。生成时把缺失映射记为 `MAPPING_NOT_FOUND`，继续处理其余页。
- 已有 `mapping.csv` 可作为取数来源，把其中 `FNSKU`、`SKU` 两列复制为 TSV 即可。Web 映射与文案随本次生成请求提交。

## 3. 批量文案

页面提供三个批次级输入框。新批次自动填入以下值，操作者可修改或清空任意字段。提交时把同一组值用于本批每条生成的标签，空值对应位置留白。

| 字段 | 默认值 | 标签位置 |
| --- | --- | --- |
| `MID` | `Tozaroa Waterproof Car Cover` | FNSKU 下方居中 |
| `LEFT` | `New` | 左下角 |
| `RIGHT` | `Made In China` | 右下角 |

在服务端集中定义这三个默认值，网页渲染与请求缺省值取同一处。区分字段未提交和用户显式提交空字符串。

## 4. 生成与浏览器导出

- Web 提供「生成标签」和「下载 ZIP」。按源 PDF 页序生成，每个成功页输出独立 PDF，另可从结果页下载单张 PDF。页面显示总页数、成功数、失败数及失败页原因。
- ZIP 沿用 `labels/` 和 `reports/` 结构。`labels/` 收录成功的标签，`reports/` 包含 `manifest.csv` 和 `errors.csv`，可从 Web 单独下载两份报表。部分成功仍可下载 ZIP。全部失败时页面列出原因并提供报表下载。
- 文件名使用 `{SKU}.pdf`，复用 `sanitize_filename()`。默认同名时尝试 `{SKU}__{FNSKU}.pdf`，再遇冲突时记录 `OUTPUT_FILENAME_CONFLICT`。报表标明实际输出文件名，避免静默覆盖。
- `manifest.csv` 按页记录 `PAGE,ASIN,FNSKU,TITLE,SKU,STATUS,OUTPUT_FILE`，Web 生成的 `ASIN` 留空以兼容现有表头。`errors.csv` 收录失败页。保留现有 CSV 编码和状态，导出报表时防止用户填写的 SKU 被表格软件当成公式。
- 各批次写入独立的服务端工作目录。生成提交时固定所选源文件、映射和文案，完成后再提供下载。下载路由只允许访问该批次已登记的文件，并沿用 Web 应用的访问控制。

## 5. 复用现有 Python 核心

| 现有文件 | 重构要求 |
| --- | --- |
| `src/fba_label_tool/cli.py` | 把逐页检查、生成、命名和状态汇总提取为可调用的 Python 服务，CLI 与 Web 调用同一实现。Web 直接传入已校验的数据。 |
| `src/fba_label_tool/mapping.py`、`models.py` | Web 将 `FNSKU`、`SKU` 和批量文案构造成内存中的 `MappingRecord`，内部 `asin` 传空字符串。保留 CLI 对现有 CSV/XLSX 和旧列名的兼容。 |
| `src/fba_label_tool/extractor.py`、`barcode.py` | 从 PDF 文本层提取 FNSKU，保留矢量、嵌入图片、显式裁剪的识别顺序。识别失败或有歧义时报告原有状态。 |
| `src/fba_label_tool/renderer.py`、`config.py` | 复用 `show_pdf_page` 复制源条码，并逐页验证生成结果。商品原标题只用于检查与报表。布局继续由部署端 YAML 控制。 |
| `src/fba_label_tool/filename.py`、`report.py` | 复用文件名清洗、冲突检查和报表生成。Web 根据返回的结构化结果呈现状态。 |

标签内容区按现有配置为 70 × 25 mm，成品每边另加 `output.padding_mm`。当前仓库 `config.yaml` 设置为 1 mm，对应 72 × 27 mm。`config.example.yaml` 设置为 5 mm，对应 80 × 35 mm。部署时显式指定实际配置路径，验收按实际配置核对尺寸与排版。

## 6. ECS 部署约定

以单台 Linux ECS 和单个 Python Web 服务为首版。建议用 Flask 加服务端模板和少量 JavaScript 完成表格编辑、TSV 粘贴与导出，Linux 上由 Gunicorn 和 systemd 启动。浏览器通过 ECS 已有的受控 Web 入口访问。部署参数包括源 PDF 目录、批次工作目录、标签 YAML 路径和监听地址。

1. 打包应用源码、依赖声明和运行所需配置模板。使用 Workbench 文件管理上传发布包到 ECS 并解包至版本目录。正式 PDF 上传到数据目录，发布包和数据目录独立。[阿里云 Workbench 文件上传说明](https://www.alibabacloud.com/help/zh/ecs/user-guide/use-workbench-to-upload-a-file-to-a-linux-instance)
2. 创建 Python 虚拟环境并安装项目及 Web 依赖。运行账户需能读取源 PDF 和 YAML，并能写入批次目录。按目标实例已有的 Web 入口配置访问，从浏览器验证页面可用。
3. 自动化上传可在已配置的 Workbench CLI 中使用下方命令。先设置实际的 `$instanceId`、`$region` 和 `$release`，为发布包使用独立版本名。[阿里云 Workbench CLI 说明](https://www.alibabacloud.com/help/zh/ecs/user-guide/use-workbench-cli-to-manage-ecs-instances)

```powershell
workbench upload "./$release.tar.gz" "/tmp/$release.tar.gz" --instance-id $instanceId --region $region
```

## 7. 实施与验收

1. 抽出 CLI 和 Web 共用的批处理逻辑，用现有 CLI 测试保护标签和报表行为。
2. 实现源 PDF 列表和检查、两列映射表格、TSV 解析、默认文案与批量覆盖，再接上生成结果页和下载。
3. 本地用 `doc/input/production.pdf` 前两页和上面的 TSV 验证，再用该 PDF 的全部 106 页做回归。全量回归可从现有 `mapping.csv` 取两列映射。
4. 补齐本地启动与 ECS 部署说明。使用 Workbench 上传发布包和样本 PDF，通过浏览器走完整流程。

- [ ] Workbench 上传源 PDF 后，Web 刷新即可选择并显示页数和提取的 FNSKU。
- [ ] 手工表格输入和粘贴带表头或无表头的 TSV 都能生成同样的映射。重复 FNSKU、缺列和空字段有可定位的提示。
- [ ] 页面预填三个指定文案。修改任意字段后本批统一生效，清空时留白。
- [ ] 样本第一页输出 `TO-BK_DOD_Dkt_CLB_QAD_B52_Y0011_PK-M+.pdf`。PDF 保留原条码和 FNSKU，打印文案正确，商品原标题只出现在报表。使用仓库 `config.yaml` 时输出尺寸为 72 × 27 mm，偏差不超过 0.1 mm。
- [ ] Web 可直接下载 ZIP、单张 PDF 和报表。缺映射或条码错误可定位到页，部分成功仍可下载有效标签，同名 SKU 不覆盖。
- [ ] 现有 CLI 的 `inspect`、`build` 和 CSV/XLSX 兼容性测试通过。
