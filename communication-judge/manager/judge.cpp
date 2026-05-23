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
#include <cstddef>
#include <cstdint>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
#include <sys/resource.h>
#include <sys/wait.h>
#ifdef __linux__
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#endif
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

void close_fd(int& fd) {
    if (fd >= 0) {
        ::close(fd);
        fd = -1;
    }
}

void set_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl != -1) fcntl(fd, F_SETFL, fl | O_NONBLOCK);
}

long env_long(const char* name, long fallback, long lo, long hi) {
    const char* raw = std::getenv(name);
    if (!raw || !*raw) return fallback;
    char* end = nullptr;
    errno = 0;
    long v = std::strtol(raw, &end, 10);
    if (errno != 0 || end == raw || *end != '\0') return fallback;
    return std::max(lo, std::min(hi, v));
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

    // 限制写大文件，默认 64 MB，可由 CJ_FSIZE_KB 调整。
    long fsize_kb = env_long("CJ_FSIZE_KB", 64 * 1024, 1024, 1024 * 1024);
    r.rlim_cur = r.rlim_max = (rlim_t)fsize_kb * 1024;
    setrlimit(RLIMIT_FSIZE, &r);

    // 进程/线程数（Java 等运行时需较多 pthread；仍限制防 fork 炸弹）
    long max_proc = env_long("CJ_MAX_PROC", 256, 8, 2048);
    r.rlim_cur = r.rlim_max = (rlim_t)max_proc;
    setrlimit(RLIMIT_NPROC, &r);
}

bool is_elf_file(const std::string& path) {
    unsigned char magic[4] = {0, 0, 0, 0};
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    ssize_t n = ::read(fd, magic, sizeof(magic));
    ::close(fd);
    return n == 4 && magic[0] == 0x7f && magic[1] == 'E'
        && magic[2] == 'L' && magic[3] == 'F';
}

#ifdef __linux__
sock_filter bpf_stmt(uint16_t code, uint32_t k) {
    sock_filter f{};
    f.code = code;
    f.k = k;
    return f;
}

sock_filter bpf_jump(uint16_t code, uint32_t k, uint8_t jt, uint8_t jf) {
    sock_filter f{};
    f.code = code;
    f.jt = jt;
    f.jf = jf;
    f.k = k;
    return f;
}

void allow_syscall(std::vector<sock_filter>& filter, int nr) {
    filter.push_back(bpf_jump(BPF_JMP | BPF_JEQ | BPF_K, (uint32_t)nr, 0, 1));
    filter.push_back(bpf_stmt(BPF_RET | BPF_K, SECCOMP_RET_ALLOW));
}

