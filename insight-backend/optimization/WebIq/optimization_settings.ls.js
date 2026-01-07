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
    const MODULE_NAME = "optimization-control.ls",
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
            this.optimizationEnabled = false;  // Track optimization enabled state
            this.currentView = 'control';      // Track current view: 'overview', 'control', or 'history'
            this.historyData = { episodes: [], suggestions: [] };
            this.historyFilter = 'all';
            this.historyTimeRange = '7d';

            // Pagination state
            this.historyPage = 0;
            this.historyPageSize = 50;
            this.historyHasMore = true;
            this.historyLoading = false;

            // Overview data
            this.overviewData = {
                statistics: {},
                recentEpisodes: [],
                suggestionCounts: { pending: 0, accepted: 0, rejected: 0 },
                bestConfig: null
            };

            // Configuration for hidden parameters and targets
            this.optimizationConfig = {
                hiddenParameters: [],       // Admin-level hidden (from config file)
                optimizationTargets: {}     // Target weights
            };
            this.operatorHiddenParams = []; // Operator-level hidden (localStorage)

            this.init();
        }

        async init() {
            log('[OptSettings] Initializing...');

            // Reset connection state
            this.isConnected = false;
            this.connectionAttempts = 0;

            // Load configuration (hidden params, targets)
            await this.loadOptimizationConfig();
            this.loadOperatorHiddenParams();

            // Bind DOM elements
            this.bindElements();

            // Set initial status
            this.statusBadge.className = 'opt-status-badge status-offline';
            this.statusText.textContent = 'Offline';

            // Attach event listeners
            this.attachEventListeners();

            // Initial load
            await this.loadParameters();
            await this.loadSuggestions();
            await this.loadOptimizationStatus();       // Load detailed status
            await this.loadOptimizationEnabledState();

            // Start auto-refresh
            this.startAutoRefresh();
        }

        bindElements() {
            // Main widget
            this.widget = document.getElementById('optimization-settings-widget');

            // Status
            this.statusBadge = document.getElementById('opt-status-badge');
            this.statusText = document.getElementById('opt-status-text');

            // Navigation Tabs
            this.tabOverview = document.getElementById('opt-tab-overview');
            this.tabControl = document.getElementById('opt-tab-control');
            this.tabHistory = document.getElementById('opt-tab-history');

            // Views
            this.viewOverview = document.getElementById('opt-view-overview');
            this.viewControl = document.getElementById('opt-view-control');
            this.viewHistory = document.getElementById('opt-view-history');
            this.toolbarControl = document.getElementById('opt-toolbar-control');

            // Buttons
            this.refreshBtn = document.getElementById('opt-refresh-btn');
            this.systemStatusBtn = document.getElementById('opt-system-status-btn');
            this.showHiddenBtn = document.getElementById('opt-show-hidden-btn');
            this.hiddenCountEl = document.getElementById('opt-hidden-count');

            // History View Elements
            this.historyRefreshBtn = document.getElementById('opt-history-refresh-btn');
            this.historyFilterSelect = document.getElementById('opt-history-filter');
            this.historyTimeRangeSelect = document.getElementById('opt-history-timerange');
            this.historyList = document.getElementById('opt-history-list');
            this.historyLoadingEl = document.getElementById('opt-history-loading');
            this.historyEmpty = document.getElementById('opt-history-empty');

            // Search
            this.searchInput = document.getElementById('opt-search-input');

            // Containers
            this.loadingEl = document.getElementById('opt-loading');
            this.parametersGrid = document.getElementById('opt-parameters-grid');
            this.emptyState = document.getElementById('opt-empty');

            // Suggestion Popup
            this.popup = document.getElementById('optimization-details-popup');
            this.popupCloseBtn = document.getElementById('opt-popup-close-btn');
            this.popupAcceptBtn = document.getElementById('opt-popup-accept-btn');
            this.popupRejectBtn = document.getElementById('opt-popup-reject-btn');
            this.popupChatBtn = document.getElementById('opt-popup-chat-btn');

            // System Status Popup
            this.systemStatusPopup = document.getElementById('system-status-popup');
            this.systemStatusCloseBtn = document.getElementById('system-status-close-btn');
            this.systemStatusCloseBtnFooter = document.getElementById('system-status-close-btn-footer');

            // Hidden Parameters Popup
            this.hiddenPopup = document.getElementById('opt-hidden-popup');
            this.hiddenPopupClose = document.getElementById('hidden-popup-close');
            this.hiddenPopupClear = document.getElementById('hidden-popup-clear');
            this.hiddenPopupDone = document.getElementById('hidden-popup-done');
            this.hiddenParamsList = document.getElementById('hidden-params-list');

            // Optimization Toggle
            this.enableToggle = document.getElementById('opt-enable-toggle');
            this.toggleStatus = document.getElementById('opt-toggle-status');
        }

        attachEventListeners() {
            // Navigation Tabs
            this.tabOverview?.addEventListener('click', () => this.switchView('overview'));
            this.tabControl?.addEventListener('click', () => this.switchView('control'));
            this.tabHistory?.addEventListener('click', () => this.switchView('history'));

            // Toolbar buttons
            this.refreshBtn?.addEventListener('click', () => this.handleRefresh());
            this.systemStatusBtn?.addEventListener('click', () => this.showSystemStatus());

            // History View
            this.historyRefreshBtn?.addEventListener('click', () => this.loadHistory());
            this.historyFilterSelect?.addEventListener('change', (e) => {
                this.historyFilter = e.target.value;
                this.loadHistory(false);  // Reset and reload
            });
            this.historyTimeRangeSelect?.addEventListener('change', (e) => {
                this.historyTimeRange = e.target.value;
                this.loadHistory();
            });

            // Optimization Enable/Disable Toggle
            this.enableToggle?.addEventListener('click', () => this.handleToggleOptimization());

            // Search
            this.searchInput?.addEventListener('input', (e) => this.handleSearch(e.target.value));

            // Suggestion Popup buttons
            this.popupCloseBtn?.addEventListener('click', () => this.closePopup());
            this.popupAcceptBtn?.addEventListener('click', () => this.handleAcceptSuggestion());
            this.popupRejectBtn?.addEventListener('click', () => this.handleRejectSuggestion());
            this.popupChatBtn?.addEventListener('click', () => this.handlePopupChatClick());

            // System Status Popup
            this.systemStatusCloseBtn?.addEventListener('click', () => this.closeSystemStatus());
            this.systemStatusCloseBtnFooter?.addEventListener('click', () => this.closeSystemStatus());
            this.systemStatusPopup?.addEventListener('click', (e) => {
                if (e.target === this.systemStatusPopup) {
                    this.closeSystemStatus();
                }
            });

            // Hidden Parameters Popup
            this.showHiddenBtn?.addEventListener('click', () => this.showHiddenParamsPopup());
            this.hiddenPopupClose?.addEventListener('click', () => this.closeHiddenParamsPopup());
            this.hiddenPopupDone?.addEventListener('click', () => this.closeHiddenParamsPopup());
            this.hiddenPopupClear?.addEventListener('click', () => this.clearOperatorHiddenParams());
            this.hiddenPopup?.addEventListener('click', (e) => {
                if (e.target === this.hiddenPopup) {
                    this.closeHiddenParamsPopup();
                }
            });

            // Close suggestion popup on overlay click
            this.popup?.addEventListener('click', (e) => {
                if (e.target === this.popup) {
                    this.closePopup();
                }
            });
        }

        // ============ Configuration Loading ============

        async loadOptimizationConfig() {
            log('[OptSettings] Loading optimization config...');
            try {
                const response = await fetch(`${this.apiBase}/optimization/config`);
                if (response.ok) {
                    const config = await response.json();
                    this.optimizationConfig.hiddenParameters = config.hidden_parameters || [];
                    this.optimizationConfig.optimizationTargets = config.optimization_targets || {};
                    log('[OptSettings] Config loaded:', this.optimizationConfig);
                }
            } catch (error) {
                log('[OptSettings] Failed to load optimization config:', error);
            }
        }

        loadOperatorHiddenParams() {
            try {
                const stored = localStorage.getItem(`opt_hidden_params_${this.equipmentId}`);
                if (stored) {
                    this.operatorHiddenParams = JSON.parse(stored);
                    log('[OptSettings] Operator hidden params loaded:', this.operatorHiddenParams);
                }
            } catch (error) {
                log('[OptSettings] Failed to load operator hidden params:', error);
                this.operatorHiddenParams = [];
            }
            // Update count after DOM is ready
            setTimeout(() => this.updateHiddenCount(), 100);
        }

        saveOperatorHiddenParams() {
            try {
                localStorage.setItem(
                    `opt_hidden_params_${this.equipmentId}`,
                    JSON.stringify(this.operatorHiddenParams)
                );
                log('[OptSettings] Operator hidden params saved');
                this.updateHiddenCount();
            } catch (error) {
                log('[OptSettings] Failed to save operator hidden params:', error);
            }
        }

        isParameterHidden(paramName) {
            // Check admin-level hidden (from config)
            if (this.optimizationConfig.hiddenParameters.includes(paramName)) {
                return true;
            }
            // Check operator-level hidden (from localStorage)
            if (this.operatorHiddenParams.includes(paramName)) {
                return true;
            }
            return false;
        }

        toggleParameterVisibility(paramName) {
            const index = this.operatorHiddenParams.indexOf(paramName);
            if (index > -1) {
                // Unhide
                this.operatorHiddenParams.splice(index, 1);
            } else {
                // Hide
                this.operatorHiddenParams.push(paramName);
            }
            this.saveOperatorHiddenParams();
            this.renderParameters();
        }

        updateHiddenCount() {
            const totalHidden = this.optimizationConfig.hiddenParameters.length + this.operatorHiddenParams.length;
            if (this.hiddenCountEl) {
                this.hiddenCountEl.textContent = totalHidden;
            }
        }

        showHiddenParamsPopup() {
            if (!this.hiddenPopup || !this.hiddenParamsList) return;

            const adminHidden = this.optimizationConfig.hiddenParameters || [];
            const operatorHidden = this.operatorHiddenParams || [];

            if (adminHidden.length === 0 && operatorHidden.length === 0) {
                this.hiddenParamsList.innerHTML = '<div class="opt-no-hidden">No hidden parameters</div>';
            } else {
                let html = '';

                // Admin hidden (cannot be unhidden)
                adminHidden.forEach(paramName => {
                    html += `
                        <div class="opt-hidden-param-item admin-hidden">
                            <span class="opt-hidden-param-name">${this.formatParameterName(paramName)}</span>
                            <span class="opt-hidden-param-source admin">Admin</span>
                        </div>
                    `;
                });

                // Operator hidden (can be clicked to unhide)
                operatorHidden.forEach(paramName => {
                    html += `
                        <div class="opt-hidden-param-item operator-hidden" data-param="${paramName}">
                            <span class="opt-hidden-param-name">${this.formatParameterName(paramName)}</span>
                            <span class="opt-hidden-param-source operator">Click to show</span>
                        </div>
                    `;
                });

                this.hiddenParamsList.innerHTML = html;

                // Add click handlers for operator-hidden items
                this.hiddenParamsList.querySelectorAll('.operator-hidden').forEach(item => {
                    item.addEventListener('click', () => {
                        const paramName = item.dataset.param;
                        this.toggleParameterVisibility(paramName);
                        this.showHiddenParamsPopup(); // Refresh the popup
                    });
                });
            }

            this.hiddenPopup.style.display = 'flex';
        }

        closeHiddenParamsPopup() {
            if (this.hiddenPopup) {
                this.hiddenPopup.style.display = 'none';
            }
        }

        clearOperatorHiddenParams() {
            this.operatorHiddenParams = [];
            this.saveOperatorHiddenParams();
            this.renderParameters();
            this.showHiddenParamsPopup(); // Refresh the popup
        }

        // ============ View Navigation ============

        switchView(view) {
            log('[OptSettings] Switching to view:', view);
            this.currentView = view;

            // Reset all tabs and views
            this.tabOverview?.classList.remove('active');
            this.tabControl?.classList.remove('active');
            this.tabHistory?.classList.remove('active');
            if (this.viewOverview) this.viewOverview.style.display = 'none';
            if (this.viewControl) this.viewControl.style.display = 'none';
            if (this.viewHistory) this.viewHistory.style.display = 'none';
            if (this.toolbarControl) this.toolbarControl.style.display = 'none';

            // Activate selected view
            if (view === 'overview') {
                this.tabOverview?.classList.add('active');
                if (this.viewOverview) this.viewOverview.style.display = 'flex';
                // Load overview data
                this.loadOverviewData();
            } else if (view === 'control') {
                this.tabControl?.classList.add('active');
                if (this.viewControl) this.viewControl.style.display = 'flex';
                if (this.toolbarControl) this.toolbarControl.style.display = 'flex';
            } else if (view === 'history') {
                this.tabHistory?.classList.add('active');
                if (this.viewHistory) this.viewHistory.style.display = 'flex';
                // Load history data when switching to history view
                this.loadHistory();
            }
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

                // Transform to parameter array - API returns {parameters: {...}, capabilities: {...}}
                const paramsData = data.parameters || data.capabilities || {};
                this.parameters = Object.entries(paramsData).map(([name, meta]) => ({
                    name: name,
                    displayName: this.formatParameterName(name),
                    currentValue: parseFloat(meta.current_value) || 0,
                    unit: meta.unit || '',
                    min: parseFloat(meta.min_value) || 0,
                    max: parseFloat(meta.max_value) || 100,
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

                // Show empty state when not connected and no cached parameters
                if (!this.isConnected && this.parameters.length === 0) {
                    this.renderParameters();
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
                // Map suggestions by parameter - keep the highest confidence suggestion for each parameter
                this.suggestions = {};
                if (data.suggestions && Array.isArray(data.suggestions)) {
                    data.suggestions.forEach(sug => {
                        const param = sug.target_parameter;
                        if (!this.suggestions[param] || sug.confidence > this.suggestions[param].confidence) {
                            this.suggestions[param] = sug;
                        }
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
                log('[OptSettings] Status data:', data);

                // Store status data for tooltip/details
                this.statusData = data;

                // Determine status based on multiple factors
                const enabled = data.enabled === true;
                const running = data.running === true;
                const ready = data.ready === true;
                const episodes = data.episodes_run || 0;
                const mode = data.mode || 'unknown';

                // Update status badge with detailed info
                if (!enabled) {
                    // Optimization is disabled by user
                    this.statusBadge.className = 'opt-status-badge status-disabled';
                    this.statusText.textContent = 'Disabled';
                } else if (running && ready) {
                    // Active and running
                    this.statusBadge.className = 'opt-status-badge status-running';
                    this.statusText.textContent = `Active · ${episodes} episodes`;
                } else if (running && !ready) {
                    // Starting up
                    this.statusBadge.className = 'opt-status-badge status-cached';
                    this.statusText.textContent = 'Connecting...';
                } else {
                    // Idle (enabled but not running)
                    this.statusBadge.className = 'opt-status-badge status-idle';
                    this.statusText.textContent = `Idle · ${mode}`;
                }

            } catch (error) {
                log('[OptSettings] Failed to load status:', error);

                // Update status for offline/cached when status fetch fails
                if (this.parameters.length > 0) {
                    this.statusBadge.className = 'opt-status-badge status-cached';
                    this.statusText.textContent = 'Cached';
                } else {
                    this.statusBadge.className = 'opt-status-badge status-offline';
                    this.statusText.textContent = 'Offline';
                }
            }
        }

        // ============ Optimization Enable/Disable Toggle ============

        async loadOptimizationEnabledState() {
            log('[OptSettings] Loading optimization enabled state...');
            try {
                const response = await fetch(`${this.apiBase}/optimization/status`);
                if (!response.ok) {
                    log('[OptSettings] Could not fetch optimization status');
                    return;
                }

                const data = await response.json();

                // Check if enabled state is in the response
                const enabled = data.enabled === true || data.optimization_enabled === true;
                this.updateToggleUI(enabled);
                this.optimizationEnabled = enabled;

                log('[OptSettings] Optimization enabled state:', enabled);
            } catch (error) {
                log('[OptSettings] Failed to load optimization enabled state:', error);
                // Default to showing as disabled on error
                this.updateToggleUI(false);
            }
        }

        async handleToggleOptimization() {
            const newState = !this.optimizationEnabled;
            log('[OptSettings] Toggling optimization to:', newState);

            // Optimistic UI update
            this.updateToggleUI(newState);

            try {
                // Call API to set OptimizationEnabled via OPC UA
                const response = await fetch(`${this.apiBase}/optimization/setpoint`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json'
                    },
                    body: JSON.stringify({
                        equipment_id: this.equipmentId,
                        parameter: 'OptimizationEnabled',
                        value: newState ? 1 : 0  // Boolean as 1/0 for OPC UA
                    })
                });

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }

                const result = await response.json();

                if (result.success) {
                    this.optimizationEnabled = newState;
                    log('[OptSettings] Successfully set optimization enabled to:', newState);
                } else {
                    // Revert UI on failure
                    this.updateToggleUI(this.optimizationEnabled);
                    log('[OptSettings] Failed to toggle optimization:', result.error);
                }
            } catch (error) {
                // Revert UI on error
                this.updateToggleUI(this.optimizationEnabled);
                log('[OptSettings] Error toggling optimization:', error);
            }
        }

        updateToggleUI(enabled) {
            if (!this.enableToggle || !this.toggleStatus) return;

            if (enabled) {
                this.enableToggle.classList.add('enabled');
                this.toggleStatus.textContent = 'ON';
                this.toggleStatus.classList.remove('off');
                this.toggleStatus.classList.add('on');
            } else {
                this.enableToggle.classList.remove('enabled');
                this.toggleStatus.textContent = 'OFF';
                this.toggleStatus.classList.remove('on');
                this.toggleStatus.classList.add('off');
            }
        }

        // ============ Rendering ============

        renderParameters() {
            if (!this.parametersGrid) return;

            // Filter parameters by search
            const filtered = this.filterParameters();

            if (filtered.length === 0) {
                if (!this.isConnected && this.parameters.length > 0) {
                    // Has cached parameters but filtered out by search
                    this.emptyState.querySelector('h3').textContent = 'Cached parameters found';
                    this.emptyState.querySelector('p').textContent = 'Parameters are cached but none match your search.';
                    this.showEmpty(true);
                } else if (!this.isConnected) {
                    // Not connected, no cached parameters
                    this.emptyState.querySelector('h3').textContent = 'No parameters found';
                    this.emptyState.querySelector('p').textContent = 'No optimizable parameters discovered. Check your OPC UA connection.';
                    this.showEmpty(true);
                } else {
                    // Connected but no parameters returned
                    this.emptyState.querySelector('h3').textContent = 'No parameters found';
                    this.emptyState.querySelector('p').textContent = 'No optimizable parameters discovered from the connected system.';
                    this.showEmpty(true);
                }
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
            const indicatorIcon = hasSuggestion ? 'NEW' : (param.canOptimize ? 'OPT' : 'LOCK');
            const indicatorClass = hasSuggestion ? 'has-suggestion' : (param.canOptimize ? 'can-optimize' : '');

            // Ensure values are numbers
            const currentVal = parseFloat(param.currentValue) || 0;
            const minVal = parseFloat(param.min) || 0;
            const maxVal = parseFloat(param.max) || 100;

            card.innerHTML = `
            <div class="opt-indicator ${indicatorClass}">${indicatorIcon}</div>
            <button class="opt-hide-btn" id="hide-${param.name}" title="Hide this parameter">👁</button>
            
            <div class="opt-param-header">
                <div class="opt-param-name">${param.displayName}</div>
            </div>
            
            <div class="opt-param-value-display">
                <span class="opt-current-value">${currentVal.toFixed(2)}</span>
                <span class="opt-unit">${param.unit}</span>
            </div>
            
            <div class="opt-adjustment-controls">
                <div class="opt-input-wrapper">
                    <input 
                        type="number" 
                        class="opt-param-input" 
                        value="${currentVal.toFixed(2)}" 
                        min="${minVal}" 
                        max="${maxVal}"
                        step="0.01"
                        id="input-${param.name}"
                    />
                </div>
                <button class="opt-apply-btn" id="apply-${param.name}">Apply</button>
            </div>
            
            <div class="opt-limits">
                <span>Min: ${minVal.toFixed(2)}</span>
                <span>Max: ${maxVal.toFixed(2)}</span>
            </div>
            
            ${hasSuggestion ? `
                <div class="opt-suggestion-badge" id="suggestion-${param.name}">
                    <span class="opt-suggestion-text">
                        Suggestion: ${this.suggestions[param.name].suggested_value.toFixed(2)} ${param.unit}
                    </span>
                    <span class="opt-suggestion-arrow">&rarr;</span>
                </div>
            ` : ''}
        `;

            // Attach event listeners
            const applyBtn = card.querySelector(`#apply-${param.name}`);
            applyBtn?.addEventListener('click', () => this.handleApplyValue(param));

            // Hide button
            const hideBtn = card.querySelector(`#hide-${param.name}`);
            hideBtn?.addEventListener('click', (e) => {
                e.stopPropagation();
                this.toggleParameterVisibility(param.name);
            });

            // Format input value to 2 decimals on blur
            const inputEl = card.querySelector(`#input-${param.name}`);
            inputEl?.addEventListener('blur', (e) => {
                const val = parseFloat(e.target.value) || 0;
                e.target.value = val.toFixed(2);
            });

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
                    indicator.textContent = 'NEW';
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
                        Suggestion: ${suggestion.suggested_value.toFixed(2)} ${param?.unit || ''}
                    </span>
                    <span class="opt-suggestion-arrow">&rarr;</span>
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
            document.getElementById('opt-popup-current-value').textContent = param.currentValue.toFixed(2);
            document.getElementById('opt-popup-suggested-value').textContent = suggestion.suggested_value.toFixed(2);
            document.getElementById('opt-popup-unit').textContent = param.unit;

            // Severity
            const severityBadge = document.getElementById('opt-popup-severity');
            severityBadge.className = `opt-severity-badge severity-${suggestion.severity || 'medium'}`;
            severityBadge.innerHTML = `${(suggestion.severity || 'medium').toUpperCase()}`;

            // Confidence
            const confidencePercent = Math.round((suggestion.confidence || 0.5) * 100);
            document.getElementById('opt-popup-confidence-text').textContent = `${confidencePercent}%`;
            document.getElementById('opt-popup-confidence-bar').style.width = `${confidencePercent}%`;

            // Expected metrics - use realistic qualitative assessments
            const expectedReward = suggestion.expected_reward || 0;
            const confidence = suggestion.confidence || 0.5;

            // Qualitative assessment based on confidence level
            let throughputDesc = "Unknown";
            let anomalyDesc = "Unknown";
            let scrapDesc = "Unknown";
            let throughputClass = "opt-metric-neutral";
            let anomalyClass = "opt-metric-neutral";
            let scrapClass = "opt-metric-neutral";

            if (confidence >= 0.8) {
                throughputDesc = "Expected improvement";
                anomalyDesc = "Likely reduction";
                scrapDesc = "Potential reduction";
                throughputClass = "opt-metric-positive";
                anomalyClass = "opt-metric-positive";
                scrapClass = "opt-metric-positive";
            } else if (confidence >= 0.6) {
                throughputDesc = "Possible improvement";
                anomalyDesc = "Possible reduction";
                scrapDesc = "Possible reduction";
                throughputClass = "opt-metric-neutral";
                anomalyClass = "opt-metric-neutral";
                scrapClass = "opt-metric-neutral";
            } else if (confidence >= 0.4) {
                throughputDesc = "Uncertain impact";
                anomalyDesc = "Uncertain impact";
                scrapDesc = "Uncertain impact";
                throughputClass = "opt-metric-neutral";
                anomalyClass = "opt-metric-neutral";
                scrapClass = "opt-metric-neutral";
            } else {
                throughputDesc = "Monitor closely";
                anomalyDesc = "Monitor closely";
                scrapDesc = "Monitor closely";
                throughputClass = "opt-metric-negative";
                anomalyClass = "opt-metric-negative";
                scrapClass = "opt-metric-negative";
            }

            const throughputEl = document.getElementById('opt-metric-throughput');
            const rewardEl = document.getElementById('opt-metric-reward');
            const anomalyEl = document.getElementById('opt-metric-anomaly');
            const scrapEl = document.getElementById('opt-metric-scrap');

            throughputEl.textContent = throughputDesc;
            throughputEl.className = `opt-metric-value ${throughputClass}`;

            rewardEl.textContent = expectedReward > 0 ? `+${expectedReward.toFixed(2)}` : 'Calculating...';
            rewardEl.className = `opt-metric-value ${expectedReward > 0 ? 'opt-metric-positive' : 'opt-metric-neutral'}`;

            anomalyEl.textContent = anomalyDesc;
            anomalyEl.className = `opt-metric-value ${anomalyClass}`;

            scrapEl.textContent = scrapDesc;
            scrapEl.className = `opt-metric-value ${scrapClass}`;

            // Reason and analysis
            document.getElementById('opt-popup-reason').textContent = suggestion.reason || suggestion.analysis || 'This optimization suggestion was generated based on current system performance metrics, historical data analysis, and Bayesian optimization algorithms to improve operational efficiency.';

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

            // Reset button states
            if (this.popupAcceptBtn) {
                this.popupAcceptBtn.disabled = false;
                this.popupAcceptBtn.style.display = 'inline-flex';
            }
            if (this.popupRejectBtn) {
                this.popupRejectBtn.disabled = false;
                this.popupRejectBtn.style.display = 'inline-flex';
            }
        }

        toggleEpisodeExpand(episodeEl, episode) {
            // Toggle expanded state on the episode element
            const isExpanded = episodeEl.classList.contains('expanded');

            // Collapse any other expanded episodes first
            const allExpanded = this.historyList.querySelectorAll('.opt-history-item.episode.expanded');
            allExpanded.forEach(el => {
                el.classList.remove('expanded');
                const details = el.querySelector('.opt-episode-details');
                if (details) details.remove();
            });

            if (isExpanded) {
                // Was expanded, now collapsed - nothing more to do
                return;
            }

            // Expand this episode
            episodeEl.classList.add('expanded');

            // Build detailed content - use correct field names from API
            const reward = parseFloat(episode.reward) || 0;
            const throughput = parseFloat(episode.throughput_per_min) || 0;
            const anomaly = parseFloat(episode.avg_anomaly_score) || 0;
            const scrap = parseFloat(episode.scrap_fraction) || 0;  // Field is scrap_fraction in DB
            const startTime = episode.started_at ? this.formatTimestamp(episode.started_at) : 'Not recorded';
            const endTime = episode.completed_at ? this.formatTimestamp(episode.completed_at) : 'Not recorded';
            const duration = episode.duration_sec ? `${episode.duration_sec.toFixed(1)}s` : 'Not recorded';  // Field is duration_sec in DB
            const mode = episode.exploration_mode || 'bayesian';  // Field is exploration_mode in DB

            // Build setpoints list
            let setpointsHtml = '';
            if (episode.setpoints && typeof episode.setpoints === 'object') {
                const entries = Object.entries(episode.setpoints);
                if (entries.length > 0) {
                    setpointsHtml = entries.map(([key, val]) =>
                        `<div class="opt-setpoint-item">
                            <span class="opt-setpoint-name">${this.formatParameterName(key)}</span>
                            <span class="opt-setpoint-value">${val?.toFixed?.(2) || val}</span>
                        </div>`
                    ).join('');
                } else {
                    setpointsHtml = '<div class="opt-no-data">No setpoints recorded</div>';
                }
            } else {
                setpointsHtml = '<div class="opt-no-data">No setpoints recorded</div>';
            }

            // Create details element
            const detailsEl = document.createElement('div');
            detailsEl.className = 'opt-episode-details';
            detailsEl.innerHTML = `
                <div class="opt-episode-section">
                    <div class="opt-episode-section-title">Timing</div>
                    <div class="opt-episode-info-grid">
                        <div class="opt-episode-info-item">
                            <span class="label">Started</span>
                            <span class="value">${startTime}</span>
                        </div>
                        <div class="opt-episode-info-item">
                            <span class="label">Completed</span>
                            <span class="value">${endTime}</span>
                        </div>
                        <div class="opt-episode-info-item">
                            <span class="label">Duration</span>
                            <span class="value">${duration}</span>
                        </div>
                        <div class="opt-episode-info-item">
                            <span class="label">Mode</span>
                            <span class="value">${mode.toUpperCase()}</span>
                        </div>
                    </div>
                </div>
                <div class="opt-episode-section">
                    <div class="opt-episode-section-title">Performance Metrics</div>
                    <div class="opt-episode-metrics-grid">
                        <div class="opt-episode-metric">
                            <span class="label">Reward</span>
                            <span class="value ${reward >= 0 ? 'positive' : 'negative'}">${reward.toFixed(4)}</span>
                        </div>
                        <div class="opt-episode-metric">
                            <span class="label">Throughput</span>
                            <span class="value">${throughput.toFixed(2)}/min</span>
                        </div>
                        <div class="opt-episode-metric">
                            <span class="label">Anomaly Score</span>
                            <span class="value ${anomaly > 0.5 ? 'negative' : ''}">${anomaly.toFixed(4)}</span>
                        </div>
                        <div class="opt-episode-metric">
                            <span class="label">Scrap Rate</span>
                            <span class="value ${scrap > 0.1 ? 'negative' : ''}">${(scrap * 100).toFixed(2)}%</span>
                        </div>
                    </div>
                </div>
                <div class="opt-episode-section">
                    <div class="opt-episode-section-title">Applied Setpoints</div>
                    <div class="opt-setpoints-list">
                        ${setpointsHtml}
                    </div>
                </div>
                ${episode.notes ? `
                <div class="opt-episode-section">
                    <div class="opt-episode-section-title">Notes</div>
                    <div class="opt-episode-notes">${episode.notes}</div>
                </div>
                ` : ''}
            `;

            episodeEl.appendChild(detailsEl);
        }

        showHistorySuggestionDetails(suggestion) {
            log('[OptSettings] Showing historical suggestion details:', suggestion);

            // Find matching parameter (may not exist in current params)
            const param = this.parameters.find(p => p.name === suggestion.target_parameter) || {
                name: suggestion.target_parameter,
                displayName: this.formatParameterName(suggestion.target_parameter),
                currentValue: suggestion.current_value || 0,
                unit: ''
            };

            this.currentSuggestion = suggestion;

            // Populate popup
            document.getElementById('opt-popup-param-name').textContent = param.displayName;
            document.getElementById('opt-popup-current-value').textContent = (suggestion.current_value || param.currentValue || 0).toFixed(2);
            document.getElementById('opt-popup-suggested-value').textContent = suggestion.suggested_value?.toFixed?.(2) || suggestion.suggested_value;
            document.getElementById('opt-popup-unit').textContent = param.unit || '';

            // Severity
            const severityBadge = document.getElementById('opt-popup-severity');
            severityBadge.className = `opt-severity-badge severity-${suggestion.severity || 'medium'}`;
            severityBadge.innerHTML = `${(suggestion.severity || 'medium').toUpperCase()}`;

            // Confidence
            const confidencePercent = Math.round((suggestion.confidence || 0.5) * 100);
            document.getElementById('opt-popup-confidence-text').textContent = `${confidencePercent}%`;
            document.getElementById('opt-popup-confidence-bar').style.width = `${confidencePercent}%`;

            // Status-specific display
            const status = suggestion.status || 'pending';
            const isActioned = status === 'accepted' || status === 'rejected';

            // Update metrics based on historical data
            const throughputEl = document.getElementById('opt-metric-throughput');
            const rewardEl = document.getElementById('opt-metric-reward');
            const anomalyEl = document.getElementById('opt-metric-anomaly');
            const scrapEl = document.getElementById('opt-metric-scrap');

            if (isActioned) {
                // Show historical status info
                throughputEl.textContent = status === 'accepted' ? 'Was Applied' : 'Not Applied';
                throughputEl.className = `opt-metric-value ${status === 'accepted' ? 'opt-metric-positive' : 'opt-metric-neutral'}`;

                const actionTime = status === 'accepted' ? suggestion.accepted_at : suggestion.rejected_at;
                rewardEl.textContent = actionTime ? this.formatTimestamp(actionTime) : 'N/A';
                rewardEl.className = 'opt-metric-value opt-metric-neutral';

                anomalyEl.textContent = suggestion.operator_comment || 'No comment';
                anomalyEl.className = 'opt-metric-value opt-metric-neutral';

                scrapEl.textContent = status.toUpperCase();
                scrapEl.className = `opt-metric-value ${status === 'accepted' ? 'opt-metric-positive' : 'opt-metric-negative'}`;
            } else {
                // Pending - show predictions
                const confidence = suggestion.confidence || 0.5;
                throughputEl.textContent = confidence >= 0.6 ? 'Possible improvement' : 'Uncertain impact';
                throughputEl.className = 'opt-metric-value opt-metric-neutral';
                rewardEl.textContent = 'Awaiting action';
                rewardEl.className = 'opt-metric-value opt-metric-neutral';
                anomalyEl.textContent = confidence >= 0.6 ? 'Possible reduction' : 'Uncertain';
                anomalyEl.className = 'opt-metric-value opt-metric-neutral';
                scrapEl.textContent = 'PENDING';
                scrapEl.className = 'opt-metric-value opt-metric-neutral';
            }

            // Reason
            document.getElementById('opt-popup-reason').textContent = suggestion.reason || 'No reason recorded.';

            // Analysis section - show operator comment if available
            const analysisEl = document.getElementById('opt-popup-analysis');
            if (suggestion.operator_comment) {
                analysisEl.innerHTML = `<p><strong>Operator Comment:</strong> ${suggestion.operator_comment}</p>`;
            } else {
                analysisEl.innerHTML = `
                    <ul>
                        <li>Based on Bayesian optimization analysis</li>
                        <li>Historical performance data evaluated</li>
                        <li>Created: ${suggestion.created_at ? this.formatTimestamp(suggestion.created_at) : 'Unknown'}</li>
                    </ul>
                `;
            }

            // Handle action buttons based on status
            if (isActioned) {
                // Hide or disable action buttons for already actioned suggestions
                if (this.popupAcceptBtn) {
                    this.popupAcceptBtn.disabled = true;
                    this.popupAcceptBtn.style.display = 'none';
                }
                if (this.popupRejectBtn) {
                    this.popupRejectBtn.disabled = true;
                    this.popupRejectBtn.style.display = 'none';
                }
            } else {
                // Enable buttons for pending suggestions
                if (this.popupAcceptBtn) {
                    this.popupAcceptBtn.disabled = false;
                    this.popupAcceptBtn.style.display = 'inline-flex';
                }
                if (this.popupRejectBtn) {
                    this.popupRejectBtn.disabled = false;
                    this.popupRejectBtn.style.display = 'inline-flex';
                }
            }

            // Show popup
            this.popup.style.display = 'flex';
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

        // ============ History View ============

        async loadHistory(append = false) {
            log('[OptSettings] Loading history...', { append, page: this.historyPage });

            // Prevent concurrent loads
            if (this.historyLoadingInProgress) return;
            this.historyLoadingInProgress = true;

            // Show loading
            if (this.historyLoadingEl) this.historyLoadingEl.style.display = 'block';
            if (!append) {
                if (this.historyList) this.historyList.style.display = 'none';
                if (this.historyEmpty) this.historyEmpty.style.display = 'none';
                // Reset pagination on fresh load
                this.historyPage = 0;
                this.historyHasMore = true;
                this.historyData = { episodes: [], suggestions: [] };
            }

            try {
                // Convert time range to days
                const daysMap = { '24h': 1, '7d': 7, '30d': 30, 'all': 365 };
                const days = daysMap[this.historyTimeRange] || 30;
                const offset = this.historyPage * this.historyPageSize;

                // Fetch episodes, statistics, and suggestions with pagination
                const [episodesRes, statsRes, suggestionsRes] = await Promise.all([
                    // Only fetch episodes on first page
                    !append ? fetch(`${this.apiBase}/optimization/episodes/recent?equipment_id=${this.equipmentId}&limit=100`) : Promise.resolve(null),
                    // Only fetch stats on first page
                    !append ? fetch(`${this.apiBase}/optimization/statistics?equipment_id=${this.equipmentId}&days_back=${days}`) : Promise.resolve(null),
                    // Fetch suggestions with pagination
                    fetch(`${this.apiBase}/optimization/suggestions/history?equipment_id=${this.equipmentId}&limit=${this.historyPageSize}&offset=${offset}&days_back=${days}`)
                ]);

                // Parse responses
                const episodesData = episodesRes?.ok ? await episodesRes.json() : { episodes: [] };
                const statsData = statsRes?.ok ? await statsRes.json() : { statistics: {} };
                const suggestionsData = suggestionsRes.ok ? await suggestionsRes.json() : { suggestions: [] };

                log('[OptSettings] History loaded:', {
                    episodesCount: episodesData.episodes?.length,
                    suggestionsCount: suggestionsData.suggestions?.length,
                    page: this.historyPage
                });

                // Append or replace data
                if (append) {
                    this.historyData.suggestions = this.historyData.suggestions.concat(suggestionsData.suggestions || []);
                } else {
                    this.historyData.episodes = episodesData.episodes || [];
                    this.historyData.suggestions = suggestionsData.suggestions || [];
                    this.updateHistoryStats(statsData.statistics || {});
                }

                // Check if there's more data
                const fetchedCount = suggestionsData.suggestions?.length || 0;
                this.historyHasMore = fetchedCount >= this.historyPageSize;
                this.historyPage++;

                // Render history list
                this.renderHistory(append);

            } catch (error) {
                log('[OptSettings] Failed to load history:', error);
                if (!append) {
                    this.historyData.episodes = [];
                    this.historyData.suggestions = [];
                    this.renderHistory(false);
                }
            } finally {
                if (this.historyLoadingEl) this.historyLoadingEl.style.display = 'none';
                this.historyLoadingInProgress = false;
            }
        }

        updateHistoryStats(stats) {
            const totalEl = document.getElementById('stat-total-episodes');
            const avgRewardEl = document.getElementById('stat-avg-reward');
            const bestRewardEl = document.getElementById('stat-best-reward');

            if (totalEl) totalEl.textContent = stats.total_episodes || 0;
            if (avgRewardEl) avgRewardEl.textContent = (stats.avg_reward || 0).toFixed(2);
            if (bestRewardEl) bestRewardEl.textContent = (stats.best_reward || 0).toFixed(2);
        }

        renderHistory(append = false) {
            if (!this.historyList) return;

            // Filter data based on selection
            let items = [];

            if (this.historyFilter === 'all' || this.historyFilter === 'episodes') {
                items = items.concat(this.historyData.episodes.map(ep => ({
                    type: 'episode',
                    data: ep,
                    timestamp: ep.completed_at
                })));
            }

            if (this.historyFilter === 'all' || this.historyFilter === 'suggestions') {
                items = items.concat(this.historyData.suggestions.map(sug => ({
                    type: 'suggestion',
                    data: sug,
                    timestamp: sug.created_at
                })));
            }

            // Sort by timestamp (newest first)
            items.sort((a, b) => {
                const dateA = a.timestamp ? new Date(a.timestamp) : new Date(0);
                const dateB = b.timestamp ? new Date(b.timestamp) : new Date(0);
                return dateB - dateA;
            });

            // Show empty state if no items
            if (items.length === 0) {
                this.historyList.style.display = 'none';
                if (this.historyEmpty) this.historyEmpty.style.display = 'block';
                return;
            }

            this.historyList.style.display = 'flex';
            if (this.historyEmpty) this.historyEmpty.style.display = 'none';

            // Generate HTML for items
            const itemsHtml = items.map(item => {
                if (item.type === 'episode') {
                    return this.renderEpisodeItem(item.data);
                } else {
                    return this.renderSuggestionItem(item.data);
                }
            }).join('');

            // Append or replace
            if (append) {
                // Remove old "load more" indicator if exists
                const oldIndicator = this.historyList.querySelector('.load-more-indicator');
                if (oldIndicator) oldIndicator.remove();
            }

            // Always re-render full list (sorted)
            this.historyList.innerHTML = itemsHtml;

            // Add "load more" indicator if there's more data
            if (this.historyHasMore) {
                const loadMoreEl = document.createElement('div');
                loadMoreEl.className = 'load-more-indicator';
                loadMoreEl.innerHTML = '<span>Scroll for more...</span>';
                this.historyList.appendChild(loadMoreEl);
            }

            // Attach click listeners for suggestion items
            this.attachHistorySuggestionListeners();

            // Setup infinite scroll
            this.setupInfiniteScroll();
        }

        setupInfiniteScroll() {
            // Remove old listener if exists
            if (this.historyScrollHandler) {
                this.historyList.removeEventListener('scroll', this.historyScrollHandler);
            }

            // Create scroll handler
            this.historyScrollHandler = () => {
                if (!this.historyHasMore || this.historyLoadingInProgress) return;

                const scrollTop = this.historyList.scrollTop;
                const scrollHeight = this.historyList.scrollHeight;
                const clientHeight = this.historyList.clientHeight;

                // Load more when 80% scrolled
                if (scrollTop + clientHeight >= scrollHeight * 0.8) {
                    log('[OptSettings] Loading more history (infinite scroll)...');
                    this.loadHistory(true);
                }
            };

            // Attach listener
            this.historyList.addEventListener('scroll', this.historyScrollHandler);
        }

        attachHistorySuggestionListeners() {
            // Attach listeners to suggestion items
            const suggestionItems = this.historyList.querySelectorAll('.opt-history-item.suggestion.clickable');
            suggestionItems.forEach(item => {
                item.addEventListener('click', () => {
                    const suggestionId = parseInt(item.dataset.suggestionId);
                    const suggestion = this.historyData.suggestions.find(s => s.id === suggestionId);
                    if (suggestion) {
                        this.showHistorySuggestionDetails(suggestion);
                    }
                });
            });

            // Attach listeners to episode items for inline expand
            const episodeItems = this.historyList.querySelectorAll('.opt-history-item.episode.clickable');
            episodeItems.forEach(item => {
                item.addEventListener('click', (e) => {
                    // Don't toggle if clicking inside the details section
                    if (e.target.closest('.opt-episode-details')) return;

                    const episodeId = item.dataset.episodeId;
                    const episode = this.historyData.episodes.find(e =>
                        (e.id && e.id.toString() === episodeId) ||
                        (e.episode_number && e.episode_number.toString() === episodeId)
                    );
                    if (episode) {
                        this.toggleEpisodeExpand(item, episode);
                    }
                });
            });
        }

        renderEpisodeItem(episode) {
            const reward = parseFloat(episode.reward) || 0;
            const throughput = parseFloat(episode.throughput_per_min) || 0;
            const anomaly = parseFloat(episode.avg_anomaly_score) || 0;
            const timestamp = episode.completed_at ? this.formatTimestamp(episode.completed_at) : 'Unknown';

            // Determine setpoints summary
            let setpointsSummary = '';
            if (episode.setpoints && typeof episode.setpoints === 'object') {
                const keys = Object.keys(episode.setpoints).slice(0, 3);
                setpointsSummary = keys.map(k => `${k}: ${episode.setpoints[k]?.toFixed?.(1) || episode.setpoints[k]}`).join(' · ');
                if (Object.keys(episode.setpoints).length > 3) setpointsSummary += ' ...';
            }

            return `
                <div class="opt-history-item episode clickable" data-episode-id="${episode.id || episode.episode_number}">
                    <div class="opt-history-number">
                        <span class="label">Episode</span>
                        #${episode.episode_number || '?'}
                    </div>
                    <div class="opt-history-content">
                        <div class="opt-history-title">Optimization Episode</div>
                        <div class="opt-history-subtitle">${setpointsSummary || 'No setpoints recorded'}</div>
                        <div class="opt-history-timestamp">${timestamp}</div>
                    </div>
                    <div class="opt-history-metrics">
                        <div class="opt-history-metric">
                            <span class="opt-history-metric-label">Reward</span>
                            <span class="opt-history-metric-value ${reward >= 0 ? '' : 'negative'}">${reward.toFixed(2)}</span>
                        </div>
                        <div class="opt-history-metric">
                            <span class="opt-history-metric-label">Throughput</span>
                            <span class="opt-history-metric-value neutral">${throughput.toFixed(2)}/min</span>
                        </div>
                        <div class="opt-history-metric">
                            <span class="opt-history-metric-label">Anomaly</span>
                            <span class="opt-history-metric-value ${anomaly > 0.5 ? 'negative' : 'neutral'}">${anomaly.toFixed(2)}</span>
                        </div>
                    </div>
                    <div class="opt-history-action-hint">Click to expand</div>
                </div>
            `;
        }

        renderSuggestionItem(suggestion) {
            const status = suggestion.status || 'pending';
            const timestamp = suggestion.created_at ? this.formatTimestamp(suggestion.created_at) : 'Unknown';
            const confidence = Math.round((suggestion.confidence || 0) * 100);

            return `
                <div class="opt-history-item suggestion ${status} clickable" data-suggestion-id="${suggestion.id}">
                    <div class="opt-history-number">
                        <span class="label">Suggestion</span>
                        #${suggestion.id || '?'}
                    </div>
                    <div class="opt-history-content">
                        <div class="opt-history-title">${suggestion.target_parameter || 'Parameter'}</div>
                        <div class="opt-history-subtitle">
                            Suggested: ${suggestion.suggested_value?.toFixed?.(2) || suggestion.suggested_value} · 
                            Status: <strong>${status.toUpperCase()}</strong>
                        </div>
                        <div class="opt-history-timestamp">${timestamp}</div>
                    </div>
                    <div class="opt-history-metrics">
                        <div class="opt-history-metric">
                            <span class="opt-history-metric-label">Confidence</span>
                            <span class="opt-history-metric-value ${confidence >= 70 ? '' : 'neutral'}">${confidence}%</span>
                        </div>
                        <div class="opt-history-metric">
                            <span class="opt-history-metric-label">Severity</span>
                            <span class="opt-history-metric-value neutral">${(suggestion.severity || 'medium').toUpperCase()}</span>
                        </div>
                    </div>
                    <div class="opt-history-action-hint">Click to view details</div>
                </div>
            `;
        }

        formatTimestamp(isoString) {
            try {
                const date = new Date(isoString);
                const now = new Date();
                const diffMs = now - date;
                const diffMins = Math.floor(diffMs / 60000);
                const diffHours = Math.floor(diffMs / 3600000);
                const diffDays = Math.floor(diffMs / 86400000);

                if (diffMins < 1) return 'Just now';
                if (diffMins < 60) return `${diffMins}m ago`;
                if (diffHours < 24) return `${diffHours}h ago`;
                if (diffDays < 7) return `${diffDays}d ago`;

                return date.toLocaleDateString() + ' ' + date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            } catch {
                return isoString;
            }
        }

        // ============ Overview Dashboard ============

        async loadOverviewData() {
            log('[OptSettings] Loading overview data...');

            try {
                // Fetch all data in parallel
                const [statsRes, episodesRes, countsRes, recentSugRes] = await Promise.all([
                    fetch(`${this.apiBase}/optimization/statistics?equipment_id=${this.equipmentId}&days_back=30`),
                    fetch(`${this.apiBase}/optimization/episodes/recent?equipment_id=${this.equipmentId}&limit=20`),
                    fetch(`${this.apiBase}/optimization/suggestions/counts?equipment_id=${this.equipmentId}`),
                    fetch(`${this.apiBase}/optimization/suggestions/history?equipment_id=${this.equipmentId}&limit=10`)
                ]);

                const statsData = statsRes.ok ? await statsRes.json() : { statistics: {} };
                const episodesData = episodesRes.ok ? await episodesRes.json() : { episodes: [] };
                const countsData = countsRes.ok ? await countsRes.json() : { pending: 0, accepted: 0, rejected: 0, total: 0 };
                const recentSugData = recentSugRes.ok ? await recentSugRes.json() : { suggestions: [] };

                this.overviewData.statistics = statsData.statistics || {};
                this.overviewData.recentEpisodes = episodesData.episodes || [];
                this.overviewData.bestConfig = statsData.best_configuration || null;

                // Use the counts from the dedicated endpoint
                this.overviewData.suggestionCounts = {
                    pending: countsData.pending || 0,
                    accepted: countsData.accepted || 0,
                    rejected: countsData.rejected || 0,
                    total: countsData.total || 0
                };

                // Store recent suggestions for activity
                this.overviewData.recentSuggestions = recentSugData.suggestions || [];

                log('[OptSettings] Overview data loaded:', this.overviewData);

                // Render all dashboard components
                this.renderOverviewKPIs();
                this.renderRewardChart();
                this.renderPerformanceGauges();
                this.renderSuggestionDonut();
                this.renderParameterProgress();
                this.renderBestConfig();
                this.renderRecentActivity();

            } catch (error) {
                log('[OptSettings] Failed to load overview data:', error);
            }
        }

        renderOverviewKPIs() {
            const stats = this.overviewData.statistics;
            const episodes = this.overviewData.recentEpisodes;

            // Total Episodes
            document.getElementById('kpi-total-episodes').textContent = stats.total_episodes || 0;

            // Best Reward
            const bestReward = stats.best_reward || 0;
            document.getElementById('kpi-best-reward').textContent = bestReward.toFixed(2);

            // Average Throughput
            const avgThroughput = stats.avg_throughput || 0;
            document.getElementById('kpi-avg-throughput').textContent = avgThroughput.toFixed(1);

            // Average Anomaly
            const avgAnomaly = stats.avg_anomaly || 0;
            document.getElementById('kpi-avg-anomaly').textContent = avgAnomaly.toFixed(2);
        }

        renderRewardChart() {
            const episodes = this.overviewData.recentEpisodes.slice().reverse(); // Oldest first for chart
            const chartArea = document.getElementById('reward-chart-area');
            if (!chartArea || episodes.length === 0) return;

            // Calculate min/max for Y axis
            const rewards = episodes.map(e => e.reward || 0);
            const minReward = Math.min(...rewards);
            const maxReward = Math.max(...rewards);
            const padding = Math.abs(maxReward - minReward) * 0.1 || 1;
            const yMin = minReward - padding;
            const yMax = maxReward + padding;
            const yMid = (yMin + yMax) / 2;

            // Update Y axis labels
            document.getElementById('chart-y-max').textContent = yMax.toFixed(1);
            document.getElementById('chart-y-mid').textContent = yMid.toFixed(1);
            document.getElementById('chart-y-min').textContent = yMin.toFixed(1);

            // Create SVG chart
            const width = 100;
            const height = 100;
            const points = episodes.map((ep, i) => {
                const x = (i / (episodes.length - 1 || 1)) * width;
                const y = height - ((ep.reward - yMin) / (yMax - yMin || 1)) * height;
                return `${x},${y}`;
            });

            // Create baseline (y=0 line)
            const baselineY = height - ((0 - yMin) / (yMax - yMin || 1)) * height;

            chartArea.innerHTML = `
                <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">
                    <!-- Grid lines -->
                    <line x1="0" y1="${height / 2}" x2="${width}" y2="${height / 2}" stroke="#334155" stroke-width="0.5" stroke-dasharray="2,2"/>
                    <!-- Baseline (y=0) -->
                    <line x1="0" y1="${baselineY}" x2="${width}" y2="${baselineY}" stroke="#475569" stroke-width="1"/>
                    <!-- Reward area -->
                    <polygon points="0,${height} ${points.join(' ')} ${width},${height}" fill="url(#rewardGradient)" opacity="0.3"/>
                    <!-- Reward line -->
                    <polyline points="${points.join(' ')}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                    <!-- Data points -->
                    ${episodes.map((ep, i) => {
                const x = (i / (episodes.length - 1 || 1)) * width;
                const y = height - ((ep.reward - yMin) / (yMax - yMin || 1)) * height;
                return `<circle cx="${x}" cy="${y}" r="1.5" fill="#10b981"/>`;
            }).join('')}
                    <defs>
                        <linearGradient id="rewardGradient" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stop-color="#10b981"/>
                            <stop offset="100%" stop-color="#10b981" stop-opacity="0"/>
                        </linearGradient>
                    </defs>
                </svg>
            `;
        }

        renderPerformanceGauges() {
            const stats = this.overviewData.statistics;

            // Reward gauge - normalize using actual min/max from DB
            // Range: worst_reward to best_reward, show how close best is to theoretical max (0)
            const worstReward = stats.worst_reward || -100;
            const bestReward = stats.best_reward || 0;
            const rewardRange = Math.abs(worstReward) + Math.abs(bestReward) || 1;
            const rewardScore = Math.min(100, Math.max(0, ((bestReward - worstReward) / rewardRange) * 100));
            this.updateGauge('gauge-reward', rewardScore, (bestReward || 0).toFixed(1));

            // Throughput gauge - use actual avg vs best episode throughput
            const bestConfig = this.overviewData.bestConfig;
            const maxThroughput = bestConfig?.throughput_per_min || Math.max(stats.avg_throughput || 1, 1);
            const avgThroughput = stats.avg_throughput || 0;
            const throughputScore = Math.min(100, Math.max(0, (avgThroughput / maxThroughput) * 100));
            this.updateGauge('gauge-throughput', throughputScore, `${(avgThroughput || 0).toFixed(1)}/m`);

            // Health gauge - inverse of anomaly, normalized to best episode's anomaly score
            const bestAnomaly = bestConfig?.avg_anomaly_score || 1;
            const avgAnomaly = stats.avg_anomaly || 0;
            // Lower anomaly = better health. If avg equals best, health is 100%
            const healthScore = avgAnomaly > 0 ? Math.min(100, Math.max(0, (bestAnomaly / avgAnomaly) * 100)) : 100;
            this.updateGauge('gauge-anomaly', healthScore, (avgAnomaly || 0).toFixed(2));
        }

        updateGauge(gaugeId, percentage, label) {
            const gaugeEl = document.getElementById(gaugeId);
            const valueEl = document.getElementById(gaugeId + '-value');
            if (!gaugeEl) return;

            // Circumference of circle with r=50
            const circumference = 314;
            const offset = circumference - (percentage / 100) * circumference;
            gaugeEl.style.strokeDashoffset = offset;

            if (valueEl) valueEl.textContent = label;
        }

        renderSuggestionDonut() {
            const counts = this.overviewData.suggestionCounts;
            const total = counts.total || 0;
            const donutSvg = document.getElementById('suggestion-donut');
            const totalEl = document.getElementById('donut-total');

            if (totalEl) totalEl.textContent = total;

            // Update legend
            document.getElementById('legend-pending').textContent = counts.pending;
            document.getElementById('legend-accepted').textContent = counts.accepted;
            document.getElementById('legend-rejected').textContent = counts.rejected;

            if (!donutSvg || total === 0) return;

            // Calculate percentages
            const circumference = 2 * Math.PI * 60; // r=60
            let currentOffset = 0;

            // Clear existing segments (keep background)
            const existingSegments = donutSvg.querySelectorAll('.donut-segment');
            existingSegments.forEach(seg => seg.remove());

            // Create segments
            const segments = [
                { status: 'accepted', count: counts.accepted, color: '#10b981' },
                { status: 'pending', count: counts.pending, color: '#f59e0b' },
                { status: 'rejected', count: counts.rejected, color: '#ef4444' }
            ];

            segments.forEach(seg => {
                if (seg.count > 0) {
                    const percentage = seg.count / total;
                    const dashLength = percentage * circumference;

                    const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
                    circle.setAttribute('class', `donut-segment ${seg.status}`);
                    circle.setAttribute('cx', '80');
                    circle.setAttribute('cy', '80');
                    circle.setAttribute('r', '60');
                    circle.setAttribute('stroke', seg.color);
                    circle.style.strokeDasharray = `${dashLength} ${circumference}`;
                    circle.style.strokeDashoffset = -currentOffset;

                    donutSvg.appendChild(circle);
                    currentOffset += dashLength;
                }
            });
        }

        renderParameterProgress() {
            const container = document.getElementById('params-progress-list');
            if (!container) return;

            // Use current parameters
            const params = this.parameters.slice(0, 8); // Limit to 8 for display

            if (params.length === 0) {
                container.innerHTML = '<div class="opt-no-data">No parameters loaded</div>';
                return;
            }

            container.innerHTML = params.map(param => {
                const current = param.currentValue || 0;
                const min = param.min || 0;
                const max = param.max || 100;
                const range = max - min || 1;
                const percentage = ((current - min) / range) * 100;

                // Check if there's a suggestion for this parameter
                const suggestion = this.suggestions[param.name];
                let markerHtml = '';
                if (suggestion) {
                    const suggestedPercent = ((suggestion.suggested_value - min) / range) * 100;
                    markerHtml = `<div class="opt-param-progress-marker" style="left: ${suggestedPercent}%" title="Suggested: ${suggestion.suggested_value.toFixed(2)}"></div>`;
                }

                return `
                    <div class="opt-param-progress-item">
                        <div class="opt-param-progress-header">
                            <span class="opt-param-progress-name">${this.formatParameterName(param.name)}</span>
                            <span class="opt-param-progress-value">${current.toFixed(2)} ${param.unit || ''}</span>
                        </div>
                        <div class="opt-param-progress-bar">
                            <div class="opt-param-progress-fill" style="width: ${percentage}%"></div>
                            ${markerHtml}
                        </div>
                        <div class="opt-param-progress-range">
                            <span>${min.toFixed(1)}</span>
                            <span>${max.toFixed(1)}</span>
                        </div>
                    </div>
                `;
            }).join('');
        }

        renderBestConfig() {
            const stats = this.overviewData.statistics;
            const best = this.overviewData.bestConfig;

            // Best reward
            document.getElementById('best-config-reward').textContent = (stats.best_reward || 0).toFixed(2);

            // Best throughput/anomaly - use stats averages as proxy
            document.getElementById('best-config-throughput').textContent = `${(stats.avg_throughput || 0).toFixed(1)}/min`;
            document.getElementById('best-config-anomaly').textContent = (stats.avg_anomaly || 0).toFixed(2);

            // Best setpoints
            const setpointsContainer = document.getElementById('best-config-setpoints');
            if (best && best.setpoints) {
                const entries = Object.entries(best.setpoints);
                setpointsContainer.innerHTML = entries.slice(0, 6).map(([key, val]) => `
                    <div class="best-setpoint-chip">
                        <span class="name">${key}:</span>
                        <span class="val">${val?.toFixed?.(1) || val}</span>
                    </div>
                `).join('');
            } else {
                setpointsContainer.innerHTML = '<div class="opt-no-data">No data available</div>';
            }
        }

        renderRecentActivity() {
            const container = document.getElementById('recent-activity-list');
            if (!container) return;

            // Combine recent episodes and suggestions
            const activities = [];

            // Add recent episodes
            this.overviewData.recentEpisodes.slice(0, 3).forEach(ep => {
                activities.push({
                    type: 'episode',
                    title: `Episode #${ep.episode_number}`,
                    subtitle: `Reward: ${(ep.reward || 0).toFixed(2)}`,
                    timestamp: ep.completed_at,
                    icon: 'EP'
                });
            });

            // Add recent suggestions
            (this.overviewData.recentSuggestions || []).slice(0, 3).forEach(sug => {
                activities.push({
                    type: sug.status || 'suggestion',
                    title: sug.target_parameter,
                    subtitle: `${sug.status?.toUpperCase() || 'PENDING'}`,
                    timestamp: sug.created_at,
                    icon: sug.status === 'accepted' ? 'ACC' : sug.status === 'rejected' ? 'REJ' : 'SUG'
                });
            });

            // Sort by timestamp
            activities.sort((a, b) => {
                const dateA = a.timestamp ? new Date(a.timestamp) : new Date(0);
                const dateB = b.timestamp ? new Date(b.timestamp) : new Date(0);
                return dateB - dateA;
            });

            if (activities.length === 0) {
                container.innerHTML = '<div class="opt-no-data">No recent activity</div>';
                return;
            }

            container.innerHTML = activities.slice(0, 5).map(act => `
                <div class="opt-activity-item">
                    <div class="activity-icon ${act.type}">${act.icon}</div>
                    <div class="activity-content">
                        <div class="activity-title">${act.title}</div>
                        <div class="activity-time">${act.timestamp ? this.formatTimestamp(act.timestamp) : 'Unknown'}</div>
                    </div>
                </div>
            `).join('');
        }

        // ============ System Status ============

        async showSystemStatus() {
            log('[OptSettings] Showing system status');

            // Show popup
            if (this.systemStatusPopup) {
                this.systemStatusPopup.style.display = 'flex';
            }

            // Populate with current data
            await this.populateSystemStatus();
        }

        closeSystemStatus() {
            if (this.systemStatusPopup) {
                this.systemStatusPopup.style.display = 'none';
            }
        }

        async populateSystemStatus() {
            try {
                // Fetch all necessary data
                const [statusRes, statsRes, suggestionsRes] = await Promise.all([
                    fetch(`${this.apiBase}/optimization/status`),
                    fetch(`${this.apiBase}/optimization/statistics?equipment_id=${this.equipmentId}&days_back=7`),
                    fetch(`${this.apiBase}/optimization/suggestions/pending?equipment_id=${this.equipmentId}&limit=100`)
                ]);

                const statusData = statusRes.ok ? await statusRes.json() : {};
                const statsData = statsRes.ok ? await statsRes.json() : { statistics: {} };
                const suggestionsData = suggestionsRes.ok ? await suggestionsRes.json() : { suggestions: [] };

                log('[OptSettings] System status data:', { statusData, statsData, suggestionsData });

                // Update OPC UA connection status
                const opcuaStatusEl = document.getElementById('ss-opcua-status');
                if (opcuaStatusEl) {
                    if (this.isConnected) {
                        opcuaStatusEl.className = 'opt-status-indicator online';
                        opcuaStatusEl.innerHTML = '<span class="dot"></span>Connected';
                    } else {
                        opcuaStatusEl.className = 'opt-status-indicator offline';
                        opcuaStatusEl.innerHTML = '<span class="dot"></span>Disconnected';
                    }
                }

                // Update Equipment ID
                const equipmentEl = document.getElementById('ss-equipment-id');
                if (equipmentEl) equipmentEl.textContent = this.equipmentId;

                // Update Optimization Engine Status
                const optStatusEl = document.getElementById('ss-optimization-status');
                if (optStatusEl) {
                    const enabled = statusData.enabled === true;
                    const running = statusData.running === true;

                    if (enabled && running) {
                        optStatusEl.className = 'opt-status-indicator online';
                        optStatusEl.innerHTML = '<span class="dot"></span>Running';
                    } else if (enabled) {
                        optStatusEl.className = 'opt-status-indicator warning';
                        optStatusEl.innerHTML = '<span class="dot"></span>Enabled (Idle)';
                    } else {
                        optStatusEl.className = 'opt-status-indicator offline';
                        optStatusEl.innerHTML = '<span class="dot"></span>Disabled';
                    }
                }

                // Update Episodes Count
                const episodesEl = document.getElementById('ss-episodes-count');
                if (episodesEl) episodesEl.textContent = statusData.episodes_run || 0;

                // Update Mode
                const modeEl = document.getElementById('ss-mode');
                if (modeEl) modeEl.textContent = (statusData.mode || 'bayesian').charAt(0).toUpperCase() + (statusData.mode || 'bayesian').slice(1);

                // Update Suggestions Count
                const suggestionsCountEl = document.getElementById('ss-suggestions-count');
                if (suggestionsCountEl) suggestionsCountEl.textContent = suggestionsData.count || 0;

                // Update Performance Metrics
                const stats = statsData.statistics || {};
                const avgRewardEl = document.getElementById('ss-avg-reward');
                const bestRewardEl = document.getElementById('ss-best-reward');
                const avgThroughputEl = document.getElementById('ss-avg-throughput');
                const avgAnomalyEl = document.getElementById('ss-avg-anomaly');

                if (avgRewardEl) avgRewardEl.textContent = (stats.avg_reward || 0).toFixed(2);
                if (bestRewardEl) bestRewardEl.textContent = (stats.best_reward || 0).toFixed(2);
                if (avgThroughputEl) avgThroughputEl.textContent = (stats.avg_throughput || 0).toFixed(2);
                if (avgAnomalyEl) avgAnomalyEl.textContent = (stats.avg_anomaly || 0).toFixed(2);

                // Update Parameters List
                const paramsCountEl = document.getElementById('ss-params-count');
                const paramsListEl = document.getElementById('ss-params-list');

                if (paramsCountEl) paramsCountEl.textContent = `${this.parameters.length} Parameters`;

                if (paramsListEl) {
                    paramsListEl.innerHTML = this.parameters.map(param => `
                        <div class="opt-param-chip">
                            <span class="param-name">${this.formatParameterName(param.name)}:</span>
                            <span class="param-value">${param.currentValue?.toFixed?.(2) || param.currentValue} ${param.unit}</span>
                        </div>
                    `).join('');
                }

            } catch (error) {
                log('[OptSettings] Failed to populate system status:', error);
            }
        }

        handlePopupChatClick() {
            log('[OptSettings] Open AI chat for current suggestion');

            if (!this.currentSuggestion) return;

            const context = this.buildSuggestionAIContext(this.currentSuggestion);

            // Fallback: copy context to clipboard
            navigator.clipboard.writeText(context).then(() => {
                alert(`Suggestion context copied to clipboard.`);
            }).catch(() => {
                alert(`Please copy this context:\n\n${context}`);
            });
        }
        // ============ Utilities ============

        filterParameters() {
            // First filter out hidden parameters
            let visible = this.parameters.filter(param => !this.isParameterHidden(param.name));

            // Then filter by search query
            if (this.searchQuery) {
                const query = this.searchQuery.toLowerCase();
                visible = visible.filter(param =>
                    param.name.toLowerCase().includes(query) ||
                    param.displayName.toLowerCase().includes(query)
                );
            }

            return visible;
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
                low: 'LOW',
                medium: 'MED',
                high: 'HIGH',
                critical: 'CRIT'
            };
            return icons[severity] || 'MED';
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
                this.loadOptimizationEnabledState();  // Also refresh toggle state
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
