# airPLS 论文复现验收

本例用 Zhang、Chen 和 Liang 的 airPLS 基线校正方法验收工作台的两种论文复现入口。论文的表 2 比较已知模拟峰的校正高度。这里在公开的作者示例信号上添加已知漂移，比较恢复漂移的 RMSE，检验的是方法在这一批公开信号上的表现。表 2 的原始模拟序列、随机种子和可直接对标的 RMSE 尚未核实。[论文，Analyst 2010](https://pubs.rsc.org/en/content/articlehtml/2010/an/b922045c) · [作者公开仓库固定版本](https://github.com/zmzhang/airPLS/tree/8a2f69d994745cbbc2d8fad1119c403d2fb2ce57)

- **只有论文**使用依据论文式 (5) 至 (10) 独立实现的适配器。记录论文没有给出的迭代上限，按式 (9) 对所有位置施加相同规则。任务的适配器无需访问仓库源码。
- **有 GitHub**以相同的指标脚本执行固定提交中的 `airPLS.py`。这版实现的函数默认 `λ=100`，正文表 2 的模拟实验指定 `λ=10`。源码还对两个端点额外赋权，两个入口因此可以得到不同结果。[作者函数](https://github.com/zmzhang/airPLS/blob/8a2f69d994745cbbc2d8fad1119c403d2fb2ce57/airPLS.py#L59-L84)
- **评价协议**从固定版 `p1p2.mat` 读取两条 900 点的公开示例信号。验证只读取 `p1`，冻结后正式评估只读取 `p2`。两条信号存于同一经哈希验真的文件，阶段划分由适配器遵守。每条路线按同一计划运行 `λ ∈ {10, 100, 1000}` 和差分阶数 `{1, 2}` 的六种组合，每种配置用 `11、29、47` 三个随机种子。对照使用论文表 2 的 ALS 参数，最大迭代次数统一为 15。每次运行计算拟合基线在加漂移前后的增量，与注入的漂移比较。[公开数据](https://github.com/zmzhang/airPLS/blob/8a2f69d994745cbbc2d8fad1119c403d2fb2ce57/p1p2.mat)

从项目根目录运行以下命令。需要 NumPy、SciPy、pypdf 和访问 GitHub 公共原始文件的网络连接。

```powershell
python -B examples/paper_reproduction/validate_airpls.py
```

驱动程序启动独立的本机工作台实例，通过与前端相同的 HTTP 接口创建两项任务。它先确认两条路线均能读取固定版本的作者手稿，并且只有 GitHub 入口读取仓库源码。随后提交预先整理的参数记录和适配器，验证工作台会拦截未经裁决的排程及冻结前的正式评估。产物保留在 `.research-data/airpls-validation-*`。`airpls-results.json` 汇总资料来源、冻结哈希、逐次试验值和验收报告。运行示例无需配置外部模型服务。[固定版本的公开手稿](https://raw.githubusercontent.com/zmzhang/airPLS/8a2f69d994745cbbc2d8fad1119c403d2fb2ce57/airPLS_manuscript.pdf)
