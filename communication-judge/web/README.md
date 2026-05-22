# Web 演示平台

通信题评测演示平台的前后端骨架，给团队两人协作开发用。

> **强烈推荐在 WSL2 / Linux 下跑**。Windows 原生 Python 也能启动页面，
> 但「提交评测」步骤会因为缺少 `bash` / `g++` 失败。

---

## 30 秒启动

```bash
# 1. 进入仓库
cd communication-judge

# 2.（仅 Windows 编辑后第一次）修 CRLF
find . -type f \( -name '*.sh' -o -name 'Makefile' -o -name '*.cpp' -o \
     -name '*.hpp' -o -name '*.py' -o -name '*.java' \) -exec sed -i 's/\r$//' {} +
chmod +x scripts/*.sh tests/*.sh docker/*.sh

# 3. 编译评测内核（一次性）
make -C manager

# 4. 装 Python 依赖
cd web
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 5. 录入示例题，启动
python seed.py
python app.py
# 浏览器打开 http://127.0.0.1:5000/
```

### 管理员登录

- 导航栏点击 **管理员登录**
- 默认账号：`admin` / `admin`（部署前请用环境变量修改）

```bash
export ADMIN_USERNAME=your_name
export ADMIN_PASSWORD=your_strong_password
python app.py
```

仅管理员可 **录入 / 编辑 / 删除题目**；浏览题目、提交代码、重测无需登录。

---

## 文件结构与分工

```
web/
├── app.py                      ★ 共建：Flask 入口
├── models.py                   ★ 共建：SQLite 表定义
├── judger.py                   B 负责：调评测脚本
├── routes_problems.py          A 负责：题目管理路由
├── routes_submissions.py       B 负责：提交评测路由
├── seed.py                     工具：导入示例题
├── templates/
│   ├── base.html               ★ 共建
│   ├── error.html              ★ 共建
│   ├── problem_list.html       A
│   ├── problem_detail.html     A
│   ├── problem_new.html        A
│   ├── submit.html             B
│   ├── submission.html         B
│   └── submissions.html        B
├── static/style.css            ★ 共建
└── requirements.txt
```

★ 标记的文件改动需要两人都 review。

---

## 协作铁律

1. **数据库 schema 改动** → 两人都 approve（在 `models.py`）
2. **`base.html` 改导航或样式** → 两人都 approve
3. **各自负责的路由文件中**，只读对方的表，不要写
4. **接口契约**：`judger.judge()` 的入参出参格式，B 改要通知 A

---

## 一周冲刺清单

### 共同（前 2 天）
- [ ] 跑通本 README 的「30 秒启动」
- [ ] 学完 [Flask 官方 Tutorial](https://flask.palletsprojects.com/tutorial/) 前 4 节
- [ ] 一起 review 当前所有 .py 文件，看不懂的地方写在 `docs/QA.md`

### A 单飞（剩余 5 天）
- [ ] 用「录入新题」表单录两道题（你自己设计）
- [ ] 优化题面渲染（接入 markdown 库，让 # 标题、列表能显示）
- [ ] 加题目搜索框（按标题模糊匹配）
- [ ] 加题目删除按钮（先二次确认弹窗）

### B 单飞（剩余 5 天）
- [ ] 用 6 种语言组合各提交一次，确认全部正常
- [ ] 故意提交一份错误代码，验证页面显示 WA/RE
- [ ] 加「我的提交」筛选（记住浏览器的昵称，cookie 即可）
- [ ] 加代码语法高亮（用 Pygments 或 highlight.js）

### 周末合体
- [ ] 一起做端到端演示并录屏
- [ ] 写「演示讲解 PPT」

---

## 常见问题

**Q: 提交评测后页面卡几秒？**
A: 当前是同步评测，编译 + 跑评测确实要 2~5 秒。后期可以改异步（B 的扩展任务）。

**Q: 我在 Windows 跑，提交时显示 ENV 错误？**
A: 评测内核需要 `bash` 和 `g++`，Windows 原生不行。请用 WSL2。

**Q: 为什么提交页只上传一份源码？**
A: 当前平台要求一份源码同时实现 Alice 和 Bob 两端逻辑。标准输入输出题会把同一份源码分别编译为 `alice` 和 `bob`，程序可根据运行文件名判断当前角色。

**Q: 怎么清空数据库重来？**
A: 删除 `instance/judge.db` 和 `uploads/` 整个目录，重启 `python app.py` 会自动重建表。
