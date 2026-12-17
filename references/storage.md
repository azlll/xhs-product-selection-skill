# 项目、账号、任务及文件位置

默认对话处理。仅用户要求生成文件或留档时按下文创建任务。长期档案、历史追加和策略修改各自需要明确授权。先按[安全规则](security.md)脱敏。分享仅使用单独重建的脱敏副本。

## 位置决策

读取 SKILL.md 的真实父目录作为 S，脚本和模板路径只相对 S 定位。P 为用户当前任务的项目根目录，由工作区或明确选择获得。不要把执行脚本时的工作目录、系统安装路径、用户主目录或临时目录当成项目。Python 3.10+，用 -B 禁止写安装缓存，命令中路径均用引号包围。

输出根 R 依次选用户本次指定的专用目录、P/.xhs-selection.json 中 output_root（相对路径以 P 为基准）、P/xhs-selection-reports。只有明确要求记住才写项目设置。配置仅可指向项目内专用子目录。外部目录每次确认后显式传 --output-root，不把主目录、项目根或安装目录及其上级当作输出根。多个项目不确定、位置无写权或落在安装目录内，先询问“这次结果希望放在哪个项目？可以指定一个独立目录。”不擅自换位置。明确指定外部目录仍需当前环境有权限。

```bash
python3 -B "$S/scripts/project.py" --project "$P" new "拍摄工具" --account "创作号" --category "数码" --workflow "类目研究"
python3 -B "$S/scripts/project.py" --project "$P" index
```

显式指定 R 时保留 --project "$P" 并追加 --output-root "$R"。new 输出绝对任务目录 T。未知账号或类目省略相应参数。任务按本地 YYYYMMDD-HHMMSS-主题 命名，冲突加序号。交付前对同一 R 执行 index，扫描旧 report.md 与新清单，刷新 index.json、index.html、各新任务清单。索引为自动生成，不能选用已有无关 index.html 的目录。按日期、账号、类目、流程搜索。旧报告按原目录链接，禁止覆盖原件。

## 按需创建

- T/manifest.json 保存任务、图片出处和相对文件列表。T/data/research.json 保存实际查询、冲突及排除。evidence.json 是证据数组。candidates.json、ranked.json 和 review.json 分别保存原始评估、复算结果、测品输入。复盘结果另存 review-result.json。刷新时新建任务，在清单 parent_task 中引用原任务名和更新原因。
- T/report.md、T/report.html 同目录。T/images/products/、screenshots/、content/ 放商品图、截图副本和创作素材。T/exports/ 只放明确需要的导出。打包分享前另建脱敏副本，排除账号档案、私密截图和无关原始数据。相对图片连同目录迁移。
- R/accounts/账号别名/ 下放 profile.json（已确认定位、场景、限制、更新时间）、strategy.json（确认后的版本）、history.jsonl（每行一条真实快照）。别名用唯一中文、字母数字或短横线，不用登录凭据。仅在获准读取的同项目同账号内对比。账号不确定先问，暂存任务不并入账号，演示数据永不入库。
- 用户明确要求只对话或不留档时，不写历史或业务文件，按运行环境规则使用临时计算或直接对话。保留用户原始文件不移动、不改写。代码、文本、JSON 用 UTF-8。

## 图片

仅使用用户提供或本轮可合法保存的真实素材。用环境可用的公开网页工具获取到本任务的临时目录，核对图片确实可解码、对应型号和景别，记录脱敏后的公开链接或材料编号、抓取时间和用途。不得保存登录信息、授权参数或从不可访问页面猜图。截图核对观察时间，另做脱敏副本。

```bash
python3 -B "$S/scripts/project.py" image "$T" "$FILE" --kind products --source "$SOURCE" --purpose "型号外观，不支持销量"
```

命令检查 JPEG、PNG、WebP 文件标记，按 SHA-256 内容去重并打印相对路径。截图用 screenshots，创作素材用 content。其他格式先在临时目录转换副本并核验。正文标出处与用途。图片失败记录 failed 和原因，不生成空图、不挂远程图片。临时文件仅清理本次创建的副本。最后验证用文件夹移动到新位置后能打开。

每个需要留档的新任务在 T/data/deliverables.json 建立完整交付项列表。任务附件和 Markdown 原稿继续放在任务目录，HTML 与其 Markdown 原稿同目录。manifest.entrypoint 可指定拍摄方案等非默认路径作为目录入口。
