(function () {
    const MODULE_NAME = "ai-chat-widget.ls",
        ENABLE_LOGGING = true,
        RECORD_LOG = false,
        logger = shmi.requires("visuals.tools.logging")
            .createLogger(MODULE_NAME, ENABLE_LOGGING, RECORD_LOG),
        log = logger.log,
        module = shmi.pkg(MODULE_NAME);

    const BASE_URL = "http://127.0.0.1:8090";
    const PROMPT_ITEM = "virtual:AI_Query";
    const ANSWER_ITEM = "virtual:AI_Response";
    const STATUS_ITEM = "virtual:AI_Status";
    const INCLUDE_CSV = "";

    module.run = function (self) {
        const actions = shmi.pkg("visuals.session.userActions");
        const im = shmi.requires("visuals.session.ItemManager");

        function stripVirtual(n) {
            return String(n || "").replace(/^virtual:/, "");
        }

        function safeQuery(doc, sel) {
            try { return doc && doc.querySelector ? doc.querySelector(sel) : null; } catch { return null; }
        }

        function findInIframes(sel) {
            const frames = Array.prototype.slice.call(document.querySelectorAll("iframe"));
            for (let i = 0; i < frames.length; i++) {
                const f = frames[i];
                try {
                    const d = f.contentDocument || (f.contentWindow && f.contentWindow.document);
                    const el = safeQuery(d, sel);
                    if (el) return el;
                } catch (e) { }
            }
            return null;
        }

        function getSelfRoot() {
            if (self && typeof self.getElement === "function") return self.getElement();
            if (self && self.element) return self.element;
            return null;
        }

        function findAiPanel() {
            const sel = "#ai-panel";

            const selfRoot = getSelfRoot();
            if (selfRoot) {
                const inSelf = selfRoot.querySelector(sel);
                if (inSelf) return inSelf;
            }

            const inDoc = safeQuery(document, sel);
            if (inDoc) return inDoc;

            const inFrames = findInIframes(sel);
            if (inFrames) return inFrames;

            return null;
        }

        function bind(panel) {
            const elPrompt = panel.querySelector(".ai-prompt");
            const elAnswer = panel.querySelector(".ai-answer");
            const elStatus = panel.querySelector(".ai-status");

            const btnAsk = panel.querySelector(".ai-ask");
            const btnStream = panel.querySelector(".ai-stream");
            const btnStop = panel.querySelector(".ai-stop");

            if (!elPrompt || !elAnswer || !btnAsk) {
                log("Bind failed: ensure #ai-panel contains .ai-prompt .ai-answer .ai-ask");
                return null;
            }

            // Button handlers
            btnAsk.onclick = function () {
                im.writeValue(PROMPT_ITEM, elPrompt.value);

                if (typeof actions["ai-ask-once"] === "function") {
                    actions["ai-ask-once"]([
                        BASE_URL,
                        stripVirtual(PROMPT_ITEM),
                        stripVirtual(ANSWER_ITEM),
                        stripVirtual(STATUS_ITEM),
                        INCLUDE_CSV
                    ]);
                } else {
                    im.writeValue(STATUS_ITEM, "error: ai-ask-once not loaded");
                }
            };

            if (btnStream) {
                btnStream.onclick = function () {
                    im.writeValue(PROMPT_ITEM, elPrompt.value);

                    if (typeof actions["ai-ask-stream"] === "function") {
                        actions["ai-ask-stream"]([
                            BASE_URL,
                            stripVirtual(PROMPT_ITEM),
                            stripVirtual(ANSWER_ITEM),
                            stripVirtual(STATUS_ITEM),
                            INCLUDE_CSV,
                            "",
                            "300000",
                            "",
                            "1"
                        ]);
                    } else {
                        im.writeValue(STATUS_ITEM, "error: ai-ask-stream not loaded");
                    }
                };
            }

            if (btnStop) {
                btnStop.onclick = function () {
                    im.writeValue(STATUS_ITEM, "idle");
                };
            }

            // Poll UI from items (no subscribe)
            let lastPrompt = null, lastAnswer = null, lastStatus = null;

            const poll = setInterval(function () {
                const p = im.readValue(PROMPT_ITEM);
                const a = im.readValue(ANSWER_ITEM);
                const s = im.readValue(STATUS_ITEM);

                if (p !== lastPrompt && p !== undefined) {
                    const pv = String(p ?? "");
                    if (elPrompt.value !== pv) elPrompt.value = pv;
                    lastPrompt = p;
                }

                if (a !== lastAnswer && a !== undefined) {
                    elAnswer.value = String(a ?? "");
                    elAnswer.scrollTop = elAnswer.scrollHeight;
                    lastAnswer = a;
                }

                if (elStatus && s !== lastStatus && s !== undefined) {
                    elStatus.textContent = String(s ?? "");
                    lastStatus = s;
                }
            }, 200);

            // Init once immediately
            try {
                const p0 = im.readValue(PROMPT_ITEM);
                const a0 = im.readValue(ANSWER_ITEM);
                const s0 = im.readValue(STATUS_ITEM);
                if (p0 !== undefined) elPrompt.value = String(p0 ?? "");
                if (a0 !== undefined) elAnswer.value = String(a0 ?? "");
                if (elStatus && s0 !== undefined) elStatus.textContent = String(s0 ?? "");
            } catch { }

            return { poll: poll };
        }

        let handle = null;
        let tries = 0;
        const maxTries = 80;

        const t = setInterval(function () {
            tries++;
            const panel = findAiPanel();
            if (panel) {
                handle = bind(panel);
                if (handle) {
                    clearInterval(t);
                    log("AI widget bound OK (polling)");
                }
            }
            if (tries >= maxTries) {
                clearInterval(t);
                if (!handle) log("AI widget not found: ensure HTML root has id='ai-panel'");
            }
        }, 100);

        self.onDisable = function () {
            try { if (t) clearInterval(t); } catch { }
            try { if (handle && handle.poll) clearInterval(handle.poll); } catch { }
        };
    };

    log("ai-chat-widget module loaded");
})();
