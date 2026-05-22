// judge.cpp - 通信题外层调度器（IOI 风格 / 方案 A）
//
// 用法：
//   judge
//       --alice <alice_executable>
//       --bob   <bob_executable>
//       --manager <manager_executable>
//       --input <testcase.in>
//       [--tl-alice 1.0] [--tl-bob 1.0] [--tl-manager 5.0]
//       [--ml-alice 256] [--ml-bob 256] [--ml-manager 512]
//       [--workdir <dir>]
//
// 流程：
//   1. 创建 4 条管道：alice<->manager, bob<->manager
//   2. fork 三个子进程并通过 dup2 注入 fd
//   3. 给每个子进程设 setrlimit（CPU、内存、栈、文件大小）
//   4. 父进程用 wall-clock 定时器兜底 kill 整个进程组
//   5. 父进程捕获 manager 的 stdout，把最后一行作为 verdict 上报
//
// 输出（写到 stdout 的最后一行）：
//   STATUS <score> <message>
// 其中 STATUS ∈ {AC, WA, CE, PE, TLE, MLE, RE}

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#include <fcntl.h>
#include <poll.h>

namespace {

struct Args {
    std::string alice, bob, manager, input;
    double tl_alice   = 1.0;
    double tl_bob     = 1.0;
    double tl_manager = 5.0;
    long ml_alice     = 256;  // MB
    long ml_bob       = 256;
    long ml_manager   = 512;
    std::string workdir = ".";
};

[[noreturn]] void die(const std::string& msg) {
    std::cerr << "[judge] fatal: " << msg << " (errno=" << std::strerror(errno) << ")\n";
    std::cout << "RE 0.000000 judge fatal: " << msg << "\n";
    std::_Exit(2);
}

void parse_args(int argc, char** argv, Args& a) {
    auto need = [&](int i) {
        if (i >= argc) die(std::string("missing value for ") + argv[i - 1]);
    };
    for (int i = 1; i < argc; i++) {
        std::string k = argv[i];
        if      (k == "--alice")      { need(++i); a.alice = argv[i]; }
        else if (k == "--bob")        { need(++i); a.bob = argv[i]; }
        else if (k == "--manager")    { need(++i); a.manager = argv[i]; }
        else if (k == "--input")      { need(++i); a.input = argv[i]; }
        else if (k == "--tl-alice")   { need(++i); a.tl_alice = std::stod(argv[i]); }
        else if (k == "--tl-bob")     { need(++i); a.tl_bob = std::stod(argv[i]); }
        else if (k == "--tl-manager") { need(++i); a.tl_manager = std::stod(argv[i]); }
        else if (k == "--ml-alice")   { need(++i); a.ml_alice = std::stol(argv[i]); }
        else if (k == "--ml-bob")     { need(++i); a.ml_bob = std::stol(argv[i]); }
        else if (k == "--ml-manager") { need(++i); a.ml_manager = std::stol(argv[i]); }
        else if (k == "--workdir")    { need(++i); a.workdir = argv[i]; }
        else die("unknown argument: " + k);
    }
    if (a.alice.empty() || a.bob.empty() || a.manager.empty() || a.input.empty())
        die("missing required argument among --alice / --bob / --manager / --input");
}

void make_pipe(int fds[2]) {
    if (::pipe(fds) < 0) die("pipe() failed");
}

void set_rlimits(double cpu_sec, long mem_mb) {
    struct rlimit r;

    // CPU 时间按题目限制向上取整；协议等待另有少量 wall-clock 余量。
    rlim_t cpu_limit = (rlim_t)cpu_sec;
    if ((double)cpu_limit < cpu_sec) cpu_limit++;
    if (cpu_limit < 1) cpu_limit = 1;
    r.rlim_cur = r.rlim_max = cpu_limit;
    setrlimit(RLIMIT_CPU, &r);

    // 地址空间
    r.rlim_cur = r.rlim_max = (rlim_t)mem_mb * 1024 * 1024;
    setrlimit(RLIMIT_AS, &r);

    // 栈（128 MB，避免递归深度问题）
    r.rlim_cur = r.rlim_max = (rlim_t)128 * 1024 * 1024;
    setrlimit(RLIMIT_STACK, &r);

    // 禁止写大文件（MVP 简化：允许 64 MB 临时文件）
    r.rlim_cur = r.rlim_max = (rlim_t)64 * 1024 * 1024;
    setrlimit(RLIMIT_FSIZE, &r);

    // 进程/线程数（Java 等运行时需较多 pthread；仍限制防 fork 炸弹）
    r.rlim_cur = r.rlim_max = 512;
    setrlimit(RLIMIT_NPROC, &r);
}

// 关闭除给定列表外的所有 fd（保留 0/1/2 + 给定）
void close_other_fds(const std::initializer_list<int>& keep) {
    int max_fd = (int)sysconf(_SC_OPEN_MAX);
    if (max_fd < 0) max_fd = 1024;
    for (int fd = 3; fd < max_fd; fd++) {
        bool stay = false;
        for (int k : keep) if (k == fd) { stay = true; break; }
        if (!stay) ::close(fd);
    }
}

// 子进程通用 helper：dup2 后关闭原 fd
void dup2_or_die(int old_fd, int new_fd) {
    if (old_fd == new_fd) return;
    if (::dup2(old_fd, new_fd) < 0) {
        std::fprintf(stderr, "[judge-child] dup2(%d, %d) failed: %s\n",
                     old_fd, new_fd, std::strerror(errno));
        std::_Exit(127);
    }
}

pid_t fork_player(const std::string& exe, int stdin_fd, int stdout_fd,
                  double tl, long ml) {
    pid_t pid = ::fork();
    if (pid < 0) die("fork player failed");
    if (pid == 0) {
        // 子进程
        dup2_or_die(stdin_fd, 0);
        dup2_or_die(stdout_fd, 1);
        // stderr 继承到 judge.stderr，便于调试
        close_other_fds({});
        set_rlimits(tl, ml);
        // 新建进程组以便整体 kill
        setpgid(0, 0);
        execl(exe.c_str(), exe.c_str(), (char*)nullptr);
        std::fprintf(stderr, "[judge-child] exec %s failed: %s\n",
                     exe.c_str(), std::strerror(errno));
        std::_Exit(127);
    }
    return pid;
}

pid_t fork_manager(const std::string& exe, const std::string& input_path,
                   int a_read, int a_write, int b_read, int b_write,
                   int verdict_pipe_w, double tl, long ml) {
    pid_t pid = ::fork();
    if (pid < 0) die("fork manager failed");
    if (pid == 0) {
        // manager: 把 verdict 输出到 verdict_pipe_w（变成它的 stdout）
        dup2_or_die(verdict_pipe_w, 1);
        // 安装 fd 3/4/5/6
        dup2_or_die(a_read,  3);
        dup2_or_die(a_write, 4);
        dup2_or_die(b_read,  5);
        dup2_or_die(b_write, 6);
        close_other_fds({3, 4, 5, 6});
        set_rlimits(tl, ml);
        setpgid(0, 0);
        execl(exe.c_str(), exe.c_str(), input_path.c_str(), (char*)nullptr);
        std::fprintf(stderr, "[judge-child] exec manager %s failed: %s\n",
                     exe.c_str(), std::strerror(errno));
        std::_Exit(127);
    }
    return pid;
}

struct Outcome {
    std::string status = "__INVALID__";   // 内部哨兵；最终不会输出
    double score = 0.0;
    std::string detail = "unknown";
};

const char* signal_name(int sig) {
    switch (sig) {
        case SIGSEGV: return "SIGSEGV";
        case SIGABRT: return "SIGABRT";
        case SIGFPE:  return "SIGFPE";
        case SIGBUS:  return "SIGBUS";
        case SIGKILL: return "SIGKILL";
        case SIGTERM: return "SIGTERM";
        case SIGPIPE: return "SIGPIPE";
        case SIGXCPU: return "SIGXCPU";
        case SIGXFSZ: return "SIGXFSZ";
        default:      return "signal";
    }
}

void kill_group(pid_t pgid) {
    if (pgid > 0) ::killpg(pgid, SIGKILL);
}

// 解析 manager 写入 verdict pipe 的内容，仅取最后一行
Outcome parse_manager_verdict(const std::string& out) {
    Outcome r;
    size_t end = out.find_last_not_of("\r\n \t");
    if (end == std::string::npos) {
        r.status = "__INVALID__";
        r.detail = "manager produced no verdict line";
        return r;
    }
    size_t start = out.find_last_of('\n', end);
    start = (start == std::string::npos) ? 0 : start + 1;
    std::string last = out.substr(start, end - start + 1);

    std::istringstream iss(last);
    std::string tag;
    iss >> tag;
    if (tag == "AC") {
        double sc = 0;
        iss >> sc;
        std::string rest;
        std::getline(iss, rest);
        if (!rest.empty() && rest.front() == ' ') rest.erase(0, 1);
        r.status = "AC";
        r.score  = sc;
        r.detail = rest.empty() ? "accepted" : rest;
    } else if (tag == "WA" || tag == "CE" || tag == "PE" || tag == "TLE" ||
               tag == "MLE" || tag == "RE") {
        std::string rest;
        std::getline(iss, rest);
        if (!rest.empty() && rest.front() == ' ') rest.erase(0, 1);
        r.status = tag;
        r.score  = 0;
        r.detail = rest.empty() ? tag : rest;
    } else {
        r.status = "__INVALID__";
        r.detail = "unrecognized verdict: " + last;
    }
    return r;
}

} // namespace

