# Workflow

- 用户提供完整脚本时：分析脚本功能，按功能创建命名清晰的脚本文件，并在 `run.sh` 中添加对应命令和帮助说明。
- 用户只提供需求时：先实现完整脚本，再执行上述流程。
- 脚本文件使用 `snake_case.sh`，`run.sh` 命令使用 `kebab-case`。
- 每个功能单独一个目录，目录名使用 `kebab-case`，与 `run.sh` 命令名一致（同一功能的多个命令共用一个目录，例如 `proxy/`；从其他仓库并入的项目保留原仓库名，例如 `claude-sync-settings/` 对应 `claude-sync` 命令）。脚本、同名文档及其依赖文件都放在该目录中；根目录只保留 `run.sh`、`run.md` 等仓库级文件。
- `run.sh` 中的脚本路径写成相对仓库根目录的 `<目录>/<脚本>`，新增功能时同步更新 `README.md` 的目录结构表。
- 完成后检查脚本语法，并确认 `run.sh` 的命令映射可用。
- 本仓库同步推送到 GitHub（`https://github.com/whr819987540/scripts`）与 Gitee（`https://gitee.com/hit_whr/scripts`）；推送前确认 `origin` 已配置两个 `pushurl`，且不要提交任何机密或本机私有路径。

# step-by-step 注释

脚本执行过程中使用了很多环境变量, 不适合想要step-by-step执行的用户. 
你需要为每个脚本加一个同名的markdown文档, 该文档给出了step-by-step执行的命名与简洁的解释.
每次修改脚本后, 你需要同步检查同名的step-by-step文档
