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
    const QUEUE_ITEM = "virtual:AI_Queue_Position";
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

            const btnAsk = panel.querySelector(".ai-stream");
            const btnStream = panel.querySelector(".ai-stream");
            const btnStop = panel.querySelector(".ai-stop");

            if (!elPrompt || !elAnswer || !btnStream) {
                log("Bind failed: ensure #ai_widget contains .ai-prompt .ai-answer .ai-stream");
                return null;
            }

            // Button handlers
            btnAsk.onclick = function () {
                im.writeValue(PROMPT_ITEM, elPrompt.value);
                try {
                    im.writeValue(QUEUE_ITEM, ""); // Clear queue position
                } catch (error) {
                    log("Queue item not available for clearing: " + error);
                }

                if (typeof actions["ai-ask-once"] === "function") {
                    actions["ai-ask-once"]([
                        BASE_URL,
                        stripVirtual(PROMPT_ITEM),
                        stripVirtual(ANSWER_ITEM),
                        stripVirtual(STATUS_ITEM),
                        stripVirtual(QUEUE_ITEM),
                        INCLUDE_CSV
                    ]);
                } else {
                    im.writeValue(STATUS_ITEM, "error: ai-ask-once not loaded");
                }
            };

            if (btnStream) {
                btnStream.onclick = function () {
                    const promptText = elPrompt.value.trim();
                    if (!promptText) {
                        im.writeValue(STATUS_ITEM, "error: Please enter a question");
                        return;
                    }

                    im.writeValue(PROMPT_ITEM, promptText);
                    im.writeValue(STATUS_ITEM, "waiting for response");
                    try {
                        im.writeValue(QUEUE_ITEM, ""); // Clear queue position
                    } catch (error) {
                        log("Queue item not available for clearing: " + error);
                    }

                    // Clear any previous answer
                    im.writeValue(ANSWER_ITEM, "");

                    if (typeof actions["ai-ask-stream"] === "function") {
                        try {
                            actions["ai-ask-stream"]([
                                BASE_URL,
                                stripVirtual(PROMPT_ITEM),
                                stripVirtual(ANSWER_ITEM),
                                stripVirtual(STATUS_ITEM),
                                stripVirtual(QUEUE_ITEM),
                                INCLUDE_CSV,
                                "",
                                "300000",
                                "",
                                "1"
                            ]);

                            // Set timeout for response
                            setTimeout(function () {
                                const currentStatus = im.readValue(STATUS_ITEM);
                                if (currentStatus === "waiting for response") {
                                    im.writeValue(STATUS_ITEM, "timeout: No response received");
                                }
                            }, 120000); // 2 minute timeout

                        } catch (error) {
                            log("Streaming error:", error);
                            im.writeValue(STATUS_ITEM, "error: Failed to start streaming");
                        }
                    } else {
                        im.writeValue(STATUS_ITEM, "error: Streaming service unavailable");
                    }
                };
            }

            if (btnStop) {
                btnStop.onclick = function () {
                    im.writeValue(STATUS_ITEM, "idle");
                };
            }

            const btnClear = panel.querySelector(".ai-clear");
            if (btnClear) {
                btnClear.onclick = function () {
                    elPrompt.value = '';
                    elPrompt.focus();
                };
            }

            // Poll UI from items (no subscribe)
            let lastPrompt = null, lastAnswer = null, lastStatus = null, lastQueue = null;

            const poll = setInterval(function () {
                const p = im.readValue(PROMPT_ITEM);
                const a = im.readValue(ANSWER_ITEM);
                const s = im.readValue(STATUS_ITEM);
                let q = null;

                // Check if queue item exists before reading
                try {
                    q = im.readValue(QUEUE_ITEM);
                } catch (error) {
                    // Queue item doesn't exist yet, initialize it
                    try {
                        im.writeValue(QUEUE_ITEM, "");
                        q = "";
                        log("Initialized virtual queue item: " + QUEUE_ITEM);
                    } catch (initError) {
                        log("Failed to initialize queue item: " + initError);
                        q = null;
                    }
                }

                if (p !== lastPrompt && p !== undefined) {
                    const pv = String(p ?? "");
                    if (elPrompt.value !== pv) elPrompt.value = pv;
                    lastPrompt = p;
                }

                if (a !== lastAnswer && a !== undefined) {
                    const answerText = String(a ?? "");
                    elAnswer.value = answerText;
                    elAnswer.scrollTop = elAnswer.scrollHeight;

                    // If we were waiting for response and now getting data, update status
                    if (lastStatus === "waiting for response" || String(s ?? "").includes("waiting")) {
                        im.writeValue(STATUS_ITEM, "receiving response");
                    }

                    // If we have a complete response, set status back to idle after a short delay
                    if (answerText && answerText.length > 0 && !answerText.includes("...") && !answerText.endsWith("...")) {
                        setTimeout(function () {
                            const currentStatus = im.readValue(STATUS_ITEM);
                            if (currentStatus === "receiving response" || currentStatus.includes("receiving")) {
                                im.writeValue(STATUS_ITEM, "idle");
                            }
                        }, 2000); // Wait 2 seconds after last update before marking as complete
                    }

                    lastAnswer = a;
                }

                if (elStatus && (s !== lastStatus || q !== lastQueue) && s !== undefined) {
                    let statusText = String(s ?? "");

                    // Include queue position if available and status indicates busy
                    if (q !== undefined && q !== null && q !== "" &&
                        (statusText.toLowerCase().includes('busy') || statusText.toLowerCase().includes('waiting'))) {
                        const queuePos = parseInt(q);
                        if (!isNaN(queuePos) && queuePos > 0) {
                            statusText += ` (Queue position: ${queuePos})`;
                        }
                    }

                    elStatus.textContent = statusText;

                    // Remove all status classes
                    elStatus.classList.remove('status-idle', 'status-busy', 'status-working', 'status-error');

                    // Add appropriate status class
                    if (statusText.toLowerCase().includes('idle')) {
                        elStatus.classList.add('status-idle');
                    } else if (statusText.toLowerCase().includes('waiting for response') || statusText.toLowerCase().includes('connecting') || statusText.toLowerCase().includes('busy')) {
                        elStatus.classList.add('status-busy');
                    } else if (statusText.toLowerCase().includes('processing')) {
                        elStatus.classList.add('status-busy');
                    } else if (statusText.toLowerCase().includes('working') || statusText.toLowerCase().includes('streaming') || statusText.toLowerCase().includes('responding') || statusText.toLowerCase().includes('receiving response')) {
                        elStatus.classList.add('status-working');
                    } else if (statusText.toLowerCase().includes('timeout') || statusText.toLowerCase().includes('error')) {
                        elStatus.classList.add('status-error');
                    }

                    lastStatus = s;
                    lastQueue = q;
                }
            }, 200);

            // Init once immediately
            try {
                const p0 = im.readValue(PROMPT_ITEM);
                const a0 = im.readValue(ANSWER_ITEM);
                const s0 = im.readValue(STATUS_ITEM);
                let q0 = null;

                // Safely read queue item
                try {
                    q0 = im.readValue(QUEUE_ITEM);
                } catch (error) {
                    // Initialize queue item if it doesn't exist
                    try {
                        im.writeValue(QUEUE_ITEM, "");
                        q0 = "";
                        log("Initialized virtual queue item on startup: " + QUEUE_ITEM);
                    } catch (initError) {
                        log("Failed to initialize queue item on startup: " + initError);
                        q0 = null;
                    }
                }

                if (p0 !== undefined) elPrompt.value = String(p0 ?? "");
                if (a0 !== undefined) elAnswer.value = String(a0 ?? "");
                if (elStatus && s0 !== undefined) {
                    let statusText = String(s0 ?? "");

                    // Include queue position if available and status indicates busy
                    if (q0 !== undefined && q0 !== null && q0 !== "" &&
                        (statusText.toLowerCase().includes('busy') || statusText.toLowerCase().includes('waiting'))) {
                        const queuePos = parseInt(q0);
                        if (!isNaN(queuePos) && queuePos > 0) {
                            statusText += ` (Queue position: ${queuePos})`;
                        }
                    }

                    elStatus.textContent = statusText;

                    // Apply initial status class
                    elStatus.classList.remove('status-idle', 'status-busy', 'status-working', 'status-error');
                    if (statusText.toLowerCase().includes('idle')) {
                        elStatus.classList.add('status-idle');
                    } else if (statusText.toLowerCase().includes('waiting for response') || statusText.toLowerCase().includes('connecting') || statusText.toLowerCase().includes('busy')) {
                        elStatus.classList.add('status-busy');
                    } else if (statusText.toLowerCase().includes('processing')) {
                        elStatus.classList.add('status-busy');
                    } else if (statusText.toLowerCase().includes('working') || statusText.toLowerCase().includes('streaming') || statusText.toLowerCase().includes('responding') || statusText.toLowerCase().includes('receiving response')) {
                        elStatus.classList.add('status-working');
                    } else if (statusText.toLowerCase().includes('timeout') || statusText.toLowerCase().includes('error')) {
                        elStatus.classList.add('status-error');
                    }
                }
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
