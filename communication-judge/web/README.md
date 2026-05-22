# Web 原型

通信题在线评测系统原型，不包含普通用户系统。页面入口围绕通信题编辑、测试数据管理、多语言提交、评测结果与队列运维展开；管理员登录用于保护题目维护与运维入口。

## 启动

```bash
cd communication-judge
make -C manager

cd web
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python seed.py
python app.py
```

浏览器打开 `http://127.0.0.1:5000/`。

默认管理员账号为 `admin / admin`，可通过 `ADMIN_USERNAME` 和 `ADMIN_PASSWORD` 环境变量修改。未登录访客可以浏览已发布题目并提交代码，只有管理员可以新增、编辑、删除题目，管理测试数据和评测队列。

## 功能范围

- 通信题编辑：题干、交互协议、角色/进程模型、通信格式、消息约束、样例、checker、资源限制。
- 测试数据管理：zip 批量导入、替换、手动新增、预览、删除、测试点分值配置。
- 多语言提交：C/C++、Python、Java；函数式 C++ 通信题可提供头文件。
- 结果展示：状态、分数、每个测试点耗时/内存/失败原因、源码高亮、完整评测日志。
- 异步评测：SQLite 持久化队列、worker 调度、卡住任务恢复、按题批量重测。
- 管理入口：管理员登录后可维护题目、测试点、提交重测和评测队列。
- 出题辅助：录题页可插入 checker 模板，推荐按 `docs/CHECKER_GUIDE.md` 使用 `checkerlib.hpp`。
- 沙盒：isolate 可用时使用 cgroup 沙箱；否则使用 rlimit；Linux 原生 ELF 子进程默认启用 seccomp(auto)。

## 常见问题

**提交后为什么显示 PENDING/JUDGING？**
提交会先进入异步队列，结果页每 2 秒轮询状态，完成后自动刷新。

**为什么没有普通用户登录/注册？**
本项目定位为系统原型，提交用昵称区分，不实现普通用户账号、个人主页、排行榜、公告等社区功能；仅保留管理员登录来保护题目维护功能。

**Windows 原生能评测吗？**
页面能启动，但评测依赖 `bash`、`g++`、`fork/pipe` 等 Linux 能力，建议用 WSL2 或 Linux 容器。
