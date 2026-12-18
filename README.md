# R0 Skills

给 Codex 和 Claude Code 使用的 10 个技能。可以单独用一个技能读懂陌生项目，也可以把需求整理、开发、审查和提交检查串成一条工作流。

[浏览官网](https://skill.shine-shy.com/) · [查看使用示例](docs/README.md)

## 快速开始

准备好 Bash、Git 和 Python 3。在终端运行以下命令即可安装。运行前可以先[查看安装脚本](https://f.shine-shy.com/skills_man.sh)。

```bash
curl -fsSL "https://f.shine-shy.com/skills_man.sh" | bash -s --
```

安装完成后，在编程助手中打开一个项目，新建会话，试试这段话。

> 请用代码库分析技能找出订单列表的入口，沿着页面、接口和数据查询追踪一次请求。列出相关文件和函数，标出需要我确认的地方。先不修改业务代码。

也可以直接指定技能。下面以 `r0-` 为例，若安装时生成了其他前缀，请使用技能列表中显示的名称。

| 编程助手 | 示例 |
| --- | --- |
| Codex | `$r0-roadmap 找出订单列表的入口和数据来源。` |
| Claude Code | `/r0-roadmap 找出订单列表的入口和数据来源。` |

<details>
<summary>从 GitHub 安装并保留示例中的 r0- 名称</summary>

也可以直接克隆项目，在项目目录中为两个编程助手创建技能链接。两种安装方式任选一种。

```bash
git clone https://github.com/boogieLing/R0SkillsMan.git
cd R0SkillsMan
bash scripts/sync_skill_links.sh
```

这些链接指向克隆的目录，请保留该目录。如果已有同名技能，先确认要使用哪一份。

</details>

## 按任务选择技能

点击技能名称可查看输入、处理步骤、输出和示例流程。

| 技能 | 适合什么时候用 | 可以得到什么 |
| --- | --- | --- |
| <img src="docs/assets/imagegen/20260913-cats/r0-question.jpg" width="56" alt=""> [`r0-question`](https://skill.shine-shy.com/#r0-question) | 有几种方案，想知道如何取舍 | 关键假设、资料来源与方案比较 |
| <img src="docs/assets/imagegen/20260913-cats/r0-roadmap.jpg" width="56" alt=""> [`r0-roadmap`](https://skill.shine-shy.com/#r0-roadmap) | 接手陌生代码库，想知道从哪里读起 | 入口、调用关系与改动影响范围 |
| <img src="docs/assets/imagegen/20260913-cats/r0-request.jpg" width="56" alt=""> [`r0-request`](https://skill.shine-shy.com/#r0-request) | 需求还很模糊，需要确定完成标准 | 任务清单、依赖关系与验收条件 |
| <img src="docs/assets/imagegen/20260913-cats/r0-restrict.jpg" width="56" alt=""> [`r0-restrict`](https://skill.shine-shy.com/#r0-restrict) | 评审涉及数据库、缓存或消息队列的后端方案 | 风险场景、设计约束与待验证指标 |
| <img src="docs/assets/imagegen/20260913-cats/r0-work.jpg" width="56" alt=""> [`r0-work`](https://skill.shine-shy.com/#r0-work) | 需求已经确认，准备分步实现 | 代码变更、验证结果与未完成事项 |
| <img src="docs/assets/imagegen/20260913-cats/r0-review.jpg" width="56" alt=""> [`r0-review`](https://skill.shine-shy.com/#r0-review) | 想知道此次改动可能影响哪些已有功能 | 按严重程度排列的问题、代码位置与测试缺口 |
| <img src="docs/assets/imagegen/20260913-cats/r0-submit.jpg" width="56" alt=""> [`r0-submit`](https://skill.shine-shy.com/#r0-submit) | 提交前需要排除无关文件、核对目标分支 | 变更清单与提交范围检查结果 |
| <img src="docs/assets/imagegen/20260913-cats/r0-tech-graph.jpg" width="56" alt=""> [`r0-tech-graph`](https://skill.shine-shy.com/#r0-tech-graph) | 需要画出系统架构或数据流向 | 可在浏览器中独立打开的 HTML 架构图 |
| <img src="docs/assets/imagegen/20260913-cats/r0-writer.jpg" width="56" alt=""> [`r0-writer`](https://skill.shine-shy.com/#r0-writer) | 手头有资料、访谈或初稿，准备写技术文章 | 资料笔记、写作大纲与文章草稿 |
| <img src="docs/assets/imagegen/20260913-cats/r0-skill-man.jpg" width="56" alt=""> [`r0-skill-man`](https://skill.shine-shy.com/#r0-skill-man) | 已安装的技能找不到，或同一个技能出现多份 | 失效链接、重复项与处理建议 |

## 组合使用

以订单列表增加状态筛选为例，可以分三次交给编程助手。每一步都可以先查看结果，再决定是否继续。

1. **整理需求** · `r0-request` 明确可选状态、分页行为和无匹配订单时的展示方式。
2. **实现功能** · `r0-work` 按确认的范围修改列表，沿用现有接口，验证搜索和筛选能否组合使用。
3. **检查回归** · `r0-review` 检查翻页、清除筛选和请求失败时的行为，列出还缺哪些测试。

[查看可以直接复制的任务示例](docs/README.md)

## 常见问题

**安装后找不到技能怎么办？**

先新建会话，查看技能列表和实际前缀。如果是从 GitHub 克隆安装的，确认原目录仍在，再从该目录运行 `bash scripts/check_skill_links.sh` 检查链接。

**如何更新或卸载？**

平时运行 `skills_man install` 即可更新。如果旧版提示无法快进更新或历史不相关，重新运行本文开头的安装命令一次即可迁移。手动克隆的用户可在项目根目录运行以下命令。

```bash
curl -fsSL "https://f.shine-shy.com/skills_man.sh" | bash -s -- --install-dir "$PWD"
```

自动迁移仅适用于没有本地改动的官方旧版 `main`。如果有自己的提交、改动或自定义技能名称，请保留原目录，用 `--install-dir` 指定新目录安装。需要保留技能名称时加上 `--name` 和原前缀。

卸载前先运行 `skills_man uninstall --dry-run` 查看将移除的内容。**卸载会删除安装目录**，请先保存自己的修改，确认范围后再运行 `skills_man uninstall`。

**能否只做分析或检查？**

可以。说明要查看的范围和允许执行的动作，例如“只列出问题和测试建议，先不要改文件或提交”。实际可用的工具和权限由编程助手及项目环境决定。
