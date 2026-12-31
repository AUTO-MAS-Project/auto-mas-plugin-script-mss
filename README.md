<!-- auto-mas:i18n
{"display_name_i18n":{"de_DE":"MSS-Adapter","sv_SE":"MSS-adapter","zh_TW":"MSS 專項","zh_CN":"MSS 专项","en":"MSS Adapter","ja":"MSS アダプター"},"description_i18n":{"de_DE":"Tägliche Aufgaben in Stella Sora mit MaaStellaSora ausführen.","sv_SE":"Kör dagliga uppgifter i Stella Sora med MaaStellaSora.","zh_TW":"用 MaaStellaSora 跑《星塔旅人》日常。","zh_CN":"用 MaaStellaSora 跑《星塔旅人》日常。","en":"Run Stella Sora dailies with MaaStellaSora.","ja":"MaaStellaSora で『ステラソラ』のデイリーを実行します。"},"tags_i18n":{"de_DE":["Stella Sora", "Skriptadapter"],"sv_SE":["Stella Sora", "Skriptadapter"],"zh_TW":["星塔旅人","腳本轉接"],"zh_CN":["星塔旅人","脚本适配"],"en":["Stella Sora","Script adapter"],"ja":["ステラソラ","スクリプト"]}}
-->

<h1 align="center">AUTO-MAS · MSS 专项</h1>

<p align="center">使用 MaaStellaSora 托管《星塔旅人》。</p>

<p align="center">
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/AUTO-MAS-Project/auto-mas-plugin-script-mss?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/forks"><img alt="Forks" src="https://img.shields.io/github/forks/AUTO-MAS-Project/auto-mas-plugin-script-mss?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/commits/main"><img alt="最近提交" src="https://img.shields.io/github/last-commit/AUTO-MAS-Project/auto-mas-plugin-script-mss?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/graphs/contributors"><img alt="贡献人数" src="https://img.shields.io/github/contributors/AUTO-MAS-Project/auto-mas-plugin-script-mss?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/AUTO-MAS-Project/auto-mas-plugin-script-mss/ci.yml?style=flat-square"></a>
  <a href="https://pypi.org/project/auto-mas-mss-adapter/"><img alt="PyPI" src="https://img.shields.io/pypi/v/auto-mas-mss-adapter?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/blob/main/LICENSE"><img alt="许可证" src="https://img.shields.io/github/license/AUTO-MAS-Project/auto-mas-plugin-script-mss?style=flat-square"></a>
</p>