bool install_seccomp_filter() {
#if defined(__x86_64__)
    std::vector<sock_filter> filter;
    filter.reserve(180);

    filter.push_back(
        bpf_stmt(BPF_LD | BPF_W | BPF_ABS, (uint32_t)offsetof(seccomp_data, arch))
    );
    filter.push_back(
        bpf_jump(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0)
    );
    filter.push_back(bpf_stmt(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS));
    filter.push_back(
        bpf_stmt(BPF_LD | BPF_W | BPF_ABS, (uint32_t)offsetof(seccomp_data, nr))
    );

#ifdef __NR_read
    allow_syscall(filter, __NR_read);
#endif
#ifdef __NR_write
    allow_syscall(filter, __NR_write);
#endif
#ifdef __NR_readv
    allow_syscall(filter, __NR_readv);
#endif
#ifdef __NR_writev
    allow_syscall(filter, __NR_writev);
#endif
#ifdef __NR_pread64
    allow_syscall(filter, __NR_pread64);
#endif
#ifdef __NR_pwrite64
    allow_syscall(filter, __NR_pwrite64);
#endif
#ifdef __NR_open
    allow_syscall(filter, __NR_open);
#endif
#ifdef __NR_openat
    allow_syscall(filter, __NR_openat);
#endif
#ifdef __NR_close
    allow_syscall(filter, __NR_close);
#endif
#ifdef __NR_stat
    allow_syscall(filter, __NR_stat);
#endif
#ifdef __NR_fstat
    allow_syscall(filter, __NR_fstat);
#endif
#ifdef __NR_lstat
    allow_syscall(filter, __NR_lstat);
#endif
#ifdef __NR_newfstatat
    allow_syscall(filter, __NR_newfstatat);
#endif
#ifdef __NR_statx
    allow_syscall(filter, __NR_statx);
#endif
#ifdef __NR_lseek
    allow_syscall(filter, __NR_lseek);
#endif
#ifdef __NR_mmap
    allow_syscall(filter, __NR_mmap);
#endif
#ifdef __NR_mprotect
    allow_syscall(filter, __NR_mprotect);
#endif
#ifdef __NR_munmap
    allow_syscall(filter, __NR_munmap);
#endif
#ifdef __NR_mremap
    allow_syscall(filter, __NR_mremap);
#endif
#ifdef __NR_madvise
    allow_syscall(filter, __NR_madvise);
#endif
#ifdef __NR_brk
    allow_syscall(filter, __NR_brk);
#endif
#ifdef __NR_access
    allow_syscall(filter, __NR_access);
#endif
#ifdef __NR_faccessat
    allow_syscall(filter, __NR_faccessat);
#endif
#ifdef __NR_faccessat2
    allow_syscall(filter, __NR_faccessat2);
#endif
#ifdef __NR_readlink
    allow_syscall(filter, __NR_readlink);
#endif
#ifdef __NR_readlinkat
    allow_syscall(filter, __NR_readlinkat);
#endif
#ifdef __NR_getcwd
    allow_syscall(filter, __NR_getcwd);
#endif
#ifdef __NR_arch_prctl
    allow_syscall(filter, __NR_arch_prctl);
#endif
#ifdef __NR_set_tid_address
    allow_syscall(filter, __NR_set_tid_address);
#endif
#ifdef __NR_set_robust_list
    allow_syscall(filter, __NR_set_robust_list);
#endif
#ifdef __NR_rseq
    allow_syscall(filter, __NR_rseq);
#endif
#ifdef __NR_rt_sigaction
    allow_syscall(filter, __NR_rt_sigaction);
#endif
#ifdef __NR_rt_sigprocmask
    allow_syscall(filter, __NR_rt_sigprocmask);
#endif
#ifdef __NR_rt_sigreturn
    allow_syscall(filter, __NR_rt_sigreturn);
#endif
#ifdef __NR_sigaltstack
    allow_syscall(filter, __NR_sigaltstack);
#endif
#ifdef __NR_ioctl
    allow_syscall(filter, __NR_ioctl);
#endif
#ifdef __NR_fcntl
    allow_syscall(filter, __NR_fcntl);
#endif
#ifdef __NR_poll
    allow_syscall(filter, __NR_poll);
#endif
#ifdef __NR_ppoll
    allow_syscall(filter, __NR_ppoll);
#endif
#ifdef __NR_select
    allow_syscall(filter, __NR_select);
#endif
#ifdef __NR_pselect6
    allow_syscall(filter, __NR_pselect6);
#endif
#ifdef __NR_epoll_create1
    allow_syscall(filter, __NR_epoll_create1);
#endif
#ifdef __NR_epoll_ctl
    allow_syscall(filter, __NR_epoll_ctl);
#endif
#ifdef __NR_epoll_wait
    allow_syscall(filter, __NR_epoll_wait);
#endif
#ifdef __NR_epoll_pwait
    allow_syscall(filter, __NR_epoll_pwait);
#endif
#ifdef __NR_dup
    allow_syscall(filter, __NR_dup);
#endif
#ifdef __NR_dup2
    allow_syscall(filter, __NR_dup2);
#endif
#ifdef __NR_dup3
    allow_syscall(filter, __NR_dup3);
#endif
#ifdef __NR_getpid
    allow_syscall(filter, __NR_getpid);
#endif
#ifdef __NR_getppid
    allow_syscall(filter, __NR_getppid);
#endif
#ifdef __NR_gettid
    allow_syscall(filter, __NR_gettid);
#endif
#ifdef __NR_getuid
    allow_syscall(filter, __NR_getuid);
#endif
#ifdef __NR_geteuid
    allow_syscall(filter, __NR_geteuid);
#endif
#ifdef __NR_getgid
    allow_syscall(filter, __NR_getgid);
#endif
#ifdef __NR_getegid
    allow_syscall(filter, __NR_getegid);
#endif
#ifdef __NR_getrandom
    allow_syscall(filter, __NR_getrandom);
#endif
#ifdef __NR_clock_gettime
    allow_syscall(filter, __NR_clock_gettime);
#endif
#ifdef __NR_clock_getres
    allow_syscall(filter, __NR_clock_getres);
#endif
#ifdef __NR_times
    allow_syscall(filter, __NR_times);
#endif
#ifdef __NR_uname
    allow_syscall(filter, __NR_uname);
#endif
#ifdef __NR_sysinfo
    allow_syscall(filter, __NR_sysinfo);
#endif
#ifdef __NR_prlimit64
    allow_syscall(filter, __NR_prlimit64);
#endif
#ifdef __NR_getrlimit
    allow_syscall(filter, __NR_getrlimit);
#endif
#ifdef __NR_futex
    allow_syscall(filter, __NR_futex);
#endif
#ifdef __NR_nanosleep
    allow_syscall(filter, __NR_nanosleep);
#endif
#ifdef __NR_sched_yield
    allow_syscall(filter, __NR_sched_yield);
#endif
#ifdef __NR_execve
    allow_syscall(filter, __NR_execve);
#endif
#ifdef __NR_execveat
    allow_syscall(filter, __NR_execveat);
#endif
#ifdef __NR_exit
    allow_syscall(filter, __NR_exit);
#endif
#ifdef __NR_exit_group
    allow_syscall(filter, __NR_exit_group);
#endif

    filter.push_back(bpf_stmt(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM));

    sock_fprog prog{};
    prog.len = (unsigned short)filter.size();
    prog.filter = filter.data();
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) return false;
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog) == 0;
#else
    return false;
