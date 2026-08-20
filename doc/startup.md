# FBA Label Splitter / Rebuilder - Codex STARTUP

## 1. 项目目标

开发一个 Python 项目，用于批量处理 Amazon FBA 标签 PDF。

输入 PDF 中包含多页标签，每页包含：

```text
条形码
ASIN / FNSKU
商品标题
```

例如源 PDF 第一页：

```text
X00590Q623
新品 - Multi-Layer Car Cover Custom Fit for 68, ...
```

目标是：

1. 逐页识别并提取：

   * BARCODE
   * ASIN
   * TITLE
2. TITLE 只用于识别、日志和校验，**最终 PDF 不保留 TITLE**。
3. 根据外部 `ASIN -> SKU` 映射文件补充：

   * SKU_NAME
   * MID
   * LEFT
   * RIGHT
4. 重建标签为：

```text
┌────────────────────────────────────┐
│              BARCODE               │
│                                    │
│               ASIN                 │
│               MID                  │
│                                    │
│ LEFT                         RIGHT │
└────────────────────────────────────┘
```

5. 每条标签独立输出一个 PDF。
6. 默认文件名：

```text
{SKU_NAME}.pdf
```

---

# 2. 输入文件

## 2.1 FBA PDF

示例：

```text
input/products.pdf
```

PDF 可能包含几十到几百页。

当前测试文件：

```text
106 pages
```

源标签页面约：

```text
100.37 mm × 40.15 mm
```

不要假设未来所有 PDF 页面尺寸完全一致。

---

## 2.2 ASIN Mapping

支持：

```text
.csv
.xlsx
```

标准字段：

```csv
ASIN,SKU_NAME,MID,LEFT,RIGHT
X00590Q623,TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+,Tozaroa Waterproof Car Cover,New,Made In China
```

字段含义：

| 字段       | 用途                       |
| -------- | ------------------------ |
| ASIN     | 与 PDF 标签中的 ASIN/FNSKU 匹配 |
| SKU_NAME | 输出 PDF 文件名               |
| MID      | ASIN 下方中部文字              |
| LEFT     | 左下角文字                    |
| RIGHT    | 右下角文字                    |

读取 Mapping 时：

* 自动 trim header
* 自动 trim value
* ASIN 强制按字符串读取
* 不允许 ASIN 被 Excel 转成数字
* ASIN 匹配区分大小写
* 空 MID / LEFT / RIGHT 允许
* SKU_NAME 不能为空

---

# 3. 核心设计原则

## 3.1 不重新生成条形码

这是本项目最重要的实现原则。

优先从原 FBA PDF 中直接提取 / 复制原始条形码。

当前 `products.pdf` 中条形码属于 PDF vector drawing，因此应使用 PyMuPDF：

```python
page.get_drawings()
```

识别条形码区域，再通过：

```python
output_page.show_pdf_page(...)
```

把源 PDF 条码区域作为 PDF Form XObject 复制到新 PDF。

必须尽量保持：

```text
原始条宽比例
原始编码
矢量精度
黑白颜色
```

禁止默认：

```text
OCR 条码
截图条码
重新生成条码
JPEG 化条码
```

除非后续明确启用 fallback。

---

# 4. ASIN 提取

优先使用 PDF text layer，不使用 OCR。

使用：

```python
page.get_text("words")
```

识别规则：

```regex
^[A-Z0-9]{10}$
```

当前主要数据类似：

```text
X00590Q623
X00590O4ZT
X00590LL1J
```

配置增加：

```yaml
extract:
  asin_regex: "^[A-Z0-9]{10}$"
```

如果一页：

```text
0 个 ASIN
```

则标记：

```text
ASIN_NOT_FOUND
```

如果：

```text
>1 个 ASIN
```

则标记：

```text
ASIN_AMBIGUOUS
```

不要猜测。

---

# 5. TITLE 提取

找到 ASIN 后，将其下方的文本区域识别为 TITLE。

TITLE 需要：

* 保存到 manifest
* 用于人工检查
* 不写入最终标签

例如：

```text
新品 - Multi-Layer Car Cover Custom Fit for 68,
Waterproof All Weather for Automobiles...
```

统一整理成一行：

```text
新品 - Multi-Layer Car Cover Custom Fit for 68, Waterproof All Weather ...
```

