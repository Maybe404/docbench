# 两套原始快照的归档说明

保留首轮调查记录。这里的两个 ZIP 指原始快照，旧辅助脚本与原始路径只适用于归档工作区。DocBench 1.0 的安装和数据恢复方法请看[启动说明](../README.md)及[评测集说明](DATASETS.md)。

两份 ZIP 从各自根目录解压至同一目录，保留目录结构。原始文件未改名。两个上游快照的所有 3,080 个文件均与 Hugging Face LFS SHA-256 或 Git blob ID 一致。压缩包通过 CRC 检验。

- [OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench/tree/aa1ee96d106dbe53d0ae59474d75c6e6d9b53fec) 的 pages.csv 中 json_index 从 0 开始，对应 OmniDocBench.json 数组项。page_info.image_path 指向 images 下的文件。layout_dets 包含区域、类型、阅读顺序和按类型提供的 text、html、latex 等字段。注意 ignore、缺失内容与掩码。usable_html 仅统计未忽略且 HTML 非空的表格。按实际编码读取。参考[官方评测器](https://github.com/opendatalab/OmniDocBench)。
- [olmOCR-Bench](https://huggingface.co/datasets/allenai/olmOCR-bench/tree/54a96a6fb6a2bd3b297e59869491db4d3625b711) 的 checks.csv 每行关联一个 PDF、页码、JSONL 文件及行号（两者从 1 开始）。按 pdf 分组运行一次模型，再按各测试条件评分。present、absent 分别检查应出现和应排除内容，order 检查先后，math 检查公式，table 检查单元格关系。保留 max_diffs 等原参数。参考[官方测试器](https://github.com/allenai/olmocr/tree/main/olmocr/bench)。
- pdf_pages.csv 按 PyMuPDF 提取非空文字及页面图像资源粗分，无法判断隐藏文字正确性、扫描来源或可见混排。render_warnings.csv 记录提取文字及低分辨率渲染时产生诊断的文件。渲染成功不保证视觉正确。
- examples.html 内嵌 8 组样例。plan.md 说明补充方案。用 Python 3 安装 Pillow 和 PyMuPDF，在本目录运行 python audit.py 和 python render_check.py 可重新核验。两套分数分别报告，不能用测试点通过率替代全文准确率。
