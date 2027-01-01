# 更新源发布工具

`tools/release/sync_update_source.py` 负责在 GitHub Release 发布后：

1. 读取仓库根目录的 `latest.json` / `beta.json`；
2. 校验 manifest 与同一 tag 的 `OlivOS/core/info/infoAPI.py`；
3. 从该 tag 的 GitHub Release 下载 manifest 中列出的构建产物；
4. 校验 zip 内容；
5. 上传到 COS 的 `latest/` 或 `beta/` 前缀；
6. 输出 manifest 与结果，供开发者手动上传到远端更新源。

本工具不修改 OlivOS 的更新检查逻辑，也不负责把 JSON 部署到远端服务器。

## Manifest

仓库根目录：

- `latest.json`：正式渠道；
- `beta.json`：预发布渠道。

顶层字段：

| 字段 | 说明 |
| --- | --- |
| `schema` | 固定为 `2` |
| `channel` | `latest` 或 `beta` |
| `tag` | 必须严格等于 GitHub Release 的 tag |
| `version` | 必须等于 `OlivOS/core/info/infoAPI.py` 的 `OlivOS_Version`，不带 `-beta.1` 后缀 |
| `svn` | 必须等于同一文件的 `OlivOS_SVN` |
| `platforms` | 平台/变体条目（非空对象，键可随支持平台变化） |

规则：

- `tag` 必须等于 `release.tag_name`；
- `tag` 必须以 `version` 开头；
- `latest` 只能用于非 prerelease release；
- `beta` 只能用于 prerelease release；
- 任一版本/SVN/tag/渠道不一致时，脚本跳过上传，不写 COS。

每个平台条目：

```json
"windows-x64-gui": {
    "asset": "OlivOS-Win.zip",
    "url": "https://gh-proxy.com/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
    "mirrors": [
        "https://gh-proxy.org/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://ghproxy.net/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://githubproxy.cc/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://fastgit.cc/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://ghfast.top/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://hub.ddayh.com/https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip",
        "https://olivos-update-1253866028.cos.ap-shanghai.myqcloud.com/latest/OlivOS-Win.zip",
        "https://github.com/OlivOS-Team/OlivOS/releases/download/1.0.8/OlivOS-Win.zip"
    ]
}
```

- `asset`：GitHub Release 中的构建产物文件名；
- `url`：主下载地址，使用 `gh-proxy.com` 代理的 GitHub Release 地址；
- `mirrors`：该平台自己的绝对备用地址数组，顺序即回退顺序，依次为其它 GitHub 代理站（含 ghfast.top、hub.ddayh.com）、COS 地址、GitHub 原 Release 地址；
- 每个 `mirrors` 元素必须是绝对 https URL，basename 等于 `asset`，客户端限制最多 8 条；
- 版本更新时同时更新代理地址、COS 地址和 GitHub 原地址里的版本号，不使用全局模板或 base。

当前平台/变体键（可随版本调整）：

| 键 | 资产 |
| --- | --- |
| `windows-x64-gui` | `OlivOS-Win.zip` |
| `windows-x64-cli` | `OlivOS-Win-CLI.zip` |
| `windows-arm64-gui` | `OlivOS-Win-arm64.zip` |
| `windows-arm64-cli` | `OlivOS-Win-CLI-arm64.zip` |
| `linux-x64-cli` | `OlivOS-Linux.zip` |
| `linux-arm64-cli` | `OlivOS-Linux-arm64.zip` |
| `macos-x64-cli` | `OlivOS-MacOS.zip` |
| `macos-arm64-cli` | `OlivOS-MacOS-arm64.zip` |

Linux/macOS 只有 `-cli` 变体；32 位 Windows 暂不纳入。

## CI

> 当前 CI 上传默认停用：仓库变量 `SYNC_UPDATE_SOURCE_ENABLED` 未设为 `true` 时，
> `Sync update source` 步骤会显示 skipped，并输出 `result=skipped`；COS 上传计划由
> 自有 Linux 服务器上的每日定时任务接管。需要临时恢复 CI 上传时，把该变量设为 `true`。

`.github/workflows/sync-update-source.yml`：

- `release: published` 触发，按 `release.prerelease` 自动选择 `beta` 或 `latest`；
- `workflow_dispatch` 可手动指定 tag/channel，`dry_run` 默认 `true`；
- job timeout 为 360 分钟：这是 GitHub-hosted runner 的单 job 硬上限，更长需要 self-hosted runner；
- checkout release tag，安装 `requests` 和 `cos-python-sdk-v5`；
- 调用：

```bash
python tools/release/sync_update_source.py \
  --channel latest \
  --tag 1.0.8
```