int main(int argc, char** argv) {
    Args a;
    parse_args(argc, argv, a);

    // 4 条管道
    int a2m[2], m2a[2], b2m[2], m2b[2], v_pipe[2];
    make_pipe(a2m); make_pipe(m2a);
    make_pipe(b2m); make_pipe(m2b);
    make_pipe(v_pipe); // manager 把 verdict 写给我们

    // SIGPIPE 忽略，避免对端关闭时整个 judge 被杀
    std::signal(SIGPIPE, SIG_IGN);

    pid_t pid_alice = fork_player(a.alice,
                                  m2a[0], a2m[1],
                                  a.tl_alice, a.ml_alice);
    pid_t pid_bob   = fork_player(a.bob,
                                  m2b[0], b2m[1],
                                  a.tl_bob, a.ml_bob);

    pid_t pid_mgr   = fork_manager(a.manager, a.input,
                                   a2m[0], m2a[1],
                                   b2m[0], m2b[1],
                                   v_pipe[1],
                                   a.tl_manager, a.ml_manager);

    // 父进程：关掉所有用不到的 fd
    ::close(a2m[0]); ::close(a2m[1]);
    ::close(m2a[0]); ::close(m2a[1]);
    ::close(b2m[0]); ::close(b2m[1]);
    ::close(m2b[0]); ::close(m2b[1]);
    ::close(v_pipe[1]);

    // 异步读 manager 的 verdict 输出
    auto t_start = std::chrono::steady_clock::now();
    double wall_limit = std::max({a.tl_alice, a.tl_bob, a.tl_manager}) * 2 + 5.0;

    std::string verdict_buf;
    int vfd = v_pipe[0];
    {
        int fl = fcntl(vfd, F_GETFL, 0);
        fcntl(vfd, F_SETFL, fl | O_NONBLOCK);
    }

    int alive = 3;
    int st_alice = -1, st_bob = -1, st_mgr = -1;
    pid_t got;
    long alice_rss_kb = 0, bob_rss_kb = 0, manager_rss_kb = 0;
    double alice_elapsed_sec = 0.0, bob_elapsed_sec = 0.0;
    bool alice_exited_before_manager = false, bob_exited_before_manager = false;
    auto seconds_since_start = [&]() -> double {
        return std::chrono::duration<double>(
            std::chrono::steady_clock::now() - t_start).count();
    };

    auto reap_nohang = [&]() {
        int status = 0;
        struct rusage ru {};
        while ((got = ::wait4(-1, &status, WNOHANG, &ru)) > 0) {
            double finished_at = seconds_since_start();
            if (got == pid_alice) {
                st_alice = status;
                alice_rss_kb = std::max(alice_rss_kb, ru.ru_maxrss);
                alice_elapsed_sec = finished_at;
                alice_exited_before_manager = (st_mgr == -1);
                alive--;
            } else if (got == pid_bob) {
                st_bob = status;
                bob_rss_kb = std::max(bob_rss_kb, ru.ru_maxrss);
                bob_elapsed_sec = finished_at;
                bob_exited_before_manager = (st_mgr == -1);
                alive--;
            } else if (got == pid_mgr) {
                st_mgr = status;
                manager_rss_kb = std::max(manager_rss_kb, ru.ru_maxrss);
                alive--;
            }
        }
    };

    bool wall_killed = false;
    bool mgr_was_alive = true;
    while (alive > 0) {
        // 先尝试读 verdict pipe
        struct pollfd pfd { vfd, POLLIN, 0 };
        ::poll(&pfd, 1, 100);
        if (pfd.revents & (POLLIN | POLLHUP)) {
            char buf[4096];
            ssize_t n = ::read(vfd, buf, sizeof(buf));
            if (n > 0) verdict_buf.append(buf, buf + n);
        }
        reap_nohang();

        // 一旦 manager 退出，主动 kill 还在 read 等待的 alice/bob，
        // 避免等到 wall-clock 才超时。
        if (mgr_was_alive && st_mgr != -1) {
            mgr_was_alive = false;
            // 给 alice/bob 一个短暂的窗口主动退出（它们的对端 pipe 已 EOF）
            ::usleep(50 * 1000);
            reap_nohang();
            if (alive > 0) {
                if (st_alice == -1) kill_group(pid_alice);
                if (st_bob   == -1) kill_group(pid_bob);
            }
        }

        // 不在这里按 wall-clock 提前杀选手：
        // - 若选手未按协议输出完整消息，manager/protocol 会返回 WA；
        // - 若选手实际耗 CPU 超限，RLIMIT_CPU 会触发，最终返回 TLE。
        double elapsed = seconds_since_start();
        // 全局兜底，防止 manager/checker 卡死。
        if (!wall_killed && elapsed > wall_limit) {
            wall_killed = true;
            std::fprintf(stderr,
                         "[judge] wall clock timeout (%.2fs > %.2fs), killing all\n",
                         elapsed, wall_limit);
            kill_group(pid_alice);
            kill_group(pid_bob);
            kill_group(pid_mgr);
        }
    }

    // 阻塞 wait4 各子进程，尽量拿到 ru_maxrss（WNOHANG 在部分环境下为 0）
    auto reap_blocking = [&](pid_t pid, int& st, long& rss_kb, double* elapsed_sec) {
        if (st != -1) return;
        struct rusage ru{};
        if (::wait4(pid, &st, 0, &ru) > 0) {
            rss_kb = std::max(rss_kb, ru.ru_maxrss);
            if (elapsed_sec) *elapsed_sec = seconds_since_start();
        }
    };
    reap_blocking(pid_alice, st_alice, alice_rss_kb, &alice_elapsed_sec);
    reap_blocking(pid_bob, st_bob, bob_rss_kb, &bob_elapsed_sec);
    reap_blocking(pid_mgr, st_mgr, manager_rss_kb, nullptr);

    // manager 退出后再彻底吸干 verdict pipe
    while (true) {
        char buf[4096];
        ssize_t n = ::read(vfd, buf, sizeof(buf));
        if (n > 0) verdict_buf.append(buf, buf + n);
        else break;
    }
    ::close(vfd);

    // 分析每个进程的退出状态
    auto analyze = [](int st, const char* who) -> std::string {
        if (st < 0) return std::string(who) + ":not-reaped";
        if (WIFEXITED(st))   return std::string(who) + ":exit=" + std::to_string(WEXITSTATUS(st));
        if (WIFSIGNALED(st)) return std::string(who) + ":" + signal_name(WTERMSIG(st));
        return std::string(who) + ":unknown";
    };

    std::string ai = analyze(st_alice, "alice");
    std::string bi = analyze(st_bob,   "bob");
    std::string mi = analyze(st_mgr,   "manager");

    Outcome out = parse_manager_verdict(verdict_buf);
    long player_max_rss_kb = std::max(alice_rss_kb, bob_rss_kb);
    double player_elapsed_sec = std::max(alice_elapsed_sec, bob_elapsed_sec);

    auto player_over_memory = [&](long rss_kb, long limit_mb) -> bool {
        return rss_kb > 0 && rss_kb > limit_mb * 1024L;
    };
    auto player_cpu_tle = [](int st) -> bool {
        return st >= 0 && WIFSIGNALED(st) && WTERMSIG(st) == SIGXCPU;
    };
    auto player_killed = [](int st) -> bool {
        return st >= 0 && WIFSIGNALED(st) && WTERMSIG(st) == SIGKILL;
    };

    if (player_cpu_tle(st_alice)) {
        out.status = "TLE";
        out.score = 0;
        out.detail = "alice time limit exceeded";
    } else if (player_cpu_tle(st_bob)) {
        out.status = "TLE";
        out.score = 0;
        out.detail = "bob time limit exceeded";
    } else if (player_over_memory(alice_rss_kb, a.ml_alice)) {
        out.status = "MLE";
        out.score = 0;
        out.detail = "alice memory limit exceeded";
    } else if (player_over_memory(bob_rss_kb, a.ml_bob)) {
        out.status = "MLE";
        out.score = 0;
        out.detail = "bob memory limit exceeded";
    } else if (player_killed(st_alice) && alice_exited_before_manager) {
        out.status = player_over_memory(alice_rss_kb, a.ml_alice) ? "MLE" : "TLE";
        out.score = 0;
        out.detail = out.status == "MLE" ? "alice memory limit exceeded" : "alice time limit exceeded";
    } else if (player_killed(st_bob) && bob_exited_before_manager) {
        out.status = player_over_memory(bob_rss_kb, a.ml_bob) ? "MLE" : "TLE";
        out.score = 0;
        out.detail = out.status == "MLE" ? "bob memory limit exceeded" : "bob time limit exceeded";
    }

    // 若 manager 没给出有效 verdict，根据子进程退出状态推断
    if (out.status == "__INVALID__") {
        if (wall_killed) {
            out.status = "TLE";
            out.detail = "wall-clock timeout";
        } else {
            auto check_signal = [&](int st, const char* who) -> std::string {
                if (st >= 0 && WIFSIGNALED(st)) {
                    int sig = WTERMSIG(st);
                    if (sig == SIGXCPU) return std::string(who) + " TLE";
                    if (sig == SIGKILL) return std::string(who) + " TLE/MLE";
                    return std::string(who) + " RE (" + signal_name(sig) + ")";
                }
                if (st >= 0 && WIFEXITED(st) && WEXITSTATUS(st) != 0)
                    return std::string(who) + " RE (exit=" + std::to_string(WEXITSTATUS(st)) + ")";
                return "";
            };
            std::string r;
            auto apply_signal_result = [&](const std::string& msg) {
                out.detail = msg;
                if (msg.find(" TLE") != std::string::npos) out.status = "TLE";
                else if (msg.find("MLE") != std::string::npos) out.status = "MLE";
                else out.status = "RE";
            };
            if ((r = check_signal(st_alice, "alice"))   != "") { apply_signal_result(r); }
            else if ((r = check_signal(st_bob,   "bob")) != "") { apply_signal_result(r); }
            else if ((r = check_signal(st_mgr, "manager")) != "") { out.status = "RE"; out.detail = r; }
            else { out.status = "RE"; out.detail = "manager exited without verdict"; }
        }
    }

    if (out.status == "__INVALID__") {
        out.status = "RE";
        if (out.detail.empty()) out.detail = "judge internal error";
    }

    // 最终输出（最后一行供上层 OJ 解析；[metrics] 只统计 Alice/Bob 选手进程）
    std::printf("[debug] alice=%s bob=%s manager=%s\n", ai.c_str(), bi.c_str(), mi.c_str());
    std::printf("[debug] manager-output=%s\n", verdict_buf.c_str());
    std::printf("[metrics] time_sec=%.6f memory_kb=%ld\n", player_elapsed_sec, player_max_rss_kb);
    std::printf("%s %.6f %s\n", out.status.c_str(), out.score, out.detail.c_str());
    std::fflush(stdout);
    return 0;
}