<!-- maintainers:start -->
**主要负责人**　[@beichen24a1](https://github.com/beichen24a1)
<!-- maintainers:end -->

## 功能介绍

在一个托管中管理多个《星塔旅人》账号，为每个账号配置任务队列和计划。插件复用 MFW 的项目与运行环境管理，执行结果按账号记录。

## 首次使用

1. 在插件中心启用 MSS 专项，确认 MFW 项目更新服务已启用。
2. 在托管列表新建 MSS 托管，选择 MaaStellaSora 项目和对应设备。
3. 添加账号，编辑任务队列，手动运行并检查结果后再安排计划。

## 问题反馈

遇到问题或有功能建议，请前往 [AUTO-MAS 主仓 Issues](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 反馈。

## 参与贡献

先阅读[插件开发与调试](https://doc.auto-mas.top/developer/plugins/fundamentals/develop.html)。插件源码位于 [src](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/tree/main/src)，SDK 和第三方依赖见 [pyproject.toml](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/blob/main/pyproject.toml)。历次更新见[更新日志](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/blob/main/CHANGELOG.md)。

<details>
<summary>开发、测试与发布说明</summary>

MSS（MaaStellaSora / 星塔旅人）专项负责托管、账号和计划表。

离线工具可以只导入 `mss_adapter.rules` 和 `mss_adapter.arrange`。读取插件声明时才加载宿主 SDK。

### 依赖与安装

- 使用已移除内置 MSS 的宿主，SDK 和共享包版本见 [pyproject.toml](pyproject.toml)。
- `auto-mas-maafw-interface` 提供项目解析、原生库识别与专项共用代码。`auto-mas-maafw-project-update` 统一管理项目视图、更新、环境和执行进程。依赖版本见 [pyproject.toml](pyproject.toml)。
- 提供服务：属主服务 `maafw.owner.mss_adapter.v1.<操作>` 由专项共用库的 `ConfigOwner` 和 `OwnerServiceMixin` 实现，
  宿主按插件生命周期登记和撤销属主服务。专项在启用失败、停用或退出时断开信号订阅。
- 脚本类型键 `MSS`；只支持自动代理（`AUTO_PROXY`）；计划表类型 `MSSPlanConfig`；活动标识 `stellasora`。

本地联调：把本仓库目录联接到联调宿主树的 `plugins\mss_adapter`，宿主启动时发现并加载（做法见开工文档 §6）。

### 模块

| 模块 | 内容 | 来源（宿主迁移分支 `46785ce81`） |
| --- | --- | --- |
| `plugin.py` | 插件声明、属主登记、配置集合信号接线、停用预检 | 取代 `app/task/MSS/registration.py` |
| `hooks.py` | 按配置判定桌面分身能力 | 宿主原有配置判定 |
| `expander.py` | 注册托管执行入口 | 宿主按账号派发 |
| `owner.py` | 属主（新形 `ConfigOwner`，模块级 `OWNER`）、项目拒收原因 | `registration.py` 的属主部分 |
| `services.py` | 服务槽 `SLOT`、`requires`、经槽现取服务的客户端 | 新写（MFW 服务化） |
| `config.py` | `MSSConfig`、`MSSUserConfig`、`MSSPlanConfig` | `app/models/config/script.py`、`plan.py` 切片，换 SDK 基类 |
| `manager.py` | 脚本级管理器 | `app/task/MSS/manager.py` |
| `account_run.py` | 账号级流程 | `app/task/MSS/account_run.py` |
| `config_view.py` | 流程读写配置的唯一入口 | `app/task/MSS/config_view.py` |
| `arrange.py`、`rules.py` | 排队列、规则常量与项目判据 | 同名 |

### 托管配置与宿主声明

宿主派发账号并管理配置锁和设备订阅。专项通过本轮的设备句柄控制游戏，按账号记录历史。Windows 支持启动绑定设备或仅连接已有窗口，启动参数由游戏适配插件管理。OBS 失败回放默认关闭，只在主桌面按需请求。

| 入口 | 行为 |
| --- | --- |
| `MSSUserConfig.update()` | 保存任务快照前同步全局选项并加密密码字段。 |
| 账号新增、旧托管加载、项目就绪 | 按项目默认任务补齐空队列，保留用户手动编辑的队列。 |
| 外壳队列导入 | 读取保存后的账号快照，隐藏密码和旧密文，标记需要保留的全局输入。 |
| 托管集合 `add` | 复制托管时关闭目标的开发者模式，提交后从来源载荷建立目标视图并登记属主。 |
| 托管集合 `remove` | 提交后清理本托管的视图并核对运行池。 |
| 游戏字段定义与校验 | 所选控制器是 Adb 时只能绑模拟器，其余只能绑客户端；判断不了时不收窄 |
| `decl.execution_session_check` | 宿主可在线程中读取项目视图，仅允许选用 Win32 控制器的托管进入非主执行会话。 |
| `teardown_blockers` | 还有 MSS 托管在跑时拒绝停用、重载、卸载 |

### 跨插件调用

`services.SLOT` 在启用时绑定解析器，调用时查找当前基础服务，停用时解绑。项目视图、更新与运行环境由基础服务维护，配置写回由专项属主负责。恢复账号配置时持有项目预约直到写入结束。

### 删除托管时的限制
- 删除托管时，视图记着本属主、却是别的托管 id（视图目录名只取 uuid 前 12 位、撞上时共用）的情形不再单独认出来保留：项目服务的
  `script_removed` 只按属主判断，也不回记着的托管 id。

**宿主通知接口**：

- 通知任务基类和统计通知格式经 `auto_mas_core.host.core_notify_lifecycle`、`core_notify_formats_maafw` 取得，复用宿主原实现。

### 测试

在已安装依赖并能导入配套宿主的环境运行 `python -m pytest -q tests`。回归覆盖离线规则导入、面板挂载、托管信号、队列导入、配置恢复和取消收尾。

### 发布

用户可见的改动请在 [changelog.d](changelog.d/README.md) 新增一条碎片，不直接改根更新日志。发版 PR 提升版本后运行 `python scripts/changelog.py collect`；合并后仍由维护者按原办法推送版本标签发布。

由 AUTO-MAS-Project 的 `publish.yml` 使用 `pypi` 环境与同组织的 PyPI Trusted Publisher 完成；只有匹配包版本的发布标签会上传分发包。

</details>

## 关于

### 特别鸣谢

- 感谢 MaaStellaSora 开发者维护《星塔旅人》的日常任务和项目资源。
- 感谢 [AUTO-MAS-MaaFW](https://github.com/AUTO-MAS-Project/AUTO-MAS-MaaFW) 开发者提供共享的项目管理和运行服务。
- 感谢 [AUTO-MAS-MaaFW](https://github.com/AUTO-MAS-Project/AUTO-MAS-MaaFW) 开发者维护项目解析库。

### 贡献者

感谢以下贡献者对本项目做出的贡献

<a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-mss/graphs/contributors">

  <img src="https://contrib.rocks/image?repo=AUTO-MAS-Project/auto-mas-plugin-script-mss" />

</a>

### Star History

[![仓库 Star 趋势](https://api.star-history.com/chart?repos=AUTO-MAS-Project/auto-mas-plugin-script-mss&type=date)](https://www.star-history.com/?repos=AUTO-MAS-Project/auto-mas-plugin-script-mss&type=date)

### 官方社区

欢迎加入 AUTO-MAS 项目组官方社群！

- QQ 交流群：[957750551](https://qm.qq.com/q/bd9fISNoME)
- QQ 开发者交流群：[1094208135](https://qm.qq.com/q/MJYbfjwScM)
- Telegram：[@AUTO_MAS_top](https://t.me/AUTO_MAS_top)