- `--dry-run` 只下载和校验，不写 COS；
- 版本/渠道不匹配：输出 `result=skipped`，CI 成功，写 Step Summary；
- manifest 结构错误、资产缺失、zip 非法、上传失败：CI 失败；
- 上传后的 manifest 作为 `update-manifest-<tag>` artifact 保留。

CI 不部署远端 JSON，需要开发者手动上传。

## 服务器定时同步

服务器可以只跟踪 GitHub main 的 manifest，不依赖 tag checkout，也不校验代码版本：

```bash
python tools/release/sync_update_source.py \
  --channel beta \
  --follow-manifest \
  --state /var/lib/olivos-sync/beta.state.json
```

- 默认通过 GitHub API 读取 main 的 `<channel>.json`（`contents` + `ref=main`），不依赖 tag checkout；
- 使用 manifest 中的 `tag` 下载该 release 的资产，不检查 `OlivOS_Version`、`OlivOS_SVN`、
  `tag.startswith(version)` 或 release 的 prerelease 状态；
- 仍然校验 manifest 结构、channel、release 存在且不是 draft、资产齐全和 zip 内容；
- `--manifest-url` 指定其他 manifest URL；`--manifest` 可指定本地文件；优先级为 URL > 本地 > 默认 main；
- `--state` 记录成功同步的 tag，相同 tag 跳过上传；`--force` 强制重跑；`--dry-run` 不写 state；
- `--tag` 在 follow 模式下被忽略，实际使用 manifest 中的 tag。

每日 cron 示例：

```cron
0 2 * * * olivos-sync /srv/olivos-sync/run.sh latest
10 2 * * * olivos-sync /srv/olivos-sync/run.sh beta
```

`run.sh` 负责加载 COS/GitHub 凭据、切换目录和加 `flock`，然后调用上面的命令。

## COS

- Bucket：`olivos-update-1253866028`
- Region：`ap-shanghai`
- 正式前缀：`latest/`
- 预发布前缀：`beta/`
- GitHub Actions secrets：`COS_SECRET_ID`、`COS_SECRET_KEY`
- 如果 COS 前面有自定义 CDN，可设置 `OLIVOS_PUBLISH_PUBLIC_BASE`；同步流程不再校验 manifest
  地址中是否包含 COS；
- 如果需要自定义/加速上传域名，设置 `OLIVOS_COS_DOMAIN`，脚本会传给 `CosConfig(Domain=...)`；
- 建议最小权限子账号只允许 `latest/`、`beta/` 写入；分片上传还需要
  `CreateMultipartUpload`、`UploadPart`、`CompleteMultipartUpload`、`AbortMultipartUpload`、
  `ListMultipartUploads` 权限；探测对象清理需要 `DeleteObject`；
- 上传前先上传一个 2MB 分片探测对象 `<channel>/.probe`（固定文件名，覆盖上一次探测，内容可不同），
  成功后删除；探测失败会直接失败，不会继续下载/上传资产；
- 上传使用分片并发（5MB/10 线程），`CosConfig` 超时 60 秒；上传前和每 25% 输出进度日志；
- 上传等待预算按 `2MB 探测速率 + 资产总大小` 计算，范围 30 分钟到 5.5 小时；上传过程中按实际
  进度延长，失败按退避重试最多 20 次；job timeout 6 小时是最终硬上限；
- 上传对象设置 `Content-Type: application/zip` 和 `Cache-Control: no-cache`；
- 如果 CDN 有独立缓存，上传后刷新对应前缀。

如果探测或上传仍然失败，优先改用服务器定时同步（`--follow-manifest`）、中国区 self-hosted
runner，或给 COS 配置全球加速域名；单纯调大 job timeout 不能解决跨区带宽或连接问题。

旧同步脚本中的 COS 密钥如果曾经泄露，必须先轮换再配置 GitHub secrets。

## 发布流程

### 正式版本

1. 更新 `latest.json`：`tag`、`version`、`svn`、各平台的 `url` 与 `mirrors`；
2. 确认各平台 `asset`/`url`/`mirrors`；
3. 提交并合并；
4. 打正式 tag（非 prerelease）；
5. publish draft release；
6. `Sync Update Source` 默认显示 skipped（CI 上传已停用）；
7. 等待服务器每日定时任务完成，确认其日志 `result=success`、COS `latest/` 对应对象更新；
8. 上传 `latest.json` 到 `https://api.oliva.icu/olivosver/latest/` 的目录 index（无 `.json` 后缀）；
9. 检查远端 URL 返回 JSON，`channel`/`tag`/`version`/`svn` 正确。

### 预发布版本

1. 更新 `beta.json`：`version` 为基础版本，`tag` 为完整预发布 tag，`svn` 与仓库一致，`url` 与 `mirrors` 同步更新；
2. 确认 `tag.startswith(version)`；
3. 打 prerelease tag 并 publish；
4. CI 默认显示 skipped；由服务器定时任务写 COS `beta/`；
5. 上传 `beta.json` 到 `https://api.oliva.icu/olivosver/beta/` 的目录 index；
6. 确认 `latest/` 未被修改。

