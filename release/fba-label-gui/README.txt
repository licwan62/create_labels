FBA Label GUI 1.0.0
===================

用途
----
从 Amazon FBA 多页 PDF 提取 FNSKU 和原始矢量条码，按 FNSKU 映射 SKU，
为每页生成独立标签 PDF。商品标题只进入报表，不进入最终标签。

发布内容
--------
1. FBA_Label_GUI.exe：Windows 单文件版本，双击运行，不需要安装 Python。
2. fba_label_gui.py：独立 Python 脚本，不依赖原项目 src 目录。
3. requirements.txt：从脚本运行时所需依赖。
4. build_windows.bat：需要重新构建 EXE 时使用。

映射格式
--------
CSV 和 XLSX 均支持，标准表头：

ASIN,FNSKU,SKU,MID,LEFT,RIGHT

旧格式 ASIN,SKU_NAME,MID,LEFT,RIGHT 也兼容，其中旧 ASIN 列按 FNSKU 解释。

使用步骤
--------
1. 选择源 PDF。
2. 选择 CSV 或 XLSX 映射文件。
3. 选择输出目录。
4. 如需调整版式，打开“设置”页；界面默认值来自发布时的 config.yaml。
5. 可先点击“仅检查 PDF”，确认 FNSKU 和条码识别结果。
6. 点击“生成标签”。

输出目录
--------
labels\             独立 PDF 标签
reports\manifest.csv
reports\errors.csv
reports\extracted.csv（仅检查时生成）

默认版式
--------
内容区域：70 × 25 mm
四周 padding：1 mm
最终页面：72 × 27 mm

从 Python 运行
---------------
python -m pip install -r requirements.txt
python fba_label_gui.py
