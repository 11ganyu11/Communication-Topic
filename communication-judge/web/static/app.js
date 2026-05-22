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