最终生成 PDF 中必须不存在这段文字。

---

# 6. Barcode 区域识别

优先级：

```text
1. Vector drawings
2. Embedded image
3. Configured fallback crop
```

### Vector

在 ASIN 上方寻找大面积黑色填充 drawing。

候选条件可以考虑：

```text
bbox.y1 < asin.y0
width > page_width * 0.50
height > page_height * 0.10
```

多个 drawing 时取：

```text
ASIN 上方
宽度最大
面积最大的 barcode group
```

当前 Amazon PDF 页面第一张标签条码大致位于页面上部。

禁止把 ASIN 文本一起剪入 barcode clip。

---

# 7. 输出 PDF

## 默认尺寸

第二个参考 PDF 的可见标签尺寸为：

```text
70 mm × 25 mm
```

因此 v1 默认输出：

```yaml
output:
  page_size_mode: fixed
  width_mm: 70
  height_mm: 25
```

同时保留：

```yaml
page_size_mode: source
```

未来可以切换为源 PDF 页面尺寸。

---

# 8. Layout Config

所有布局参数必须从 YAML Config 获取。

禁止把位置硬编码到业务代码。

坐标系统统一使用：

```text
原点：左上
单位：mm
字体：pt
```

推荐：

```yaml
layout:

  barcode:
    x0_mm: 0.5
    y0_mm: 0.65
    x1_mm: 70.0
    y1_mm: 8.7
    keep_horizontal_ratio: true
    allow_vertical_scale: true

  asin:
    anchor: center
    x_mm: 35.35
    baseline_y_mm: 13.04
    font_size_pt: 10
    font: helv

  mid:
    anchor: center
    x_mm: 35.0
    baseline_y_mm: 16.20
    font_size_pt: 5.5
    font: helv

  left:
    anchor: left
    x_mm: 5.92
    baseline_y_mm: 20.55
    font_size_pt: 9
    font: helv

  right:
    anchor: right
    x_mm: 63.80
    baseline_y_mm: 20.55
    font_size_pt: 9
    font: helv
```

以上初始值来自第二份 PDF 的实际布局。

目标视觉：

```text
BARCODE
        X0051G8GSR
 Tozaroa Waterproof Car Cover

 New                  Made In China
```

后续应只需要修改：

```text
config.yaml
```

即可调整位置和字号。

---

# 9. 字体策略

默认使用 PyMuPDF 内置：

```text
Helvetica / helv
```

原因：

* 无外部字体文件依赖
* Linux / Windows 行为稳定
* 接近参考 PDF
* 便于 Codex / CI 环境运行

允许通过 config 指定自定义字体：

```yaml
fonts:
  default:
    name: helv
    file: null
```

不要把第三方字体文件提交到仓库。

---

# 10. 文本对齐

实现通用函数：

```python
draw_text(
    page,
    text,
    x_mm,
    baseline_y_mm,
    font_size,
    anchor="left|center|right"
)
```

使用：

```python
fitz.get_text_length()
```

计算文本实际宽度。

逻辑：

```text
LEFT:
x = configured_x

CENTER:
x = configured_x - text_width / 2

RIGHT:
x = configured_x - text_width
```

---

# 11. 推荐项目结构

```text
fba-label-tool/
│
├── README.md
├── STARTUP.md
├── pyproject.toml
├── config.example.yaml
│
├── input/
│   ├── products.pdf
│   └── mapping.xlsx
│
├── output/
│   ├── labels/
│   └── reports/
│
├── src/
│   └── fba_label_tool/
│       ├── __init__.py
│       ├── cli.py
│       ├── config.py
│       ├── mapping.py
│       ├── extractor.py
│       ├── barcode.py
│       ├── renderer.py
│       ├── filename.py
│       ├── models.py
│       └── report.py
│
└── tests/
    ├── test_mapping.py
    ├── test_extract.py
    ├── test_layout.py
    └── test_filename.py
```

---

# 12. Python Dependencies

核心：

```text
PyMuPDF
PyYAML
openpyxl
```

开发：

```text
pytest
```

尽量不要引入：

```text
pandas
opencv
OCR
barcode generator
```

除非确实需要。

目标是让项目轻量、可维护。

---

# 13. 数据模型

建议：

