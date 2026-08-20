# FBA Label Splitter / Rebuilder

将多页 Amazon FBA 标签 PDF 拆分并重排为独立标签。源标签上的 10 位代码是 FNSKU；工具使用 **FNSKU → SKU** 关联映射，并直接复制源 PDF 中的矢量条码，不进行 OCR、截图或重新编码。商品标题仅写入检查报表，不进入最终标签。

## 安装

需要 Python 3.10 或更高版本：

```powershell
python -m pip install -e .
```

开发与测试：

```powershell
python -m pip install -e ".[dev]"
pytest
```

## 映射文件

支持 UTF-8 CSV 和 XLSX，字段固定为：

```csv
ASIN,FNSKU,SKU,MID,LEFT,RIGHT
B0HFTEST01,X00590Q623,TO-BK DOD Dkt CLBQAD B52 Y0011 PK-M+,Tozaroa Waterproof Car Cover,New,Made In China
```

表头和值会自动去除首尾空格。FNSKU 区分大小写并作为查找键；`SKU` 必填；ASIN 和其余三个文本字段允许为空。XLSX 中的 ASIN/FNSKU 列应设置为文本，避免 Excel 在保存前改变原值。旧格式 `ASIN,SKU_NAME,MID,LEFT,RIGHT` 仍可读取，其中旧 `ASIN` 列按 FNSKU 解释。

## 先检查源 PDF

```powershell
python -m fba_label_tool inspect `
  --input doc/input/production.pdf `
  --config config.yaml `
  --output output/reports/extracted.csv
```

报告包含 `PAGE,FNSKU,TITLE,BARCODE_FOUND`，适合正式生成前人工核对。

## 生成标签

```powershell
python -m fba_label_tool build `
  --input doc/input/production.pdf `
  --mapping mapping.csv `
  --config config.yaml `
  --output output
```

调版时可只处理部分页面：

```powershell
python -m fba_label_tool build --input doc/input/production.pdf --mapping mapping.csv --config config.yaml --output output --preview-pages 1,3-5
python -m fba_label_tool build --input doc/input/production.pdf --mapping mapping.csv --config config.yaml --output output --limit 1
```

输出结构：

```text
output/
  labels/       每条标签一个 PDF
  reports/
    manifest.csv
    errors.csv
```

默认保留 70×25 mm 的标签内容区，并通过 `output.padding_mm: 5` 在四周增加 5 mm 白边，因此成品页面为 80×35 mm。padding 设为 `0` 时恢复 70×25 mm。文件名为 `{SKU}.pdf`。Windows 非法文件名字符会替换为 `_`；同名 SKU 的后续标签使用 `{SKU}__{FNSKU}.pdf`，不会静默覆盖。

## 配置

所有标签坐标和字号均位于 `config.yaml`，坐标单位为 mm、字号单位为 pt、原点为左上角。可复制 `config.example.yaml` 作为新配置。

- `output.page_size_mode`: `fixed` 或 `source`
- `output.padding_mm`: 添加在内容区四周的白边，默认 5 mm
- `layout.barcode`: 源条码在新标签中的目标区域
- `layout.fnsku/mid/left/right`: 文本锚点、基线、字号和字体
- `fonts.default.file`: 可选自定义字体文件，默认使用 PyMuPDF 内置 Helvetica
- `extract.barcode_fallback_crop_mm`: 仅在无法自动找到矢量/图片条码时启用的源页面裁剪区域

条码检测优先级为矢量绘图、嵌入图片、显式配置的 fallback crop。单页错误不会中断后续页面，状态会写入 `errors.csv`。
