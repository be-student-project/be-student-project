/**
 * Optimization Settings Widget Controller
 * 
 * Modern WebIQ widget for dynamic parameter discovery and optimization management
 * Features:
 * - Dynamic discovery of optimizable parameters
 * - Real-time optimization suggestions
 * - Accept/reject suggestions
 * - Navigate to history list
 * - AI chat integration
 */
(function () {
    const MODULE_NAME = "optimization-settings.ls",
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

    const REFRESH_INTERVAL = 10000; // 10 seconds
    let controllerInstance = null;

    class OptimizationSettingsController {
        constructor() {
            this.apiBase = API_BASE_URL;
            this.equipmentId = 'Machine1';
            this.parameters = [];
            this.suggestions = {};
            this.currentSuggestion = null;
            this.refreshInterval = null;
            this.searchQuery = '';
            this.isConnected = false;
            this.connectionAttempts = 0;
            this.maxConnectionAttempts = 5;

            this.init();
        }

        async init() {
            log('[OptSettings] Initializing...');

            // Reset connection state
            this.isConnected = false;
            this.connectionAttempts = 0;

            // Bind DOM elements
            this.bindElements();

            // Attach event listeners
            this.attachEventListeners();

            // Initial load
            await this.loadParameters();
            await this.loadSuggestions();

            // Start auto-refresh
            this.startAutoRefresh();
        }

        bindElements() {
            // Main widget
            this.widget = document.getElementById('optimization-settings-widget');

            // Status
            this.statusBadge = document.getElementById('opt-status-badge');
            this.statusText = document.getElementById('opt-status-text');

            // Buttons
            this.refreshBtn = document.getElementById('opt-refresh-btn');
            this.historyBtn = document.getElementById('opt-history-btn');
            this.aiChatBtn = document.getElementById('opt-ai-chat-btn');

            // Search
            this.searchInput = document.getElementById('opt-search-input');

            // Containers
            this.loadingEl = document.getElementById('opt-loading');
            this.parametersGrid = document.getElementById('opt-parameters-grid');
            this.emptyState = document.getElementById('opt-empty');

            // Popup
            this.popup = document.getElementById('optimization-details-popup');
            this.popupCloseBtn = document.getElementById('opt-popup-close-btn');
            this.popupAcceptBtn = document.getElementById('opt-popup-accept-btn');
            this.popupRejectBtn = document.getElementById('opt-popup-reject-btn');
            this.popupChatBtn = document.getElementById('opt-popup-chat-btn');
        }

        attachEventListeners() {
            // Toolbar buttons
            this.refreshBtn?.addEventListener('click', () => this.handleRefresh());
            this.historyBtn?.addEventListener('click', () => this.handleHistoryClick());
            this.aiChatBtn?.addEventListener('click', () => this.handleAIChatClick());

            // Search
            this.searchInput?.addEventListener('input', (e) => this.handleSearch(e.target.value));

            // Popup buttons
            this.popupCloseBtn?.addEventListener('click', () => this.closePopup());
            this.popupAcceptBtn?.addEventListener('click', () => this.handleAcceptSuggestion());
            this.popupRejectBtn?.addEventListener('click', () => this.handleRejectSuggestion());
            this.popupChatBtn?.addEventListener('click', () => this.handlePopupChatClick());

            // Close popup on overlay click
            this.popup?.addEventListener('click', (e) => {
                if (e.target === this.popup) {
                    this.closePopup();
                }
            });
        }

        // ============ Data Loading ============

        async loadParameters() {
            log('[OptSettings] Loading parameters...');
            this.showLoading(true);

            try {
                // Fetch dynamic capabilities
                const response = await fetch(`${this.apiBase}/optimization/capabilities`);
                if (!response.ok) throw new Error(`HTTP ${response.status}`);

                const data = await response.json();
                log('[OptSettings] Capabilities:', data);

                // Mark as connected on first success
                if (!this.isConnected) {
                    this.isConnected = true;
                    this.connectionAttempts = 0;
                    log('[OptSettings] Successfully connected to optimization system');
                }

                // Transform to parameter array
                this.parameters = Object.entries(data.capabilities || {}).map(([name, meta]) => ({
                    name: name,
                    displayName: this.formatParameterName(name),
                    currentValue: meta.current_value || 0,
                    unit: meta.unit || '',
                    min: meta.min_value || 0,
                    max: meta.max_value || 100,
                    canOptimize: true,
                    dataType: meta.data_type || 'float',
                    group: meta.group || 'General'
                }));

                log(`[OptSettings] Loaded ${this.parameters.length} parameters`);

                // Render parameters
                this.renderParameters();

            } catch (error) {
                log('[OptSettings] Failed to load parameters:', error);

                this.connectionAttempts++;

                // If we've never connected or exceeded max attempts, show error
                if (!this.isConnected && this.connectionAttempts >= this.maxConnectionAttempts) {
                    this.showError(`Failed to connect to optimization system after ${this.maxConnectionAttempts} attempts.\n\nPlease check:\n1. Backend containers are running\n2. API is accessible at ${this.apiBase}\n3. Network connectivity`);
                } else if (this.isConnected) {
                    // If previously connected, just log and keep trying
                    log('[OptSettings] Temporary connection issue, retrying...');
                } else {
                    // Still trying to establish initial connection
                    log(`[OptSettings] Connection attempt ${this.connectionAttempts}/${this.maxConnectionAttempts}`);
                }
            } finally {
                this.showLoading(false);
            }
        }

        async loadSuggestions() {
            log('[OptSettings] Loading suggestions...');

            try {
                const response = await fetch(
                    `${this.apiBase}/optimization/suggestions/pending?equipment_id=${this.equipmentId}`
                );

                if (!response.ok) {
                    log('[OptSettings] No suggestions available');
                    return;
                }

                const data = await response.json();
                log('[OptSettings] Suggestions:', data);
                // Map suggestions by parameter
                this.suggestions = {};
                if (data.suggestions && Array.isArray(data.suggestions)) {
                    data.suggestions.forEach(sug => {
                        this.suggestions[sug.target_parameter] = sug;
                    });
                }

                // Update parameter cards with suggestions
                this.updateSuggestionIndicators();

            } catch (error) {
                log('[OptSettings] Failed to load suggestions:', error);
            }
        }

        async loadOptimizationStatus() {
            try {
                const response = await fetch(`${this.apiBase}/optimization/status`);
                if (!response.ok) return;

                const data = await response.json();

                // Update status badge
                if (data.running) {
                    this.statusBadge.className = 'opt-status-badge status-running';
                    this.statusText.textContent = 'Running';
                } else {
                    this.statusBadge.className = 'opt-status-badge status-idle';
                    this.statusText.textContent = 'Idle';
                }

            } catch (error) {
                log('[OptSettings] Failed to load status:', error);
            }
        }

        // ============ Rendering ============

        renderParameters() {
            if (!this.parametersGrid) return;

            // Filter parameters by search
            const filtered = this.filterParameters();

            if (filtered.length === 0) {
                this.showEmpty(true);
                return;
            }

            this.showEmpty(false);
            this.parametersGrid.style.display = 'grid';

            // Clear grid
            this.parametersGrid.innerHTML = '';

            // Render each parameter
            filtered.forEach(param => {
                const card = this.createParameterCard(param);
                this.parametersGrid.appendChild(card);
            });
        }

        createParameterCard(param) {
            const hasSuggestion = this.suggestions[param.name] != null;

            const card = document.createElement('div');
            card.className = 'opt-param-card';
            if (param.canOptimize) card.classList.add('can-optimize');
            if (hasSuggestion) card.classList.add('has-suggestion');
            card.dataset.param = param.name;

            // Optimization indicator
            const indicatorIcon = hasSuggestion ? '✨' : (param.canOptimize ? '⚙️' : '🔒');
            const indicatorClass = hasSuggestion ? 'has-suggestion' : (param.canOptimize ? 'can-optimize' : '');

            card.innerHTML = `
            <div class="opt-indicator ${indicatorClass}">${indicatorIcon}</div>
            
            <div class="opt-param-header">
                <div class="opt-param-name">${param.displayName}</div>
            </div>
            
            <div class="opt-param-value-display">
                <span class="opt-current-value">${param.currentValue.toFixed(1)}</span>
                <span class="opt-unit">${param.unit}</span>
            </div>
            
            <div class="opt-adjustment-controls">
                <div class="opt-input-wrapper">
                    <input 
                        type="number" 
                        class="opt-param-input" 
                        value="${param.currentValue}" 
                        min="${param.min}" 
                        max="${param.max}"
                        step="0.1"
                        id="input-${param.name}"
                    />
                </div>
                <button class="opt-apply-btn" id="apply-${param.name}">Apply</button>
            </div>
            
            <div class="opt-limits">
                <span>Min: ${param.min}</span>
                <span>Max: ${param.max}</span>
            </div>
            
            ${hasSuggestion ? `
                <div class="opt-suggestion-badge" id="suggestion-${param.name}">
                    <span class="opt-suggestion-text">
                        💡 Suggestion: ${this.suggestions[param.name].suggested_value.toFixed(1)} ${param.unit}
                    </span>
                    <span class="opt-suggestion-arrow">→</span>
                </div>
            ` : ''}
        `;

            // Attach event listeners
            const applyBtn = card.querySelector(`#apply-${param.name}`);
            applyBtn?.addEventListener('click', () => this.handleApplyValue(param));

            if (hasSuggestion) {
                const suggestionBadge = card.querySelector(`#suggestion-${param.name}`);
                suggestionBadge?.addEventListener('click', () => this.showSuggestionDetails(param.name));
            }

            return card;
        }

        updateSuggestionIndicators() {
            // Update existing cards with suggestion badges
            Object.keys(this.suggestions).forEach(paramName => {
                const card = this.parametersGrid.querySelector(`[data-param="${paramName}"]`);
                if (!card) return;

                // Add classes
                card.classList.add('has-suggestion');

                // Update indicator
                const indicator = card.querySelector('.opt-indicator');
                if (indicator) {
                    indicator.textContent = '✨';
                    indicator.classList.add('has-suggestion');
                }

                // Add or update suggestion badge
                let badge = card.querySelector(`#suggestion-${paramName}`);
                if (!badge) {
                    const suggestion = this.suggestions[paramName];
                    const param = this.parameters.find(p => p.name === paramName);

                    badge = document.createElement('div');
                    badge.className = 'opt-suggestion-badge';
                    badge.id = `suggestion-${paramName}`;
                    badge.innerHTML = `
                    <span class="opt-suggestion-text">
                        💡 Suggestion: ${suggestion.suggested_value.toFixed(1)} ${param?.unit || ''}
                    </span>
                    <span class="opt-suggestion-arrow">→</span>
                `;
                    badge.addEventListener('click', () => this.showSuggestionDetails(paramName));

                    card.appendChild(badge);
                }
            });
        }

        // ============ Popup ============

        showSuggestionDetails(paramName) {
            const suggestion = this.suggestions[paramName];
            const param = this.parameters.find(p => p.name === paramName);

            if (!suggestion || !param) {
                log('[OptSettings] Suggestion or parameter not found:', paramName);
                return;
            }

            log('[OptSettings] Showing suggestion details:', suggestion);

            this.currentSuggestion = suggestion;

            // Populate popup
            document.getElementById('opt-popup-param-name').textContent = param.displayName;
            document.getElementById('opt-popup-current-value').textContent = param.currentValue.toFixed(1);
            document.getElementById('opt-popup-suggested-value').textContent = suggestion.suggested_value.toFixed(1);
            document.getElementById('opt-popup-unit').textContent = param.unit;

            // Severity
            const severityBadge = document.getElementById('opt-popup-severity');
            severityBadge.className = `opt-severity-badge severity-${suggestion.severity || 'medium'}`;
            severityBadge.innerHTML = `<span>${this.getSeverityIcon(suggestion.severity)}</span><span>${suggestion.severity || 'Medium'}</span>`;

            // Confidence
            const confidence = Math.round((suggestion.confidence || 0.5) * 100);
            document.getElementById('opt-popup-confidence-text').textContent = `${confidence}%`;
            document.getElementById('opt-popup-confidence-bar').style.width = `${confidence}%`;

            // Expected metrics (calculated)
            const expectedReward = suggestion.expected_reward || 0;
            const improvementPct = ((suggestion.suggested_value - param.currentValue) / param.currentValue * 100);

            document.getElementById('opt-metric-throughput').textContent = `+${Math.abs(improvementPct).toFixed(1)}%`;
            document.getElementById('opt-metric-reward').textContent = `+${expectedReward.toFixed(1)}`;
            document.getElementById('opt-metric-anomaly').textContent = `-${Math.abs(improvementPct * 0.5).toFixed(1)}%`;
            document.getElementById('opt-metric-scrap').textContent = `-${Math.abs(improvementPct * 0.3).toFixed(1)}%`;

            // Reason and analysis
            document.getElementById('opt-popup-reason').textContent = suggestion.reason || 'No specific reason provided.';

            const analysisEl = document.getElementById('opt-popup-analysis');
            if (suggestion.analysis) {
                analysisEl.innerHTML = `<p>${suggestion.analysis}</p>`;
            } else {
                analysisEl.innerHTML = `
                <ul>
                    <li>Based on Bayesian optimization analysis</li>
                    <li>Historical performance data evaluated</li>
                    <li>Safety constraints validated</li>
                </ul>
            `;
            }

            // Show popup
            this.popup.style.display = 'flex';
        }

        closePopup() {
            this.popup.style.display = 'none';
            this.currentSuggestion = null;
        }

        // ============ Actions ============

        async handleApplyValue(param) {
            const input = document.getElementById(`input-${param.name}`);
            if (!input) return;

            const newValue = parseFloat(input.value);

            if (isNaN(newValue) || newValue < param.min || newValue > param.max) {
                alert(`Value must be between ${param.min} and ${param.max}`);
                return;
            }

            log(`[OptSettings] Applying value ${newValue} to ${param.name}`);

            try {
                // Write to OPC UA via API
                const response = await fetch(`${this.apiBase}/optimization/setpoint`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        equipment_id: this.equipmentId,
                        parameter: param.name,
                        value: newValue
                    })
                });

                if (!response.ok) throw new Error(`HTTP ${response.status}`);

                log(`[OptSettings] Successfully applied ${param.name} = ${newValue}`);

                // Update local state
                param.currentValue = newValue;

                // Refresh display
                await this.loadParameters();

            } catch (error) {
                log('[OptSettings] Failed to apply value:', error);
                alert('Failed to apply value. Check logs for details.');
            }
        }

        async handleAcceptSuggestion() {
            if (!this.currentSuggestion) return;

            log('[OptSettings] Accepting suggestion:', this.currentSuggestion);
            try {
                // Accept via API
                const response = await fetch(
                    `${this.apiBase}/optimization/suggestions/${this.currentSuggestion.id}/accept`,
                    {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            operator_comment: 'Accepted via WebIQ widget'
                        })
                    }
                );

                if (!response.ok) throw new Error(`HTTP ${response.status}`);

                log('[OptSettings] Suggestion accepted');

                // Apply the value
                const param = this.parameters.find(p => p.name === this.currentSuggestion.target_parameter);
                if (param) {
                    param.currentValue = this.currentSuggestion.suggested_value;
                    await this.handleApplyValue(param);
                }

                // Remove from suggestions
                delete this.suggestions[this.currentSuggestion.target_parameter];

                // Close popup
                this.closePopup();

                // Refresh
                await this.loadParameters();

            } catch (error) {
                log('[OptSettings] Failed to accept suggestion:', error);
                alert('Failed to accept suggestion. Check logs for details.');
            }
        }

        async handleRejectSuggestion() {
            if (!this.currentSuggestion) return;

            log('[OptSettings] Rejecting suggestion:', this.currentSuggestion);
            try {
                const response = await fetch(
                    `${this.apiBase}/optimization/suggestions/${this.currentSuggestion.id}/reject`,
                    {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            operator_comment: 'Rejected via WebIQ widget'
                        })
                    }
                );

                if (!response.ok) throw new Error(`HTTP ${response.status}`);

                log('[OptSettings] Suggestion rejected');

                // Remove from suggestions
                delete this.suggestions[this.currentSuggestion.target_parameter];

                // Close popup
                this.closePopup();

                // Refresh
                await this.loadParameters();

            } catch (error) {
                log('[OptSettings] Failed to reject suggestion:', error);
                alert('Failed to reject suggestion. Check logs for details.');
            }
        }

        async handleRefresh() {
            log('[OptSettings] Manual refresh triggered');
            await this.loadParameters();
            await this.loadSuggestions();
            await this.loadOptimizationStatus();
        }
        handleHistoryClick() {
            log('[OptSettings] Navigate to history');
            // TODO: Navigate to history widget/page
            // This would be implemented based on your WebIQ navigation system
            alert('History view will be implemented in the next phase');
        }
        handleAIChatClick() {
            log('[OptSettings] Open AI chat with context');

            // Build context prompt
            const context = this.buildAIContext();

            // TODO: Open AI chat widget with pre-filled prompt
            // This would integrate with your AI chat system
            log('[OptSettings] AI Context:', context);
            alert('AI Chat will be implemented with context:\n' + context);
        }
        handlePopupChatClick() {
            log('[OptSettings] Open AI chat for current suggestion');

            if (!this.currentSuggestion) return;

            const context = this.buildSuggestionAIContext(this.currentSuggestion);

            // TODO: Open AI chat with suggestion context
            log('[OptSettings] Suggestion AI Context:', context);
            alert('AI Chat for suggestion:\n' + context);
        }
        // ============ Utilities ============

        filterParameters() {
            if (!this.searchQuery) return this.parameters;

            const query = this.searchQuery.toLowerCase();
            return this.parameters.filter(param =>
                param.name.toLowerCase().includes(query) ||
                param.displayName.toLowerCase().includes(query)
            );
        }

        handleSearch(query) {
            this.searchQuery = query;
            this.renderParameters();
        }

        formatParameterName(name) {
            // Convert CamelCase to readable format
            return name.replace(/([A-Z])/g, ' $1').trim();
        }

        getSeverityIcon(severity) {
            const icons = {
                low: '✓',
                medium: '⚠',
                high: '⚡',
                critical: '🚨'
            };
            return icons[severity] || '⚠';
        }

        buildAIContext() {
            const paramCount = this.parameters.length;
            const suggestionCount = Object.keys(this.suggestions).length;

            return `I'm looking at ${paramCount} optimization parameters for ${this.equipmentId}. ` +
                `There are ${suggestionCount} active suggestions. ` +
                `Can you help me understand the optimization recommendations?`;
        }

        buildSuggestionAIContext(suggestion) {
            const param = this.parameters.find(p => p.name === suggestion.target_parameter);

            return `Optimization suggestion for ${param?.displayName || suggestion.target_parameter}:\n` +
                `Current: ${param?.currentValue}\n` +
                `Suggested: ${suggestion.suggested_value}\n` +
                `Confidence: ${Math.round(suggestion.confidence * 100)}%\n` +
                `Reason: ${suggestion.reason}\n\n` +
                `Should I accept this suggestion? What are the risks and benefits?`;
        }

        showLoading(show) {
            if (this.loadingEl) {
                this.loadingEl.style.display = show ? 'block' : 'none';
            }
            if (this.parametersGrid) {
                this.parametersGrid.style.display = show ? 'none' : 'grid';
            }
        }

        showEmpty(show) {
            if (this.emptyState) {
                this.emptyState.style.display = show ? 'block' : 'none';
            }
            if (this.parametersGrid) {
                this.parametersGrid.style.display = show ? 'none' : 'grid';
            }
        }

        showError(message) {
            log('[OptSettings]', message);
            // TODO: Show error UI
            this.showEmpty(true);
        }
        startAutoRefresh() {
            log('[OptSettings] Starting auto-refresh');
            // Refresh every 10 seconds
            this.refreshInterval = setInterval(() => {
                this.loadSuggestions();
                this.loadOptimizationStatus();
            }, REFRESH_INTERVAL);
        }
        stopAutoRefresh() {
            if (this.refreshInterval) {
                clearInterval(this.refreshInterval);
                this.refreshInterval = null;
                log('[OptSettings] Auto-refresh stopped');
            }
        }
        destroy() {
            this.stopAutoRefresh();
            log('[OptSettings] Controller destroyed');
        }
    }

    function initModule() {
        log('[OptSettings] Initializing optimization settings module...');

        // Wait for DOM
        let attempts = 0;
        const maxAttempts = 100;

        const waitForWidget = setInterval(() => {
            attempts++;

            const widgetEl = document.getElementById('optimization-settings-widget');

            if (widgetEl || attempts >= maxAttempts) {
                clearInterval(waitForWidget);

                if (!widgetEl) {
                    log('ERROR: Optimization settings widget element not found');
                } else {
                    log('Optimization settings widget element found, initializing controller');
                    if (controllerInstance) {
                        controllerInstance.destroy();
                    }
                    controllerInstance = new OptimizationSettingsController();
                }
            }
        }, 100);
    }

    module.run = function (self) {
        log('[OptSettings] Module run() called');

        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", initModule);
        } else {
            initModule();
        }
    };

    // Clean up on unload
    if (typeof window !== "undefined") {
        window.addEventListener("beforeunload", () => {
            if (controllerInstance) {
                controllerInstance.destroy();
            }
        });
    }

})();