```python
@dataclass
class SourceLabel:
    page_number: int
    asin: str
    title: str
    barcode_rect: fitz.Rect


@dataclass
class MappingRecord:
    asin: str
    sku_name: str
    mid: str
    left: str
    right: str
```

处理后：

```python
@dataclass
class OutputLabel:
    source: SourceLabel
    mapping: MappingRecord
    output_path: Path
```

---

# 14. Batch Workflow

完整流程：

```text
load config
    ↓
load mapping
    ↓
validate mapping
    ↓
open input PDF
    ↓
for each page:
    ↓
extract ASIN
    ↓
extract TITLE
    ↓
detect barcode
    ↓
lookup ASIN mapping
    ↓
create 70 × 25 mm PDF
    ↓
copy barcode
    ↓
draw ASIN
    ↓
draw MID
    ↓
draw LEFT
    ↓
draw RIGHT
    ↓
save individual PDF
    ↓
write manifest
```

---

# 15. CLI

目标命令：

```bash
python -m fba_label_tool build \
  --input input/products.pdf \
  --mapping input/mapping.xlsx \
  --config config.yaml \
  --output output
```

同时实现检查模式：

```bash
python -m fba_label_tool inspect \
  --input input/products.pdf \
  --output output/reports/extracted.csv
```

`inspect` 不生成标签，只输出：

```csv
PAGE,ASIN,TITLE,BARCODE_FOUND
1,X00590Q623,"新品 - Multi-Layer...",true
2,X00590O4ZT,"新品 - Multi-Layer...",true
```

这个功能必须有，方便正式生成前核对 ASIN。

---

# 16. 输出目录

例如：

```text
output/
├── labels/
│   ├── TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+.pdf
│   ├── ...
│
└── reports/
    ├── manifest.csv
    └── errors.csv
```

---

# 17. manifest.csv

每页必须留下处理记录：

```csv
PAGE,ASIN,TITLE,SKU_NAME,STATUS,OUTPUT_FILE
1,X00590Q623,"新品 - Multi-Layer ...","TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+",SUCCESS,"TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+.pdf"
```

---

# 18. 错误处理

至少区分：

```text
ASIN_NOT_FOUND
ASIN_AMBIGUOUS
BARCODE_NOT_FOUND
MAPPING_NOT_FOUND
DUPLICATE_ASIN_MAPPING
EMPTY_SKU_NAME
OUTPUT_FILENAME_CONFLICT
PDF_WRITE_FAILED
```

原则：

单页错误不要导致整个任务立即崩溃。

继续处理其他标签，最后统一生成：

```text
errors.csv
```

CLI 最后显示：

```text
Pages:          106
Success:        103
Failed:           3
Missing Mapping:  2
Barcode Error:    1
```

---

# 19. SKU_NAME 文件名处理

Windows 不允许：

```text
< > : " / \ | ? *
```

建立：

```python
sanitize_filename()
```

只替换非法字符。

不要随意改变：

```text
空格
-
_
+
()
[]
```

例如：

```text
TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+
```

应该完整保留。

---

# 20. SKU_NAME 重复

用户要求每条标签都是独立 PDF，因此两个 ASIN 如果对应同一个 SKU_NAME，不能覆盖文件。

默认策略：

第一条：

```text
SKU_NAME.pdf
```

发生重复：

```text
SKU_NAME__ASIN.pdf
```

例如：

```text
PK-M+.pdf
PK-M+__X00590Q623.pdf
```

同时在 manifest 记录：

```text
FILENAME_DUPLICATE
```

该策略也放到 config：

```yaml
output:
  duplicate_filename_strategy: append_asin
```

---

# 21. Barcode 缩放

允许：

```text
纵向缩放
```

尽量避免改变：

```text
横向 module 比例
```

目标区域约：

```text
x = 0.5 - 70 mm
y = 0.65 - 8.7 mm
```

如果原始条码宽高比与目标不同：

优先：

```text
保持完整 barcode width
调整 barcode height
```

绝不能裁掉左右有效条纹。

---

# 22. Verification

生成 PDF 后必须进行基础验证。

检查：

### PDF 页面尺寸

```text
70 × 25 mm
```

允许误差：

```text
±0.1 mm
```

### 文本内容

最终 PDF 中必须包含：

