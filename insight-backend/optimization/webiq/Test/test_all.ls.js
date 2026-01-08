(function () {
    const MODULE_NAME = "Test-optimization-All",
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

    const PARAMETERS = [
        "ChuckSpeedRPM",
        "DualMode",
        "LayOn",
        "TapeLength",
        "WaitOffset",
        "OnRollPosition",
        "PrepareTape"
    ];

    let testModeEnabled = false;
    let testInterval = null;
    let currentParamIndex = 0;
    let sentCount = 0;
    let cycleRound = 0;

    function getRoot() {
        return document.querySelector("#test-panel");
    }

    function qs(sel) {
        const root = getRoot();
        return root ? root.querySelector(sel) : null;
    }

    function updateTestStatus() {
        const statusText = qs("#testStatus");
        const toggleBtn = qs("#toggleTestBtn");

        if (statusText) {
            statusText.textContent = testModeEnabled ? "ACTIVE" : "INACTIVE";
            statusText.style.color = testModeEnabled ? "#00d4ff" : "#6c757d";
        }
        if (toggleBtn) {
            toggleBtn.textContent = testModeEnabled ? "Disable Auto-Cycle Mode" : "Enable Auto-Cycle Mode";
            toggleBtn.className = testModeEnabled ? "test-button btn-danger" : "test-button btn-primary";
        }
    }

    function updateCurrentParam() {
        const currentParam = qs("#currentParam");
        if (currentParam) {
            currentParam.textContent = PARAMETERS[currentParamIndex];
        }
    }

    function updateStats() {
        const sentCountEl = qs("#sentCount");
        const cycleRoundEl = qs("#cycleRound");
        const lastSentEl = qs("#lastSent");

        if (sentCountEl) {
            sentCountEl.textContent = sentCount;
        }
        if (cycleRoundEl) {
            cycleRoundEl.textContent = cycleRound;
        }
        if (lastSentEl) {
            lastSentEl.textContent = new Date().toLocaleTimeString();
        }
    }

    async function sendTestOptimization() {
        const targetParam = PARAMETERS[currentParamIndex];

        try {
            log(`Sending test for parameter: ${targetParam} (index ${currentParamIndex})`);

            // Update display BEFORE sending to show what's being sent NOW
            updateCurrentParam();

            const response = await fetch(`${API_BASE_URL}/optimization/test/all`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ target_param: targetParam })
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const data = await response.json();

            if (!data.success) {
                log("Test failed:", data.message);
                return false;
            }

            log("Test optimization sent:", data);

            sentCount++;

            // Move to next parameter
            currentParamIndex = (currentParamIndex + 1) % PARAMETERS.length;

            // If we completed a full cycle
            if (currentParamIndex === 0) {
                cycleRound++;
            }

            updateStats();

            return true;
        } catch (error) {
            log("Error sending test optimization:", error);
            return false;
        }
    }

    function toggleTestMode() {
        testModeEnabled = !testModeEnabled;
        log("Test mode:", testModeEnabled ? "ENABLED" : "DISABLED");

        updateTestStatus();

        if (testModeEnabled) {
            // Send immediately
            sendTestOptimization();

            // Then cycle every 5 seconds
            testInterval = setInterval(() => {
                if (testModeEnabled) {
                    sendTestOptimization();
                }
            }, 5000);
        } else {
            if (testInterval) {
                clearInterval(testInterval);
                testInterval = null;
            }
        }
    }

    function init() {
        log("Initializing test-all module...");

        // Wait for DOM
        let attempts = 0;
        const maxAttempts = 100;

        const waitForRoot = setInterval(() => {
            attempts++;
            const root = getRoot();

            if (root || attempts >= maxAttempts) {
                clearInterval(waitForRoot);

                if (!root) {
                    log("ERROR: Could not find #test-panel");
                    return;
                }

                log("Found #test-panel, setting up controls");

                const toggleBtn = qs("#toggleTestBtn");
                if (toggleBtn) {
                    toggleBtn.addEventListener("click", toggleTestMode);
                    log("Toggle button listener attached");
                }

                const sendOnceBtn = qs("#sendOnceBtn");
                if (sendOnceBtn) {
                    sendOnceBtn.addEventListener("click", () => {
                        sendTestOptimization();
                    });
                    log("Send once button listener attached");
                }

                updateTestStatus();
                updateCurrentParam();
                log("Test-all module ready");
            }
        }, 100);
    }

    module.run = function (self) {
        log("Test-all module run() called");

        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", init);
        } else {
            init();
        }
    };

})();
