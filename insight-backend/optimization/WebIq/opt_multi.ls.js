(function () {
    const MODULE_NAME = "test-optimization.ls",
        ENABLE_LOGGING = true,
        RECORD_LOG = false,
        logger = shmi.requires("visuals.tools.logging")
            .createLogger(MODULE_NAME, ENABLE_LOGGING, RECORD_LOG),
        log = logger.log,
        module = shmi.pkg(MODULE_NAME);

    const API_BASE_URL = (function () {
        const origin = window.location.origin;
        if (origin.indexOf('file://') === 0) {
            return 'http://localhost:8088';
        } else {
            return origin.replace(/:\d+/, ':8088');
        }
    })();

    const POLL_INTERVAL = 2000; // 2 seconds

    // Map of parameter names to their normalized IDs
    const PARAM_MAP = {
        'DualMode': 'DualMode',
        'LayOn': 'LayOn',
        'TapeLength': 'TapeLength',
        'WaitOffset': 'WaitOffset',
        'OnRollPosition': 'OnRollPosition',
        'ChuckSpeed': 'ChuckSpeed',
        'ChuckSpeedRPM': 'ChuckSpeed', // Backend uses this name
        'PrepareTape': 'PrepareTape'
    };

    // Store active widget instances
    const widgets = {};

    class OptimizationWidget {
        constructor(rootElement) {
            this.root = rootElement;
            this.paramName = rootElement.getAttribute('data-param') || this.extractParamFromId();
            this.pollTimer = null;
            this.isConnected = false;
            this.connectionAttempts = 0;
            this.maxConnectionAttempts = 5;

            if (!this.paramName) {
                log("ERROR: Could not determine parameter name for widget", rootElement.id);
                return;
            }

            log(`Initializing widget for parameter: ${this.paramName}`);
            this.init();
        }

        extractParamFromId() {
            // Extract parameter from ID like "opt-root-ChuckSpeed"
            const id = this.root.id || '';
            const match = id.match(/opt-root-?(.+)/i);
            if (match) {
                const param = match[1];
                // Normalize parameter name
                return PARAM_MAP[param] || param;
            }
            return null;
        }

        qs(sel) {
            return this.root ? this.root.querySelector(sel) : null;
        }

        showElement(sel) {
            const el = this.qs(sel);
            if (el) el.classList.remove("hidden");
        }

        hideElement(sel) {
            const el = this.qs(sel);
            if (el) el.classList.add("hidden");
        }

        setText(sel, text) {
            const el = this.qs(sel);
            if (el) el.textContent = text;
        }

        showError(message) {
            this.setText(".opt-error", message);
            this.showElement(".opt-error");
            this.hideElement(".opt-loading");
            this.hideElement(".opt-content");
        }

        showFeedback(message, isSuccess) {
            const feedback = this.qs(".opt-feedback");
            if (feedback) {
                feedback.textContent = message;
                feedback.className = isSuccess ? "feedback feedback-success" : "feedback feedback-error";
                feedback.classList.remove("hidden");

                setTimeout(() => {
                    feedback.classList.add("hidden");
                }, 3000);
            }
        }

        updateSeverityBadge(severity) {
            const badge = this.qs(".opt-severity");
            if (badge) {
                badge.textContent = severity || "-";
                badge.className = "severity-badge";

                if (severity === "low") {
                    badge.classList.add("severity-low");
                } else if (severity === "medium") {
                    badge.classList.add("severity-medium");
                } else if (severity === "high") {
                    badge.classList.add("severity-high");
                }
            }
        }

        updateConfidenceBar(confidence) {
            const bar = this.qs(".opt-confidence-bar");
            if (bar && typeof confidence === "number") {
                const percentage = Math.round(confidence * 100);
                bar.style.width = percentage + "%";
            }
        }

        formatValue(value, decimals = 2) {
            if (typeof value === "number") {
                return value.toFixed(decimals);
            }
            return value;
        }

        matchesParameter(targetTag) {
            if (!targetTag) return false;

            // Normalize both names for comparison
            const normalizedTarget = PARAM_MAP[targetTag] || targetTag;
            const normalizedParam = PARAM_MAP[this.paramName] || this.paramName;

            return normalizedTarget.toLowerCase() === normalizedParam.toLowerCase();
        }

        displaySuggestion(data) {
            log(`[${this.paramName}] Displaying suggestion:`, data);

            // Update target info
            this.setText(".opt-target-tag", data.targetTag || "-");
            this.setText(".opt-target-id", data.targetId || "-");
            this.setText(".opt-value", this.formatValue(data.suggestedValue));

            // Update message (includes analysis and reason)
            this.setText(".opt-message", data.suggestionMessage || "No details available");

            // Update confidence
            const confidencePct = data.confidence ? (data.confidence * 100).toFixed(0) + "%" : "-";
            this.setText(".opt-confidence", confidencePct);
            this.updateConfidenceBar(data.confidence);

            // Update severity
            this.updateSeverityBadge(data.severity);

            // Update additional metrics
            this.setText(".opt-episode", data.episodeCount || "-");
            this.setText(".opt-reward", this.formatValue(data.bestReward, 3));

            // Show suggestion section
            this.showElement(".opt-suggestion");
            this.hideElement(".opt-none");
        }

        displayNoSuggestion() {
            log(`[${this.paramName}] No suggestion available`);
            this.hideElement(".opt-suggestion");
            this.showElement(".opt-none");
        }

        async fetchOptimization() {
            try {
                const response = await fetch(`${API_BASE_URL}/optimization/tags`, {
                    timeout: 5000 // 5 second timeout
                });

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }

                const data = await response.json();

                // Mark as connected on first success
                if (!this.isConnected) {
                    this.isConnected = true;
                    this.connectionAttempts = 0;
                    log(`[${this.paramName}] Successfully connected to optimization system`);
                }

                // Hide loading and errors, show content
                this.hideElement(".opt-loading");
                this.hideElement(".opt-error");
                this.showElement(".opt-content");

                // Update connection status
                this.setText(".opt-connection", "✓ Connected");

                // Update last update time
                const now = new Date();
                this.setText(".opt-last-update", now.toLocaleTimeString());

                // Only display if this suggestion is for THIS widget's parameter
                if (data.available && data.targetTag && this.matchesParameter(data.targetTag)) {
                    this.displaySuggestion(data);
                } else {
                    this.displayNoSuggestion();
                }

            } catch (error) {
                log(`[${this.paramName}] Error fetching optimization:`, error);

                this.connectionAttempts++;

                // If we've never connected or exceeded max attempts, show error
                if (!this.isConnected && this.connectionAttempts >= this.maxConnectionAttempts) {
                    this.showError(`Failed to connect to optimization system after ${this.maxConnectionAttempts} attempts.\n\nPlease check:\n1. Backend containers are running\n2. API is accessible at ${API_BASE_URL}\n3. Network connectivity`);
                } else if (this.isConnected) {
                    // If previously connected, just log and keep trying
                    log(`[${this.paramName}] Temporary connection issue, retrying...`);
                    this.setText(".opt-connection", "⚠ Reconnecting...");
                } else {
                    // Still trying to establish initial connection
                    log(`[${this.paramName}] Connection attempt ${this.connectionAttempts}/${this.maxConnectionAttempts}`);
                }
            }
        }

        async acceptSuggestion() {
            log(`[${this.paramName}] Accepting suggestion...`);

            const acceptBtn = this.qs(".opt-accept");
            if (acceptBtn) {
                acceptBtn.disabled = true;
                acceptBtn.textContent = "⏳ Accepting...";
            }

            try {
                const response = await fetch(`${API_BASE_URL}/optimization/accept`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' }
                });

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }

                const result = await response.json();
                log(`[${this.paramName}] Acceptance result:`, result);

                if (result.success) {
                    this.showFeedback("✓ Suggestion accepted!", true);
                    setTimeout(() => this.fetchOptimization(), 1000);
                } else {
                    this.showFeedback("✗ Failed to accept", false);
                }

            } catch (error) {
                log(`[${this.paramName}] Error accepting suggestion:`, error);
                this.showFeedback(`✗ Error: ${error.message}`, false);
            } finally {
                if (acceptBtn) {
                    acceptBtn.disabled = false;
                    acceptBtn.textContent = "✓ Accept Suggestion";
                }
            }
        }

        startPolling() {
            log(`[${this.paramName}] Starting polling (every ${POLL_INTERVAL}ms)`);

            // Initial fetch
            this.fetchOptimization();

            // Then poll
            this.pollTimer = setInterval(() => this.fetchOptimization(), POLL_INTERVAL);
        }

        stopPolling() {
            if (this.pollTimer) {
                clearInterval(this.pollTimer);
                this.pollTimer = null;
                log(`[${this.paramName}] Polling stopped`);
            }
        }

        init() {
            log(`[${this.paramName}] Initializing widget...`);

            // Reset connection state
            this.isConnected = false;
            this.connectionAttempts = 0;

            // Attach accept button listener
            const acceptBtn = this.qs(".opt-accept");
            if (acceptBtn) {
                acceptBtn.addEventListener("click", () => this.acceptSuggestion());
                log(`[${this.paramName}] Accept button listener attached`);
            }

            // Start polling
            this.startPolling();
            log(`[${this.paramName}] Widget ready`);
        }

        destroy() {
            this.stopPolling();
        }
    }

    function findAllWidgets() {
        // Find all optimization widget roots
        const roots = document.querySelectorAll('[id^="opt-root"]');

        log(`Found ${roots.length} optimization widget(s)`);

        roots.forEach(root => {
            const id = root.id;

            // Destroy and recreate if already exists (handles page reloads)
            if (widgets[id]) {
                log(`Reinitializing existing widget: ${id}`);
                widgets[id].destroy();
            }

            widgets[id] = new OptimizationWidget(root);
        });
    }

    function initModule() {
        log("Initializing optimization widgets module...");

        // Wait for DOM
        let attempts = 0;
        const maxAttempts = 100;

        const waitForWidgets = setInterval(() => {
            attempts++;

            findAllWidgets();

            if (Object.keys(widgets).length > 0 || attempts >= maxAttempts) {
                clearInterval(waitForWidgets);

                if (Object.keys(widgets).length === 0) {
                    log("ERROR: No optimization widgets found");
                } else {
                    log(`Initialized ${Object.keys(widgets).length} widget(s)`);
                }
            }
        }, 100);
    }

    module.run = function (self) {
        log("Optimization widgets module run() called");

        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", initModule);
        } else {
            initModule();
        }
    };

    // Clean up on unload
    if (typeof window !== "undefined") {
        window.addEventListener("beforeunload", () => {
            Object.values(widgets).forEach(widget => widget.destroy());
        });
    }

})();