### 版本号未改

没有 pre-tag CI 门禁。发布前必须人工核对：

- `version == infoAPI.OlivOS_Version`
- `svn == infoAPI.OlivOS_SVN`
- `tag.startswith(version)`
- `channel` 与 release 的 prerelease 状态一致

如果 tag 已发布才发现不一致，CI 会跳过上传；tag 内的 manifest 不能修改，需要新的 patch tag。

## 本地验证

```bash
python -m pytest tests/test_update_source_manifest.py
python tools/lint/flake8_check.py
python tools/release/sync_update_source.py --channel latest --tag 1.0.8 --dry-run
```

`--dry-run` 需要能访问 GitHub API 和 Release 资产；不会写 COS。

## PyPI 发布

PyPI 发布拆在两个 workflow 中：

- `.github/workflows/build.yml`：push 版本 tag（`*.*.*` 正式版本与 `*.*.*-*.*` 预发布版本）时，
  在 `lint` → 全量 6 平台测试 → 三大平台发布构建门控 `all-build-publish-success` 之后，执行
  `build-pypi` → `publish-pypi`（与 `release-draft` 并列）。`build-pypi` 无 OIDC 权限；`publish-pypi`
  使用 `environment: pypi` 与 `id-token: write`，由固定到不可变提交 `7245906fb61fa33a13554f9d5fb856fe61758086`
  （`pypa/gh-action-pypi-publish` `release/v1` / v1.14.3）的 action 发布到 PyPI，并启用 `skip-existing: true`
  以支持部分上传失败后重跑补齐。
- `.github/workflows/testpypi-publish.yml`：仅 `workflow_dispatch` 手动触发，作为 TestPyPI 验证入口
  （保留 `lint` → 全量 6 平台测试门禁），同样拆为 `build`（`target: testpypi`）与 `publish`
  （`environment: pypi` + `id-token: write`，带 `repository-url: https://test.pypi.org/legacy/`）。
  从分支手动触发时使用当前 `[project].version`；从 tag 触发时同样校验 tag。TestPyPI 不启用
  `skip-existing`：同版本已存在时上传失败，避免静默复用旧构建，需先递增版本或删除 TestPyPI 旧版本。
- 两个 workflow 的构建 job 复用 `.github/actions/build-pypi-dist`：接收 `target`（`pypi`/`testpypi`）与
  `tag`，完成 `setup-python`、安装 `build`/`twine`、调用 `resolve_publish_version.py` 校验并覆写版本、
  运行 `tools/build/embed_webui.py` 生成 WebUI 主题与静态资源（`themeData.js` / `themes.css` /
  `themeBehaviors.js` 与 `staticData.py`）、`python -m build`（sdist + wheel）、`twine check` 并上传
  `pypi-dist` artifact。发布 job 保留在各自 workflow 中，以便 Trusted Publisher 的 workflow filename
  分别匹配 `build.yml` / `testpypi-publish.yml`。

构建前由 `tools/release/resolve_publish_version.py` 校验 tag 与 `[project].version`：

- 正式 tag（如 `1.1.0`）必须与 `[project].version` 一致；
- 预发布 tag（如 `1.1.0-beta.1`、`1.1.0-rc.1`）在项目版本仍是同基础正式版时，自动把构建版本
  覆写为 PEP 440 形式（`1.1.0b1`、`1.1.0rc1`），避免占用正式版本号；
- 其余不一致直接失败。

认证使用 PyPI/TestPyPI Trusted Publishing（GitHub OIDC），不需要长期 token。两个索引的
Trusted Publisher 配置字段：

| 索引 | Project | Owner | Repository | Workflow filename | Environment |
| --- | --- | --- | --- | --- | --- |
| PyPI | `olivos` | `OlivOS-Team` | `OlivOS` | `build.yml` | `pypi` |
| TestPyPI | `olivos` | `OlivOS-Team` | `OlivOS` | `testpypi-publish.yml` | `pypi` |

GitHub 仓库需要创建同名 environment `pypi`，并配置 **Required reviewers**（发布前需人工审批）与
**Deployment branches and tags** 限制（只允许 `main` 与受保护的发布 tag），避免未经审核的分支或任意 tag
通过 OIDC 获得发布权限。TestPyPI 验证需先合入默认分支后可手动 dispatch。

本地验证：

```bash
python -m pytest tests/test_pypi_publish.py tests/test_ci_workflows.py
python tools/release/resolve_publish_version.py --pyproject <临时 pyproject.toml> --target testpypi --tag 1.1.0-beta.1 --apply
```