#endif
}

void apply_seccomp_if_enabled(const std::string& exe) {
    const char* raw = std::getenv("CJ_SECCOMP");
    std::string mode = raw && *raw ? raw : "auto";
    if (mode == "0" || mode == "off" || mode == "false") return;

    bool native = is_elf_file(exe);
    if (mode == "auto" && !native) {
        std::fprintf(stderr, "[judge-child] seccomp skipped for interpreter wrapper: %s\n",
                     exe.c_str());
        return;
    }
    if (!install_seccomp_filter()) {
        std::fprintf(stderr, "[judge-child] seccomp install failed: %s\n",
                     std::strerror(errno));
        if (mode == "1" || mode == "on" || mode == "strict") {
            std::_Exit(127);
        }
        return;
    }
    std::fprintf(stderr, "[judge-child] seccomp enabled for %s\n", exe.c_str());
}
#endif

void apply_child_hardening(const std::string& exe) {
#ifdef __linux__
    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
    const char* no_net = std::getenv("CJ_NO_NET");
    if (no_net == nullptr || std::strcmp(no_net, "0") != 0) {
        if (unshare(CLONE_NEWNET) != 0 && errno != EPERM && errno != EINVAL) {
            std::fprintf(stderr, "[judge-child] unshare(CLONE_NEWNET) failed: %s\n",
                         std::strerror(errno));
        }
    }
    apply_seccomp_if_enabled(exe);
#endif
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

std::string json_escape_sample(const char* data, size_t len, size_t max_len) {
    size_t n = std::min(len, max_len);
    std::string out;
    out.reserve(n + 16);
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = static_cast<unsigned char>(data[i]);
        switch (c) {
            case '\\': out += "\\\\"; break;
            case '"':  out += "\\\""; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c >= 0x20 && c <= 0x7e) {
                    out.push_back(static_cast<char>(c));
                } else {
                    char buf[7];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", (unsigned)c);
                    out += buf;
                }
        }
    }
    return out;
}

std::string hex_sample(const char* data, size_t len, size_t max_len) {
    static const char* digits = "0123456789abcdef";
    size_t n = std::min(len, max_len);
    std::string out;
    out.reserve(n * 3);
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = static_cast<unsigned char>(data[i]);
        if (i) out.push_back(' ');
        out.push_back(digits[c >> 4]);
        out.push_back(digits[c & 0x0f]);
    }
    return out;
}

