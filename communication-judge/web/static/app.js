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
