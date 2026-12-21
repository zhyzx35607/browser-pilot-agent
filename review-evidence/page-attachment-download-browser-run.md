# 网页附件下载真实浏览器验收记录

验收日期：2026-12-20（UTC）

使用本仓库安装出的正式 `browser-pilot download-links` CLI，通过 Playwright Chromium 访问本机 HTTP 测试页；测试页提供中文文件名、同名结果清单附件和一个真实 HTTP 404 链接。以下为原始三条命令、各自退出码及关键终端输出。浏览器 profile 的 `storage-state.json` 不纳入仓库。

## 原始 CLI 命令

预览（退出码 `0`）：

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/bin/browser-pilot download-links http://127.0.0.1:36387/ --profile /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/profile --out /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/preview-output --preview
退出码：0
找到 3 个匹配的文件链接：
  1. Quarterly report (中文) — http://127.0.0.1:36387/attachments/chinese.txt
  2. Manifest-named attachment — http://127.0.0.1:36387/attachments/download-manifest.json
  3. Missing report — http://127.0.0.1:36387/attachments/missing.txt
仅预览；未下载任何文件，也未创建下载目录。
```

选择前两个附件（退出码 `0`）：

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/bin/browser-pilot download-links http://127.0.0.1:36387/ --profile /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/profile --out /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/download-output --select 1,2
退出码：0
已选择 2 个文件，开始下载。
已保存 报告_2.txt（28 字节）
已保存 download-manifest.json（54 字节）
下载完成：成功 2 个，失败 0 个。
结果清单：/data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/download-output/download-manifest_2.json
```

选择中文附件与 404 附件（退出码 `1`）：

```text
$ /data/factory-tmp/auto-20261220-browser-page-attachment-download/bin/browser-pilot download-links http://127.0.0.1:36387/ --profile /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/profile --out /data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/download-output --select 1,3
退出码：1
已选择 2 个文件，开始下载。
已保存 报告_3.txt（28 字节）
下载失败：Missing report；原因：HTTP 状态码 404
部分下载失败：成功 1 个，失败 1 个。
结果清单：/data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i/download-output/download-manifest_3.json
```

## 验收结果

- 预览输出明确提示不下载且不创建目录；实跑脚本同时断言预览输出目录不存在，并断言预览期间没有任何 `/attachments/` HTTP 请求。脚本只有所有断言通过后才以退出码 `0` 打印“网页附件下载实跑通过”。
- 选择 `1,2` 的 `download-manifest_2.json` 记录两项成功；选择 `1,3` 的 `download-manifest_3.json` 记录中文附件成功及 `missing.txt` 的 404 失败，失败路径为空。
- 同名防覆盖通过：预置的 `报告.txt`（41 字节）保持原内容；中文附件另存为 `报告_2.txt`。下载中名为 `download-manifest.json` 的附件也与生成的 `download-manifest_2.json` 并存，没有互相覆盖。
- CLI 清单中的成功保存路径均通过逐字节内容断言；以下 SHA-256 为实际文件的 `sha256sum` 结果。

| 结果文件 | 字节数 | SHA-256 | 说明 |
| --- | ---: | --- | --- |
| `报告.txt` | 41 | `1007162910942b23c872e073adb6cebfc6f45b99f93b0512f0837954bce84860` | 下载前已存在；两次运行后仍未改写 |
| `报告_2.txt` | 28 | `d1151f6991ffecd869a945d68b4affa378cf53ead17d825a555194f5a3da3648` | 第一次选择的中文附件；与预期 UTF-8 字节完全一致 |
| `download-manifest.json` | 54 | `9cc765d2210ee4f17a9e8347cc1430dbdc255e3ac0b055c383cd75cfeb971d27` | 服务器提供的同名附件；与生成清单分离 |
| `报告_3.txt` | 28 | `d1151f6991ffecd869a945d68b4affa378cf53ead17d825a555194f5a3da3648` | 混合成功/失败运行中的中文附件；与预期 UTF-8 字节完全一致 |

原始 CLI 日志和逐命令 JSON 记录保存在任务临时证据目录 `/data/factory-tmp/auto-20261220-browser-page-attachment-download/evidence/browser-pilot-page-attachment-94jt6o1i`。完整的 `fa83de7` 对父提交 `3fb3025` 补丁另存为同目录下的 `fa83de7.patch`，并在提交前与重新生成的 Git 补丁做字节级比对。
