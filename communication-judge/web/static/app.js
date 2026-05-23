(function () {
    "use strict";

    document.querySelectorAll("[data-copy-target]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var sel = btn.getAttribute("data-copy-target");
            var el = document.querySelector(sel);
            if (!el) return;
            var text = el.textContent || "";
            navigator.clipboard.writeText(text).then(function () {
                var old = btn.textContent;
                btn.textContent = "已复制";
                setTimeout(function () { btn.textContent = old; }, 1200);
            }).catch(function () {
                alert("复制失败，请手动选择文本复制。");
            });
        });
    });

    var nickInput = document.querySelector('input[name="nickname"]');
    if (nickInput && !nickInput.value) {
        try {
            var saved = localStorage.getItem("cj_nickname");
            if (saved) nickInput.value = saved;
        } catch (e) { /* ignore */ }
    }
    if (nickInput) {
        nickInput.addEventListener("change", function () {
            try {
                localStorage.setItem("cj_nickname", nickInput.value.trim());
            } catch (e) { /* ignore */ }
        });
    }

    var initSyncedHeights = function (root) {
        (root || document).querySelectorAll("[data-sync-height]").forEach(function (el) {
            var group = el.getAttribute("data-sync-height");
        if (!group || el.dataset.syncHeightReady) return;
        var peers = Array.prototype.slice.call(
            document.querySelectorAll('[data-sync-height="' + group + '"]')
        );
        peers.forEach(function (peer) {
            peer.dataset.syncHeightReady = "1";
        });
        if (peers.length < 2 || typeof ResizeObserver === "undefined") return;

        var syncing = false;
        var syncHeight = function (source) {
            if (syncing) return;
            syncing = true;
            var height = source.getBoundingClientRect().height;
            peers.forEach(function (peer) {
                if (peer === source) return;
                if (Math.abs(peer.getBoundingClientRect().height - height) > 1) {
                    peer.style.height = height + "px";
                }
            });
            syncing = false;
        };

        var initialHeight = Math.max.apply(null, peers.map(function (peer) {
            return peer.getBoundingClientRect().height;
        }));
        peers.forEach(function (peer) {
            peer.style.height = initialHeight + "px";
        });

        var observer = new ResizeObserver(function (entries) {
            entries.forEach(function (entry) {
                syncHeight(entry.target);
            });
        });
        peers.forEach(function (peer) {
            observer.observe(peer);
        });
        });
    };
    initSyncedHeights(document);

    var sampleList = document.querySelector("[data-sample-list]");
    var addSampleBtn = document.querySelector("[data-add-sample]");
    var refreshSampleItems = function () {
        if (!sampleList) return;
        var items = Array.prototype.slice.call(sampleList.querySelectorAll("[data-sample-item]"));
        items.forEach(function (item, idx) {
            var n = idx + 1;
            var title = item.querySelector(".fw-semibold");
            if (title) title.textContent = "样例 #" + n;
            item.querySelectorAll("[data-sync-height]").forEach(function (textarea) {
                textarea.dataset.syncHeightReady = "";
                textarea.setAttribute("data-sync-height", "problem-sample-" + n);
            });
            var removeBtn = item.querySelector("[data-remove-sample]");
            if (removeBtn) removeBtn.disabled = items.length <= 1;
        });
        initSyncedHeights(sampleList);
    };

    if (sampleList) {
        sampleList.addEventListener("click", function (event) {
            var btn = event.target.closest("[data-remove-sample]");
            if (!btn) return;
            var items = sampleList.querySelectorAll("[data-sample-item]");
            if (items.length <= 1) return;
            btn.closest("[data-sample-item]").remove();
            refreshSampleItems();
        });
        refreshSampleItems();
    }

    if (addSampleBtn && sampleList) {
        addSampleBtn.addEventListener("click", function () {
            var first = sampleList.querySelector("[data-sample-item]");
            if (!first) return;
            var clone = first.cloneNode(true);
            clone.querySelectorAll("textarea").forEach(function (textarea) {
                textarea.value = "";
                textarea.style.height = "";
                textarea.dataset.syncHeightReady = "";
            });
            sampleList.appendChild(clone);
            refreshSampleItems();
        });
    }

    var markdownRoot = document.querySelector("[data-markdown-preview-root]");
    if (markdownRoot) {
        var markdownSource = markdownRoot.querySelector("[data-markdown-source]");
        var markdownPreview = markdownRoot.querySelector("[data-markdown-preview]");
        var markdownState = markdownRoot.querySelector("[data-markdown-preview-state]");
        var markdownPreviewUrl = markdownRoot.getAttribute("data-preview-url");
        var markdownTimer = null;
        var lastMarkdownText = markdownSource ? markdownSource.value : "";
        var setMarkdownState = function (text) {
            if (markdownState) markdownState.textContent = text;
        };
        var escapeHtml = function (text) {
            return (text || "").replace(/[&<>"']/g, function (ch) {
                return ({
                    "&": "&amp;",
                    "<": "&lt;",
                    ">": "&gt;",
                    "\"": "&quot;",
                    "'": "&#39;"
                })[ch];
            });
        };
        var fallbackMarkdown = function (text) {
            var html = escapeHtml(text || "");
            html = html.replace(/^### (.*)$/gm, "<h3>$1</h3>");
            html = html.replace(/^## (.*)$/gm, "<h2>$1</h2>");
            html = html.replace(/^# (.*)$/gm, "<h2>$1</h2>");
            html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
            html = html.split(/\n{2,}/).map(function (block) {
                if (/^\s*<h[23]>/.test(block)) return block;
                return "<p>" + block.replace(/\n/g, "<br>") + "</p>";
            }).join("");
            return html || '<p class="text-muted mb-0">暂无预览</p>';
        };
        var updateMarkdownPreview = function () {
            if (!markdownSource || !markdownPreview) return;
            var text = markdownSource.value || "";
            if (text === lastMarkdownText && markdownPreview.innerHTML.trim()) return;
            lastMarkdownText = text;
            setMarkdownState("正在预览…");
            if (!markdownPreviewUrl || typeof fetch === "undefined") {
                markdownPreview.innerHTML = fallbackMarkdown(text);
                setMarkdownState("实时预览");
                return;
            }
            var body = new URLSearchParams();
            body.set("text", text);
            fetch(markdownPreviewUrl, {
                method: "POST",
                headers: {
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded"
                },
                body: body.toString()
            }).then(function (resp) {
                if (!resp.ok) throw new Error("preview failed");
                return resp.json();
            }).then(function (data) {
                markdownPreview.innerHTML = data.html || '<p class="text-muted mb-0">暂无预览</p>';
                setMarkdownState("实时预览");
            }).catch(function () {
                markdownPreview.innerHTML = fallbackMarkdown(text);
                setMarkdownState("本地预览");
            });
        };
        if (markdownSource) {
            markdownSource.addEventListener("input", function () {
                clearTimeout(markdownTimer);
                markdownTimer = setTimeout(updateMarkdownPreview, 220);
            });
        }
    }

    var protocolTemplateSelect = document.querySelector("[data-protocol-template]");
    var insertProtocolTemplateBtn = document.querySelector("[data-insert-protocol-template]");
    var protocolFields = {
        mode: document.querySelector("[data-protocol-mode]"),
        doc: document.querySelector("[data-protocol-doc]"),
        roles: document.querySelector("[data-protocol-roles]"),
        format: document.querySelector("[data-protocol-format]"),
        messages: document.querySelector("[data-protocol-messages]")
    };
    var protocolTemplates = {
        line_text: {
            mode: "line_text",
            doc: "评测器分别启动 Alice 与 Bob。两端通过标准输入读取评测器发送的命令，并通过标准输出返回一行文本消息；每次输出后必须 flush。",
            roles: "Alice 根据私有输入生成给 Bob 的消息；Bob 根据自己的私有输入和收到的消息输出答案。评测器负责转发合法消息并统计通信次数。",
            format: "一行一条消息，字段用空格分隔。建议命令形如 BIT 0、BIT 1、ANSWER x。评测器只接受题面定义过的命令。",
            messages: "限制最大消息数、单条消息长度和超时时间。非法命令、缺少 flush 或提前退出均判为 WA。"
        },
        binary_u32le: {
            mode: "binary_u32le",
            doc: "消息使用二进制帧：4 字节小端无符号长度 + payload。评测器读取完整帧后再转发或判定。",
            roles: "Alice 与 Bob 不直接互连，所有二进制帧都经过 checker。checker 可检查帧长度、payload 内容和总通信量。",
            format: "每条消息先写入 uint32 little-endian 长度，再写入对应字节串。长度不得超过题目限制，空 payload 需要明确说明是否允许。",
            messages: "限制最大帧数、总字节数、单帧字节数和等待超时。长度越界、帧不完整或 payload 不符合协议均判为 WA。"
        },
        cpp_functions: {
            mode: "cpp_functions",
            doc: "选手只提交 C++ 函数实现，不写 main。系统编译时自动链接交互驱动，checker 通过函数接口模拟 Alice/Bob 的通信过程。",
            roles: "题目提供头文件声明 Alice/Bob 需要实现的函数。checker 调用函数并验证返回值、消息内容或通信轮数。",
            format: "在头文件中明确函数签名、参数含义、返回值约束和可调用次数。函数式题建议避免全局未初始化状态造成多测污染。",
            messages: "约束函数返回范围、异常行为、总调用次数和内存使用。签名不匹配会编译失败，非法返回值判为 WA。"
        }
    };
    if (protocolTemplateSelect && insertProtocolTemplateBtn) {
        insertProtocolTemplateBtn.addEventListener("click", function () {
            var key = protocolTemplateSelect.value;
            var tpl = protocolTemplates[key];
            if (!tpl) return;
            var hasContent = Object.keys(protocolFields).some(function (name) {
                return protocolFields[name] && protocolFields[name].value.trim();
            });
            if (hasContent && !window.confirm("当前协议字段已有内容，是否覆盖为模板？")) {
                return;
            }
            Object.keys(protocolFields).forEach(function (name) {
                if (!protocolFields[name]) return;
                protocolFields[name].value = tpl[name] || "";
                protocolFields[name].dispatchEvent(new Event("input"));
            });
            if (protocolFields.mode) protocolFields.mode.focus();
        });
    }

    var sourceFile = document.querySelector("[data-source-file]");
    var sourceCode = document.querySelector("[data-source-code]");
    var sourceMeter = document.querySelector("[data-source-meter]");
    var sourceWarning = document.querySelector("[data-source-warning]");
    var sourceExt = document.querySelector('select[name="source_ext"]');
    var extFromName = function (name) {
        var m = /\.([^.]+)$/.exec(name || "");
        return m ? m[1].toLowerCase() : "";
    };
    var refreshSourceAssist = function () {
        var code = sourceCode ? sourceCode.value : "";
        var hasCode = code.trim().length > 0;
        var hasFile = sourceFile && sourceFile.files && sourceFile.files.length > 0;
        if (sourceMeter) {
            if (!hasCode) {
                sourceMeter.textContent = "当前未粘贴代码。";
            } else {
                var lines = code.split(/\r\n|\r|\n/).length;
                var bytes = new Blob([code]).size;
                sourceMeter.textContent = "已粘贴 " + lines + " 行，约 " + bytes + " 字节。";
            }
        }
        if (sourceWarning) {
            if (hasFile && hasCode) {
                sourceWarning.classList.remove("d-none");
                sourceWarning.textContent = "已同时选择文件并粘贴代码，本次提交会优先使用上传文件。";
            } else {
                sourceWarning.classList.add("d-none");
                sourceWarning.textContent = "";
            }
        }
    };
    if (sourceFile) {
        sourceFile.addEventListener("change", function () {
            if (sourceExt && sourceFile.files && sourceFile.files[0]) {
                var ext = extFromName(sourceFile.files[0].name);
                if (ext) {
                    Array.prototype.some.call(sourceExt.options, function (option) {
                        if (option.value === ext) {
                            sourceExt.value = ext;
                            return true;
                        }
                        return false;
                    });
                }
            }
            refreshSourceAssist();
        });
    }
    if (sourceCode) {
        sourceCode.addEventListener("input", refreshSourceAssist);
        refreshSourceAssist();
    }

    var templateSelect = document.querySelector("[data-code-template]");
    var insertTemplateBtn = document.querySelector("[data-insert-template]");
    var codeTemplates = {
        cpp: [
            "#include <bits/stdc++.h>",
            "using namespace std;",
            "",
            "int main() {",
            "    ios::sync_with_stdio(false);",
            "    cin.tie(nullptr);",
            "",
            "    // TODO: 同一份源码根据运行身份实现 Alice / Bob 逻辑",
            "    return 0;",
            "}",
            ""
        ].join("\n"),
        python: [
            "import sys",
            "",
            "def main():",
            "    # TODO: 同一份源码根据运行身份实现 Alice / Bob 逻辑",
            "    pass",
            "",
            "if __name__ == \"__main__\":",
            "    main()",
            ""
        ].join("\n"),
        java: [
            "public class Communication {",
            "    public static void main(String[] args) throws Exception {",
            "        // TODO: 同一份源码根据运行身份实现 Alice / Bob 逻辑",
            "    }",
            "}",
            ""
        ].join("\n")
    };
    if (templateSelect && insertTemplateBtn && sourceCode) {
        insertTemplateBtn.addEventListener("click", function () {
            var key = templateSelect.value;
            if (!key || !codeTemplates[key]) return;
            if (sourceCode.value.trim() && !window.confirm("当前代码框已有内容，是否覆盖为模板？")) {
                return;
            }
            sourceCode.value = codeTemplates[key];
            sourceCode.dispatchEvent(new Event("input"));
            sourceCode.focus();
        });
    }

    var checkerTemplateSelect = document.querySelector("[data-checker-template]");
    var insertCheckerTemplateBtn = document.querySelector("[data-insert-checker-template]");
    var checkerCode = document.querySelector("[data-checker-code]");
    var checkerTemplates = {
        relay_bits_int: [
            "#include \"checkerlib.hpp\"",
            "",
            "int main(int argc, char** argv) {",
            "    cj::Checker ck(argc, argv);",
            "",
            "    auto [n, expected] = ck.input().read<int, long long>();",
            "    ck.require_input(n > 0, \"n must be positive\");",
            "",
            "    ck.max_messages((long long)n * 2 + 10).timeout_ms(1200);",
            "    ck.alice().send(n);",
            "    ck.bob().send(n);",
            "",
            "    int bits = ck.relay_bits(\"alice\", \"bob\", n);",
            "    long long got = ck.bob().expect_int_after(\"ANSWER\");",
            "    ck.require_eq(got, expected, \"wrong ANSWER\");",
            "",
            "    ck.ac(\"bits=\" + std::to_string(bits));",
            "}",
            ""
        ].join("\n"),
        alice_int_bob_int: [
            "#include \"checkerlib.hpp\"",
            "",
            "int main(int argc, char** argv) {",
            "    cj::Checker ck(argc, argv);",
            "",
            "    auto [alice_input, bob_input, expected] =",
            "        ck.input().read<long long, long long, long long>();",
            "",
            "    ck.max_messages(8).timeout_ms(1200);",
            "    ck.alice().send(alice_input);",
            "",
            "    long long x = ck.alice().expect_int_after(\"X\");",
            "    ck.bob().send(bob_input, x);",
            "",
            "    long long got = ck.bob().expect_int_after(\"ANSWER\");",
            "    ck.require_eq(got, expected, \"wrong ANSWER\");",
            "",
            "    ck.ac(\"ok\");",
            "}",
            ""
        ].join("\n"),
        binary_ping: [
            "#include \"checkerlib.hpp\"",
            "",
            "int main(int argc, char** argv) {",
            "    cj::Checker ck(argc, argv);",
            "",
            "    auto [rounds, secret] = ck.input().read<int, std::string>();",
            "    ck.require_input(1 <= rounds && rounds <= 8, \"invalid rounds\");",
            "",
            "    ck.binary_u32le().max_messages(32).max_bytes(4096).timeout_ms(1500);",
            "    ck.alice().send_binary(secret);",
            "    ck.bob().send_binary(secret);",
            "",
            "    std::string from_a = ck.alice().recv_binary();",
            "    ck.bob().send_binary(from_a);",
            "    std::string from_b = ck.bob().recv_binary();",
            "    ck.require_eq(from_b, secret, \"payload mismatch\");",
            "",
            "    ck.ac(\"binary ok\");",
            "}",
            ""
        ].join("\n")
    };
    if (checkerTemplateSelect && insertCheckerTemplateBtn && checkerCode) {
        insertCheckerTemplateBtn.addEventListener("click", function () {
            var key = checkerTemplateSelect.value;
            if (!key || !checkerTemplates[key]) return;
            if (checkerCode.value.trim() && !window.confirm("当前 checker 已有内容，是否覆盖为模板？")) {
                return;
            }
            checkerCode.value = checkerTemplates[key];
            checkerCode.focus();
        });
    }

    var pollRoot = document.documentElement;
    if (pollRoot.getAttribute("data-submission-list-poll")) {
        setInterval(function () {
            window.location.reload();
        }, 5000);
    }

    var pollSid = pollRoot.getAttribute("data-submission-poll");
    var pollUrl = pollRoot.getAttribute("data-submission-status-url");
    if (pollSid && pollUrl) {
        var pollHint = document.querySelector("[data-submission-poll-hint]");
        var pollMsg = document.querySelector("[data-poll-message]");
        var statusHero = document.querySelector(".status-hero");
        var pollInterval = 2000;

        var updatePollUi = function (data) {
            if (!data) return;
            if (pollMsg && data.queue_ahead > 0) {
                pollMsg.textContent = "排队中，前方约 " + data.queue_ahead + " 个任务…";
            } else if (pollMsg && data.status === "JUDGING") {
                pollMsg.textContent = "评测中，请稍候…";
            } else if (pollMsg) {
                pollMsg.textContent = "正在评测，状态将自动更新…";
            }
            if (data.done) {
                window.location.reload();
            }
        };

        var tick = function () {
            fetch(pollUrl, { headers: { Accept: "application/json" } })
                .then(function (r) { return r.json(); })
                .then(updatePollUi)
                .catch(function () { /* ignore transient errors */ });
        };
        tick();
        setInterval(tick, pollInterval);
    }

    document.querySelectorAll("[data-judging-form]").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            if (event.defaultPrevented) return;
            var button = form.querySelector("[data-judging-button]") || form.querySelector('[type="submit"]');
            var message = form.getAttribute("data-judging-text") || "正在评测";
            if (button) {
                button.disabled = true;
                button.dataset.originalText = button.innerHTML;
                button.innerHTML = '<span class="judging-button-spinner" aria-hidden="true"></span>' + message + "...";
            }
            form.classList.add("is-judging");
            var hint = form.querySelector("[data-judging-hint]");
            if (!hint) {
                hint = document.createElement("div");
                hint.className = "judging-inline-hint";
                hint.setAttribute("data-judging-hint", "1");
                form.appendChild(hint);
            }
            hint.textContent = message + "，请稍候。";
        });
    });
})();
