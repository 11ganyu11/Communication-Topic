# Communication Topic

这是一个面向算法竞赛通信题的评测系统 MVP，核心代码位于 `communication-judge/`。

## 主要功能

- 支持 Alice / Bob / Manager 三进程通信评测。
- 支持传统 stdin/stdout 通信题提交。
- 支持 C++ 函数式提交：选手只实现 `Alice` / `Bob` 函数，不需要写 `main`。
- 支持函数式题目提供头文件，例如 `communication.h`。
- 提供 Flask Web 演示平台，可录入题目、提交代码、查看评测结果和重测。

## 快速开始

推荐在 WSL2 或 Linux 环境运行：

```bash
cd communication-judge
make -C manager
./tests/smoke_test.sh
```

启动 Web 演示平台：

```bash
cd communication-judge/web
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python seed.py
python app.py
```

浏览器打开 `http://127.0.0.1:5000/`。

## 更多说明

完整的项目结构、出题流程、Docker 用法和已知限制见 `communication-judge/README.md`。
