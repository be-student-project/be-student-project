(function() {
    const MODULE_NAME    = "anomaly-list.ls",
          ENABLE_LOGGING = true,
          RECORD_LOG     = false,
          logger         = shmi.requires("visuals.tools.logging")
                             .createLogger(MODULE_NAME, ENABLE_LOGGING, RECORD_LOG),
          fLog           = logger.fLog,
          log            = logger.log,
          module         = shmi.pkg(MODULE_NAME);

    // ---- CONFIG ---------------------------------------------------------------
    const INSIGHT_BASE_URL = "http://localhost:8088";
    const POLL_INTERVAL_MS = 5000;

    module.run = function(self) {
        let pollTimer   = null;
        let currentItems = [];
        let selectedId   = null;

        const actions      = shmi.pkg("visuals.session.userActions");
        const ItemManager  = shmi.requires("visuals.session.ItemManager");
        const im           = ItemManager;

        // Get document of this widget / view
        function getWidgetDocument() {
            return document;
        }

        function qs(sel) {
            const doc = getWidgetDocument();
            return doc ? doc.querySelector(sel) : null;
        }

        function qsa(sel) {
            const doc = getWidgetDocument();
            return doc ? Array.prototype.slice.call(doc.querySelectorAll(sel)) : [];
        }

        // Write to WebIQ variableStore (NON-virtual items)
        function writeVar(name, value) {
            try {
                if (!window.shmi ||
                    !shmi.visuals ||
                    !shmi.visuals.session ||
                    !shmi.visuals.session.SessionManager) {
                    return;
                }
                const SessionManager = shmi.visuals.session.SessionManager;
                const sessionMgr     = SessionManager.getInstance();
                if (!sessionMgr) return;
                const session = sessionMgr.getActiveSession();
                if (!session || !session.variableStore) return;

                const vItem = session.variableStore.getItem(name);
                if (!vItem) return;
                vItem.setValue(value);
            } catch (e) {
                log("writeVar failed (ignored):", name, e);
            }
        }

        // Write to VIRTUAL items (ItemManager, e.g. "AI_ContextBody")
        function writeVirtual(name, value) {
            try {
                const fullName = name.indexOf(":") !== -1 ? name : "virtual:" + name;
                im.writeValue(fullName, value);
            } catch (e) {
                log("writeVirtual failed (ignored):", name, e);
            }
        }

        // --- Mapping / formatting helpers --------------------------------------

        function mapSeverity(item) {
            if (typeof item.severity_advisor_code === "number") {
                return item.severity_advisor_code;
            }
            if (typeof item.severity_model === "number") {
                return item.severity_model;
            }
            if (typeof item.severity === "number") {
                return item.severity;
            }
            return 0;
        }

        function mapAck(item) {
            if (typeof item.is_acknowledged !== "undefined") {
                return !!item.is_acknowledged;
            }
            if (typeof item.acknowledged !== "undefined") {
                return !!item.acknowledged;
            }
            return false;
        }

        function formatStarted(ts) {
            if (!ts) return "-";
            if (typeof ts === "string") {
                if (ts.length > 19) {
                    return ts.replace("T", " ").slice(0, 19);
                }
                return ts.replace("T", " ");
            }
            return String(ts);
        }

        function severityPill(sev) {
            const s = Number(sev) || 0;
            let label = "Info";
            if (s === 2) label = "Warning";
            else if (s >= 3) label = "Error";
            return '<span class="ai-sev-pill ai-sev-' + s + '">' + label + "</span>";
        }

        // --- Chat context helpers ----------------------------------------------

        function buildChatContextFromItem(item) {
            const lines = [];

            lines.push("Anomaly context");
            lines.push("----------------");
            lines.push("ID: " + item.id);
            lines.push("Equipment: " + (item.equipment_id || "-"));
            lines.push("Type: " + (item.anomaly_type || "-"));
            lines.push("Tag: " + (item.affected_tag || "-"));

            if (typeof item.score === "number") {
                lines.push("Score: " + item.score.toFixed(3));
            }

            const sev = mapSeverity(item);
            lines.push("Severity: " + sev);

            const started = formatStarted(item.started_at);
            lines.push("Started: " + started);

            const desc =
                item.description_full ||
                item.description_model ||
                item.advisor_primary_short ||
                "(no description)";
            lines.push("");
            lines.push("Description:");
            lines.push(desc);

            // Include per_feature data from context_snapshot for AI analysis
            if (item.context_snapshot && item.context_snapshot.per_feature) {
                lines.push("");
                lines.push("Feature contributions:");
                const perFeature = item.context_snapshot.per_feature;
                const sortedFeatures = Object.keys(perFeature)
                    .map(key => ({ name: key, value: perFeature[key] }))
                    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));

                sortedFeatures.forEach(function(feature) {
                    lines.push(feature.name + ": " + feature.value.toFixed(3));
                });
            }

            const actions =
                item.advisor_actions ||
                item.actions ||
                [];

            if (actions && actions.length) {
                lines.push("");
                lines.push("Advisor actions:");
                actions.forEach(function(a, i) {
                    lines.push((i + 1) + ". " + a);
                });
            }

            return lines.join("\n");
        }

        // Called when the user clicks "Open in chat"
        function openInChatWithContext(item) {
            if (!item) return;

            const title =
                item.advisor_primary_title ||
                (item.anomaly_type ? ("Anomaly: " + item.anomaly_type) : "Anomaly " + item.id);

            const ctx = buildChatContextFromItem(item);

            // Store in virtual items (for optional display)
            writeVirtual("AI_ContextTitle", title);
            writeVirtual("AI_ContextBody", ctx);
            writeVirtual("AI_SelectedAnomaly", String(item.id || ""));

            // Pre-fill the chat prompt (AI view input must be bound to virtual:AI_Query)
            const prefill =
                "Question about anomaly " + (item.id != null ? item.id : "") + ":\n\n" +
                ctx +
                "\n\nHelp Me resolve this ";

            writeVirtual("AI_Query", prefill);
        }


        // --- Filtering & rendering ---------------------------------------------

        function filterItems() {
            const input = qs("#ai-anomaly-filter-text");
            const text  = input ? String(input.value || "").toLowerCase() : "";

            const chips = {};
            qsa("[data-ai-filter]").forEach(function(chip) {
                const key = chip.getAttribute("data-ai-filter");
                chips[key] = chip.checked;
            });

            return currentItems.filter(function(item) {
                const sev = mapSeverity(item);
                let sevGroup = "notifications";
                if (sev >= 3) sevGroup = "errors";
                else if (sev === 2) sevGroup = "warnings";

                if (sevGroup === "errors"        && chips.errors        === false) return false;
                if (sevGroup === "warnings"      && chips.warnings      === false) return false;
                if (sevGroup === "notifications" && chips.notifications === false) return false;

                if (!text) return true;

                const haystack = [
                    item.equipment_id,
                    item.anomaly_type,
                    item.affected_tag,
                    item.advisor_primary_title,
                    item.advisor_primary_short
                ].map(function(v) {
                    return v ? String(v).toLowerCase() : "";
                }).join(" ");

                return haystack.indexOf(text) !== -1;
            });
        }

        function renderTable() {
            const tbody  = qs("#ai-anomaly-table-body");
            const footer = qs("#ai-anomaly-footer");
            if (!tbody) {
                log("No tbody#ai-anomaly-table-body found");
                return;
            }

            const items = filterItems();

            if (!items.length) {
                tbody.innerHTML = '<tr class="ai-empty"><td colspan="8">No anomalies</td></tr>';
                if (footer) footer.textContent = "0";
                return;
            }

            const rowsHtml = items.map(function(item) {
                const sev     = mapSeverity(item);
                const ack     = mapAck(item);
                const id      = item.id;
                const started = formatStarted(item.started_at);
                const eq      = item.equipment_id || "-";
                const type    = item.anomaly_type || "-";
                const tag     = item.affected_tag || "-";
                const score   = (typeof item.score === "number")
                                  ? item.score.toFixed(3)
                                  : "-";

                return (
                    '<tr data-anomaly-id="' + id + '">' +
                        "<td>" + severityPill(sev) + "</td>" +
                        "<td>" + id + "</td>" +
                        "<td>" + started + "</td>" +
                        "<td>" + eq + "</td>" +
                        "<td>" + type + "</td>" +
                        "<td>" + tag + "</td>" +
                        "<td>" + score + "</td>" +
                        "<td>" + (ack ? "Yes" : "No") + "</td>" +
                    "</tr>"
                );
            }).join("");

            tbody.innerHTML = rowsHtml;

            if (footer) {
                footer.textContent = String(items.length);
            }

            attachRowClickHandlers();
            highlightSelectedRow();
        }

        function renderDetail(item) {
            const sev     = mapSeverity(item);
            const ack     = mapAck(item);
            const cleared = !!item.cleared_at;

            const title =
                item.advisor_primary_title ||
                (item.anomaly_type || "Anomaly");

            const short =
                item.advisor_primary_short || "";

            const descFull =
                item.description_full ||
                item.description_model ||
                short ||
                "(no description)";

            const actions =
                item.advisor_actions ||
                item.actions ||
                [];

            const equipment = item.equipment_id || "-";
            const started   = formatStarted(item.started_at);
            let status      = "Active";
            if (cleared) status = "Cleared";
            if (ack)     status = status + " / Ack.";

            const sevTextNode   = qs("#ai-detail-severity");
            const titleNode     = qs("#ai-detail-title");
            const eqNode        = qs("#ai-detail-equipment");
            const startedNode   = qs("#ai-detail-started");
            const statusNode    = qs("#ai-detail-status");
            const descNode      = qs("#ai-detail-description");
            const actionsList   = qs("#ai-detail-actions");
            const actionsCount  = qs("#ai-detail-actions-count");

            if (titleNode)   titleNode.textContent   = title;
            if (eqNode)      eqNode.textContent      = equipment;
            if (startedNode) startedNode.textContent = started;
            if (statusNode)  statusNode.textContent  = status;

            if (sevTextNode) {
                const s = Number(sev) || 0;
                let label = "Info";
                if (s >= 3) label = "Error";
                else if (s === 2) label = "Warning";
                sevTextNode.textContent = label + " (sev " + s + ")";
            }

            if (descNode) descNode.textContent = descFull;

            if (actionsList) {
                actionsList.innerHTML = "";
                if (actions && actions.length) {
                    actions.forEach(function(a) {
                        const li = actionsList.ownerDocument.createElement("li");
                        li.textContent = String(a);
                        actionsList.appendChild(li);
                    });
                }
            }

            if (actionsCount) {
                actionsCount.textContent = actions && actions.length
                    ? actions.length + " step(s)"
                    : "No advisor steps";
            }
        }

        function highlightSelectedRow() {
            const rows = qsa("#ai-anomaly-table-body tr[data-anomaly-id]");
            rows.forEach(function(tr) {
                const id = parseInt(tr.getAttribute("data-anomaly-id"), 10);
                tr.classList.toggle("ai-selected", id === selectedId);
            });
        }

        function attachRowClickHandlers() {
            const rows = qsa("#ai-anomaly-table-body tr[data-anomaly-id]");
            rows.forEach(function(tr) {
                tr.onclick = function() {
                    const id = parseInt(tr.getAttribute("data-anomaly-id"), 10);
                    if (!id) return;
                    selectedId = id;
                    highlightSelectedRow();
                    const item = currentItems.find(function(a) { return a.id === id; });
                    if (item) {
                        renderDetail(item);
                        writeVar("SelectedAnomalyId", id);
                    }
                };
            });
        }

        // --- Backend interaction ------------------------------------------------

        function fetchAnomalies() {
            const url = INSIGHT_BASE_URL + "/anomalies?status=unacknowledged&limit=100";
            log("Fetching anomalies:", url);

            return fetch(url, {
                method: "GET",
                headers: { "Accept": "application/json" }
            }).then(function(resp) {
                if (!resp.ok) {
                    throw new Error("HTTP " + resp.status);
                }
                return resp.json();
            }).then(function(data) {
                let items;
                if (Array.isArray(data)) {
                    items = data;
                } else if (Array.isArray(data.items)) {
                    items = data.items;
                } else {
                    items = [];
                }

                currentItems = items || [];

                writeVar("AnomalyListJson", JSON.stringify(currentItems));
                writeVar("AnomalyListLastRefresh", new Date().toISOString());

                if (!selectedId && currentItems.length) {
                    selectedId = currentItems[0].id;
                }

                renderTable();

                if (selectedId) {
                    const item = currentItems.find(function(a) { return a.id === selectedId; });
                    if (item) {
                        renderDetail(item);
                    }
                } else {
                    const titleNode = qs("#ai-detail-title");
                    const descNode  = qs("#ai-detail-description");
                    if (titleNode) titleNode.textContent = "No anomaly selected";
                    if (descNode)  descNode.textContent  = "Select an anomaly to see details.";
                }
            }).catch(function(err) {
                log("Error fetching anomalies:", err);
            });
        }

        function ackAnomaly(id) {
            if (!id) return;
            const url = INSIGHT_BASE_URL + "/anomalies/" + id + "/ack";
            log("Ack anomaly", id, url);

            writeVar("SelectedAnomalyAction", "ack:" + id);

            return fetch(url, {
                method: "POST",
                headers: {
                    "Accept": "application/json",
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ acknowledged_by: "WebIQ HMI" })
            }).then(function() {
                return fetchAnomalies();
            }).catch(function(err) {
                log("Error acknowledging anomaly:", err);
            });
        }

        function ackAll() {
            if (!currentItems.length) return;
            writeVar("SelectedAnomalyAction", "ack-all");
            const ids = currentItems.map(function(a) { return a.id; });

            const promises = ids.map(function(id) {
                const url = INSIGHT_BASE_URL + "/anomalies/" + id + "/ack";
                return fetch(url, {
                    method: "POST",
                    headers: {
                        "Accept": "application/json",
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({ acknowledged_by: "WebIQ HMI" })
                });
            });

            Promise.all(promises).then(function() {
                return fetchAnomalies();
            }).catch(function(err) {
                log("Error acknowledging all anomalies:", err);
            });
        }

        // --- UI wiring ----------------------------------------------------------

        function handleButtonClick(ev) {
            const btn    = ev.currentTarget;
            const action = btn.getAttribute("data-ai-action");
            if (!action) return;

            if (action === "refresh") {
                fetchAnomalies();
            } else if (action === "ack-selected") {
                if (selectedId) {
                    ackAnomaly(selectedId);
                }
            } else if (action === "ack-all") {
                ackAll();
            } else if (action === "open-chat-context") {
                if (!selectedId) return;
                const item = currentItems.find(function (a) { return a.id === selectedId; });
                if (item) {
                    openInChatWithContext(item);

                    // Switch to AI view using the same custom UI action
                    if (actions && typeof actions["openAiView"] === "function") {
                        actions["openAiView"](["screen", 7]); // numeric index of AI view
                    } else {
                        log("openAiView action not found");
                    }
                }
            }
        }

        function bindButtonsAndFilters() {
            qsa("[data-ai-action]").forEach(function(btn) {
                btn.onclick = handleButtonClick;
            });

            const filterInput = qs("#ai-anomaly-filter-text");
            if (filterInput) {
                filterInput.oninput = function() {
                    renderTable();
                };
            }

            qsa("[data-ai-filter]").forEach(function(chip) {
                chip.onchange = function() {
                    renderTable();
                };
            });
        }

        // --- Startup / shutdown -------------------------------------------------

        bindButtonsAndFilters();
        fetchAnomalies();
        pollTimer = setInterval(fetchAnomalies, POLL_INTERVAL_MS);

        self.onDisable = function() {
            self.run = false;
            if (pollTimer !== null) {
                clearInterval(pollTimer);
                pollTimer = null;
            }
        };
    };

    fLog("module loaded");
})();
