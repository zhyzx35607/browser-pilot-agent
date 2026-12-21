# 网页附件下载实跑与差异审计记录

验收日期：2026-12-21（UTC）

任务前基线为 `3fb3025`。两个任务提交各自相对该基线的完整二进制补丁为 `fa83de7.patch` 与 `10cd87e.patch`；两者均包含既有冒烟测试 `scripts/smoke-linked-downloads.py` 的完整修改。第一份补丁在 `fa83de7` 提交中，第二份补丁按 `git diff --binary 3fb3025 10cd87e` 生成，避免仅提供相邻提交之间的增量而遗漏首个任务提交。

本记录中的实跑命令由仓库安装出的正式 `browser-pilot` CLI 执行。CLI 访问本机 HTTP 测试页；页面提供一个中文附件、一个名称与生成清单冲突的附件和一个真实 HTTP 404 附件。以下命令、输出与退出码摘自原始冒烟日志及逐命令 JSON 记录；原始结果文件保存在临时证据目录，浏览器 profile 未纳入仓库。

## 预览：不下载

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/venv/bin/browser-pilot download-links http://127.0.0.1:46517/ --profile /tmp/a/browser-pilot-page-attachment-qqz78sof/profile --out /tmp/a/browser-pilot-page-attachment-qqz78sof/preview-output --preview
退出码：0
找到 3 个匹配的文件链接：
  1. Quarterly report (中文) — http://127.0.0.1:46517/attachments/chinese.txt
  2. Manifest-named attachment — http://127.0.0.1:46517/attachments/download-manifest.json
  3. Missing report — http://127.0.0.1:46517/attachments/missing.txt
仅预览；未下载任何文件，也未创建下载目录。
```

通过的自动断言：三个编号、标签、URL 和顺序完全匹配；预览输出目录不存在；预览阶段没有请求任何 `/attachments/` URL。

## 按编号下载：1、2

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/venv/bin/browser-pilot download-links http://127.0.0.1:46517/ --profile /tmp/a/browser-pilot-page-attachment-qqz78sof/profile --out /tmp/a/browser-pilot-page-attachment-qqz78sof/download-output --select 1,2
退出码：0
找到 3 个匹配的文件链接：
  1. Quarterly report (中文) — http://127.0.0.1:46517/attachments/chinese.txt
  2. Manifest-named attachment — http://127.0.0.1:46517/attachments/download-manifest.json
  3. Missing report — http://127.0.0.1:46517/attachments/missing.txt
已选择 2 个文件，开始下载。
已保存 报告_2.txt（28 字节）
已保存 download-manifest.json（54 字节）
下载完成：成功 2 个，失败 0 个。
结果清单：/tmp/a/browser-pilot-page-attachment-qqz78sof/download-output/download-manifest_2.json
```

通过的自动断言：附件 HTTP 请求严格只有编号 1、2；`download-manifest_2.json` 只记录这两个已选 URL，二者状态为 `success`，路径分别为 `报告_2.txt` 与 `download-manifest.json`，错误字段为空。两个文件均通过预期内容逐字节比较。

## 部分失败：1、3

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/venv/bin/browser-pilot download-links http://127.0.0.1:46517/ --profile /tmp/a/browser-pilot-page-attachment-qqz78sof/profile --out /tmp/a/browser-pilot-page-attachment-qqz78sof/download-output --select 1,3
退出码：1
找到 3 个匹配的文件链接：
  1. Quarterly report (中文) — http://127.0.0.1:46517/attachments/chinese.txt
  2. Manifest-named attachment — http://127.0.0.1:46517/attachments/download-manifest.json
  3. Missing report — http://127.0.0.1:46517/attachments/missing.txt
已选择 2 个文件，开始下载。
已保存 报告_3.txt（28 字节）
下载失败：Missing report；原因：HTTP 状态码 404
部分下载失败：成功 1 个，失败 1 个。
结果清单：/tmp/a/browser-pilot-page-attachment-qqz78sof/download-output/download-manifest_3.json
```

通过的自动断言：混合下载请求严格只有编号 1、3；`download-manifest_3.json` 将中文附件记录为成功，将 `missing.txt` 记录为失败且保存路径为空、错误含 `404`；不存在被保存的 `missing.txt`；退出码为 `1` 且终端明确提示“成功 1 个，失败 1 个”。

## 清单与文件断言

两个 JSON 清单实物均已读取并校验其结构、来源页、恰好选中的 URL、保存路径、状态和错误字段。其内容摘要如下：

| 清单 | URL 尾段 | 状态 | 保存路径 | 错误 |
| --- | --- | --- | --- | --- |
| `download-manifest_2.json` | `chinese.txt` | `success` | `报告_2.txt` | 空 |
| `download-manifest_2.json` | `download-manifest.json` | `success` | `download-manifest.json` | 空 |
| `download-manifest_3.json` | `chinese.txt` | `success` | `报告_3.txt` | 空 |
| `download-manifest_3.json` | `missing.txt` | `failure` | 空 | `HTTP 状态码 404` |

以下 SHA-256 和长度取自保存后文件的 `sha256sum` 与实际字节数；脚本也对成功下载内容执行 `read_bytes() == expected_bytes` 断言。

| 文件 | 字节数 | SHA-256 | 内容/结果 |
| --- | ---: | --- | --- |
| `报告.txt` | 41 | `1007162910942b23c872e073adb6cebfc6f45b99f93b0512f0837954bce84860` | 下载前已存在的 `Keep the original destination untouched.\n`；下载后原字节不变 |
| `报告_2.txt` | 28 | `d1151f6991ffecd869a945d68b4affa378cf53ead17d825a555194f5a3da3648` | 下载内容为 `附件内容：季度计划\n`，UTF-8 字节完全一致 |
| `download-manifest.json` | 54 | `9cc765d2210ee4f17a9e8347cc1430dbdc255e3ac0b055c383cd75cfeb971d27` | 服务器提供的附件内容 `This attachment is named like the generated manifest.\n` |
| `报告_3.txt` | 28 | `d1151f6991ffecd869a945d68b4affa378cf53ead17d825a555194f5a3da3648` | 混合成功/失败运行中的中文附件，逐字节一致 |
| `download-manifest_2.json` | 587 | `2a380154b12df9edad4c83635d18c17de4249a55589f35b19d256a6d1119e808` | 编号 1、2 两项成功的完整 JSON 清单 |
| `download-manifest_3.json` | 510 | `e2a7dde55b92036764f965db6136b741e21ac7b92d5a6490894c9c9eb17c8a42` | 编号 1 成功、编号 3 返回 404 的完整 JSON 清单 |

预置的 `报告.txt` 未被覆盖，中文附件分别保存成 `报告_2.txt`、`报告_3.txt`；下载的 `download-manifest.json` 与生成的两个带序号清单共存，没有互相覆盖。混合运行前既有文件的内容快照在运行后逐个比对通过。

实跑脚本结尾为 `网页附件下载实跑通过：精确预览、中文防覆盖、同次成功与 404 失败、两份完整清单。`，整个专项烟测退出码为 `0`。原始 CLI 命令与输出 JSON 为 `/tmp/a/browser-pilot-page-attachment-qqz78sof/01-preview.json`、`02-selected.json`、`03-mixed.json`；原始终端日志为 `/tmp/a/page-attachment-download-smoke.log`。
