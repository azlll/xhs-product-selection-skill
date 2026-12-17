# 发布到 RedSkill

在技能工程根目录用 Python 3.10 或更高版本运行，无需安装额外依赖。

```bash
python3 -B redskill/package_redskill.py
```

- 先修改本目录的 [RedSkill上架信息.md](RedSkill上架信息.md)，按版本更新六项表单内容。
- 脚本读取当前源码，生成工程同级的 `redskill-release/xhs-product-selection-skill.zip` 并复制最新上架信息到同一目录。重复打包会替换这两个文件，请在工程内维护文案。
- 第一步只上传 ZIP，第二步从上架信息复制文案。脚本不会上传、发布或修改本地 .skill 安装包。
- 增删运行文件时，同步修改脚本顶部的 FILES 清单。清单外文件不会打包。打包时校验体积、路径、UTF-8、Python 语法、Markdown 链接和压缩内容。发布前还需单独检查权属、隐私与实际运行效果。
