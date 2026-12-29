# OpenDune 中文指南

**当代码完美实现了一条错误需求，谁能发现问题？**

OpenDune 是给 AI 编程 Agent 和 CI 用的开源验收工具。把产品目标、需求条款和候选版本的运行结果分开比较，出现偏差时给出具体字段和复现路径。任意能执行命令并读 JSON 的 Agent 都可以接入。

[交互演示](https://sad-man-shang.github.io/opendune/zh/) · [English](README.md) · [接入协议](docs/driver.md) · [Java 与 Spring](dune4j/README.md) · [Android](dune-android/README.md) · [形式化验证](formal/README.md)

## 三次运行，看见同一问题的两个根因

Git 和 Python 3.9 以上即可。下载完成后，演示可以离线运行。

```sh
git clone https://github.com/Sad-Man-Shang/opendune.git
cd opendune
python3 examples/demo.py
```

用户第一次导出成功，随后权限被撤销。第二次导出同名文件时，服务拒绝写入，但客户端没收到回复。如果客户端只检查文件是否存在，就可能把上次成功算到这次头上。

1. 需求说“文件存在就提示成功”。实现照做，产品目标却要求本次有权限。工具判定需求偏离目标。
2. 修正需求，保留原代码。现在同一现象被归因为实现错误。
3. 查询改为同时核对操作号、用户和文件。重开 SQLite 后可以查回本次拒绝，五条用户路径全部通过。

五条路径覆盖正常导出、拒绝回执丢失、跨账号查询、查错文件和回查旧操作。即使当前已无导出权限，查询第一次操作的历史回执仍应显示 `COPIED`。

## 能力与边界

| 模块 | 实际检查 |
| --- | --- |
| 命令行 | 查看功能地图、预检输入、按审核过的计划运行、回放证据 |
| JVM 依赖检查 | 用 JDK 17 的 jdeps 找出直接或间接跨层依赖，给出经过的类 |
| dune4j | 操作级回执、策略拒绝、重复请求和身份冲突。Spring Boot 示例接入 Spring Cloud Alibaba Sentinel 本地流控 |
| dune-android | 仅在明确指定的隔离模拟器上安装测试包，核验同 UID 跨进程 Binder 调用、回执丢失和 SQLite 重开 |
| 验证工作流 | [Agent 技能](skills/opendune-verify/SKILL.md)与 [pstack 配合方式](integrations/pstack.md) |
| 形式化 | TLA+ 检查状态空间，Lean 表达局部不变量，负对照复现重复执行和越权读取 |

`PASS` 代表当前路径的观察值都符合已审核目标及需求。`REJECT` 代表已观察到偏差。`HOLD` 代表缺少可靠证据，先查清操作是否发生再处理。命令行不批准自动合并或发布。

产品目标仍需独立评审。校验值应放在受保护的环境里，由独立执行器读取。不要让同一个改动同时替换产品目标、候选、执行器和可信校验值。当前实现没有提供恶意代码沙箱。参见[信任边界](SECURITY.md)和[设计依据](docs/origins.md)。

本项目独立实现公开演讲中可验证的工程原则，与内部 Dune 团队及其他同名项目均无隶属关系。欢迎从一个真实的误报成功案例开始[贡献](CONTRIBUTING.md)。