bool fd_trace_enabled() {
    static int enabled = [] {
        const char* raw = std::getenv("CJ_FD_TRACE");
        if (!raw) return 1;
        std::string v(raw);
        return (v == "0" || v == "false" || v == "FALSE" ||
                v == "off" || v == "OFF") ? 0 : 1;
    }();
    return enabled != 0;
}

size_t fd_trace_payload_limit() {
    static size_t limit = [] {
        const char* raw = std::getenv("CJ_TRACE_PAYLOAD_MAX");
        if (!raw) return (size_t)240;
        char* end = nullptr;
        long value = std::strtol(raw, &end, 10);
        if (end == raw || value < 0) return (size_t)240;
        if (value > 4096) return (size_t)4096;
        return (size_t)value;
    }();
    return limit;
}

long long& fd_trace_seq() {
    static long long seq = 1000000;
    return seq;
}

void trace_fd_chunk(const std::string& peer,
                    const std::string& direction,
                    const char* data,
                    size_t len) {
    if (!fd_trace_enabled()) return;
    size_t max_len = fd_trace_payload_limit();
    bool truncated = len > max_len;
    long long seq = ++fd_trace_seq();
    std::string hexed = hex_sample(data, len, max_len);
    std::fprintf(
        stderr,
        "[cj-trace] {\"seq\":%lld,\"peer\":\"%s\",\"direction\":\"%s\","
        "\"kind\":\"fd\",\"layer\":\"fd\",\"bytes\":%zu,\"payload_len\":%zu,"
        "\"payload\":\"%s\",\"payload_hex\":\"%s\",\"truncated\":%s}\n",
        seq,
        json_escape_sample(peer.data(), peer.size(), peer.size()).c_str(),
        json_escape_sample(direction.data(), direction.size(), direction.size()).c_str(),
        len,
        len,
        json_escape_sample(data, len, max_len).c_str(),
        hexed.c_str(),
        truncated ? "true" : "false"
    );
    std::fflush(stderr);
}

struct Relay {
    std::string peer;
    std::string direction;
    int read_fd = -1;
    int write_fd = -1;
    bool read_open = true;
    bool write_open = true;
    bool overflow = false;
    std::string pending;
};

void close_relay(Relay& r) {
    close_fd(r.read_fd);
    close_fd(r.write_fd);
    r.read_open = false;
    r.write_open = false;
    r.pending.clear();
}

void relay_read_available(Relay& r) {
    if (!r.read_open) return;
    constexpr size_t MAX_PENDING = 4 * 1024 * 1024;
    char buf[4096];
    while (true) {
        ssize_t n = ::read(r.read_fd, buf, sizeof(buf));
        if (n > 0) {
            trace_fd_chunk(r.peer, r.direction, buf, (size_t)n);
            if (r.pending.size() + (size_t)n > MAX_PENDING) {
                if (!r.overflow) {
                    std::fprintf(stderr,
                                 "[judge] relay buffer exceeded for %s, closing channel\n",
                                 r.direction.c_str());
                    r.overflow = true;
                }
                close_fd(r.read_fd);
                close_fd(r.write_fd);
                r.read_open = false;
                r.write_open = false;
                r.pending.clear();
                return;
            }
            r.pending.append(buf, buf + n);
            continue;
        }
        if (n == 0) {
            close_fd(r.read_fd);
            r.read_open = false;
            if (r.pending.empty()) {
                close_fd(r.write_fd);
                r.write_open = false;
            }
            return;
        }
        if (errno == EINTR) continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK) return;
        close_fd(r.read_fd);
        r.read_open = false;
        if (r.pending.empty()) {
            close_fd(r.write_fd);
            r.write_open = false;
        }
        return;
    }
}

void relay_write_available(Relay& r) {
    if (!r.write_open) return;
    while (!r.pending.empty()) {
        ssize_t n = ::write(r.write_fd, r.pending.data(), r.pending.size());
        if (n > 0) {
            r.pending.erase(0, (size_t)n);
            continue;
        }
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return;
        close_fd(r.write_fd);
        r.write_open = false;
        r.pending.clear();
        return;
    }
    if (!r.read_open) {
        close_fd(r.write_fd);
        r.write_open = false;
    }
}