```text
ASIN
MID
LEFT
RIGHT
```

最终 PDF 中必须**不存在 TITLE**。

### Barcode

必须存在 barcode graphic。

### Mapping

最终 ASIN 必须与 Mapping ASIN 完全一致。

---

# 23. Preview 功能

增加：

```bash
--preview-pages 1,2,3
```

可只生成指定页面用于调版。

也支持：

```bash
--limit 1
```

用于第一次调整 config。

建议开发阶段首先只处理：

```text
products.pdf Page 1
ASIN = X00590Q623
```

Mapping：

```csv
ASIN,SKU_NAME,MID,LEFT,RIGHT
X00590Q623,TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+,Tozaroa Waterproof Car Cover,New,Made In China
```

生成结果应视觉接近提供的第二份 PDF。

---

# 24. Config Example

创建：

```text
config.example.yaml
```

内容：

```yaml
extract:
  asin_regex: "^[A-Z0-9]{10}$"

output:
  page_size_mode: fixed
  width_mm: 70
  height_mm: 25
  duplicate_filename_strategy: append_asin

layout:

  barcode:
    x0_mm: 0.5
    y0_mm: 0.65
    x1_mm: 70.0
    y1_mm: 8.7
    allow_vertical_scale: true

  asin:
    x_mm: 35.35
    baseline_y_mm: 13.04
    anchor: center
    font: helv
    font_size_pt: 10

  mid:
    x_mm: 35.0
    baseline_y_mm: 16.20
    anchor: center
    font: helv
    font_size_pt: 5.5

  left:
    x_mm: 5.92
    baseline_y_mm: 20.55
    anchor: left
    font: helv
    font_size_pt: 9

  right:
    x_mm: 63.80
    baseline_y_mm: 20.55
    anchor: right
    font: helv
    font_size_pt: 9

reports:
  manifest: true
  errors: true
```

---

# 25. Codex 第一阶段任务

不要一次性做复杂 GUI。

按照以下顺序实现：

```text
1. 创建项目结构
2. 创建 pyproject.toml
3. 实现 Config Loader
4. 实现 Mapping Loader
5. 实现 PDF Page ASIN / TITLE Extraction
6. 实现 Barcode Detection
7. 实现单页 PDF Renderer
8. 用 X00590Q623 完成单页测试
9. Render PDF 为 PNG 做视觉验证
10. 实现 106 页 batch
11. 实现 manifest / errors
12. 添加 pytest
13. 完善 README
```

单页通过之前，不要开始大规模重构。

---

# 26. Acceptance Criteria

项目完成必须满足：

* [ ] 可以直接读取多页 Amazon FBA PDF
* [ ] 每页正确提取 ASIN
* [ ] 可以提取 TITLE 用于日志
* [ ] 最终 PDF 不包含 TITLE
* [ ] 原始 barcode 被保留
* [ ] 不默认重新编码 barcode
* [ ] Mapping 可以读取 CSV
* [ ] Mapping 可以读取 XLSX
* [ ] MID / LEFT / RIGHT 从 Mapping 获取
* [ ] MID / LEFT / RIGHT 坐标可配置
* [ ] 字体大小可配置
* [ ] 输出尺寸可配置
* [ ] 默认输出 70 × 25 mm
* [ ] 每个标签独立 PDF
* [ ] 默认使用 SKU_NAME 作为文件名
* [ ] 文件名冲突不会覆盖
* [ ] 缺失 Mapping 会进入 errors.csv
* [ ] 批处理单页失败不会停止全部任务
* [ ] 有 inspect 模式
* [ ] 有 manifest.csv
* [ ] Page 1 可以正确生成：
  `TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+.pdf`

---

# 27. 最重要的限制

Codex 实现过程中务必遵守：

```text
DO NOT OCR unless necessary.
DO NOT regenerate barcode by default.
DO NOT rasterize the complete label.
DO NOT keep the Amazon product title in final output.
DO NOT hardcode MID / LEFT / RIGHT values.
DO NOT hardcode layout outside config.
DO NOT silently skip missing ASIN mappings.
DO NOT overwrite duplicate SKU filenames.
```

最终设计应保持简单：

```text
PDF
+
Mapping
+
Config
=
Individual SKU PDF Labels
```