void prepare_relay(Relay& r) {
    set_nonblock(r.read_fd);
    set_nonblock(r.write_fd);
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
        apply_child_hardening(exe);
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
        apply_child_hardening(exe);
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

    // 父进程作为 fd 层代理转发 Alice/Bob 与 manager 的通信，并记录底层 trace。
    int a_out[2], a_in[2], a_mgr_in[2], a_mgr_out[2];
    int b_out[2], b_in[2], b_mgr_in[2], b_mgr_out[2];
    int v_pipe[2];
    make_pipe(a_out); make_pipe(a_in);
    make_pipe(a_mgr_in); make_pipe(a_mgr_out);
    make_pipe(b_out); make_pipe(b_in);
    make_pipe(b_mgr_in); make_pipe(b_mgr_out);
    make_pipe(v_pipe); // manager 把 verdict 写给我们

    // SIGPIPE 忽略，避免对端关闭时整个 judge 被杀
    std::signal(SIGPIPE, SIG_IGN);

    pid_t pid_alice = fork_player(a.alice,
                                  a_in[0], a_out[1],
                                  a.tl_alice, a.ml_alice);
    pid_t pid_bob   = fork_player(a.bob,
                                  b_in[0], b_out[1],
                                  a.tl_bob, a.ml_bob);

    pid_t pid_mgr   = fork_manager(a.manager, a.input,
                                   a_mgr_in[0], a_mgr_out[1],
                                   b_mgr_in[0], b_mgr_out[1],
                                   v_pipe[1],
                                   a.tl_manager, a.ml_manager);

    // 父进程：关掉所有用不到的 fd
    ::close(a_out[1]); ::close(a_in[0]);
    ::close(a_mgr_in[0]); ::close(a_mgr_out[1]);
    ::close(b_out[1]); ::close(b_in[0]);
    ::close(b_mgr_in[0]); ::close(b_mgr_out[1]);
    ::close(v_pipe[1]);

    std::vector<Relay> relays = {
        {"alice", "alice->manager", a_out[0], a_mgr_in[1], true, true, false, ""},
        {"alice", "manager->alice", a_mgr_out[0], a_in[1], true, true, false, ""},
        {"bob",   "bob->manager",   b_out[0], b_mgr_in[1], true, true, false, ""},
        {"bob",   "manager->bob",   b_mgr_out[0], b_in[1], true, true, false, ""},
    };
    for (auto& r : relays) prepare_relay(r);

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
        std::vector<struct pollfd> pfds;
        pfds.push_back({vfd, POLLIN, 0});
        for (const auto& r : relays) {
            if (r.read_open && r.pending.size() < 4 * 1024 * 1024) {
                pfds.push_back({r.read_fd, POLLIN | POLLHUP | POLLERR, 0});
            }
            if (r.write_open && !r.pending.empty()) {
                pfds.push_back({r.write_fd, POLLOUT | POLLERR, 0});
            }
        }
        ::poll(pfds.data(), pfds.size(), 100);

        size_t poll_idx = 0;
        if (pfds[poll_idx++].revents & (POLLIN | POLLHUP)) {
            char buf[4096];
            ssize_t n = ::read(vfd, buf, sizeof(buf));
            if (n > 0) verdict_buf.append(buf, buf + n);
        }
        for (auto& r : relays) {
            if (r.read_open && r.pending.size() < 4 * 1024 * 1024) {
                short revents = pfds[poll_idx++].revents;
                if (revents & (POLLIN | POLLHUP | POLLERR)) {
                    relay_read_available(r);
                }
            }
            if (r.write_open && !r.pending.empty()) {
                short revents = pfds[poll_idx++].revents;
                if (revents & (POLLOUT | POLLERR)) {
                    relay_write_available(r);
                }
            } else if (!r.read_open && r.pending.empty() && r.write_open) {
                relay_write_available(r);
            }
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
    for (auto& r : relays) close_relay(r);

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
